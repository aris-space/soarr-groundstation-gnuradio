#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""The beacon transmit chain of examples/tm_beacon_*.grc against the
receiver the SOARR beacons are made for: unmodified gr-satellites with
soarr-beacon's SOARR.yml, taken from soarr-beacon when the test runs. Every
signal of the file must decode, and gr-satellites must output the frames
that went in."""

import argparse
import os
import tempfile
import time
import unittest

from gnuradio import analog, blocks, digital, gr, gr_unittest
import pmt
import yaml

from gnuradio.soarr import (encapsulation_header, key_database, plop_modulator, sdls_apply, tm_cadu_framer,
                            tm_convolutional_encoder, tm_frame_encoder, tm_randomizer)
from gnuradio.soarr.common.fecf import FECF_CRC
from gnuradio.soarr.tests import soarr_beacon
from gnuradio.soarr.tests.qa_soarr_beacon_vectors import _packet_data

try:
    import satellites
    from satellites.core import gr_satellites_flowgraph
except ImportError:  # the TC side needs no gr-satellites
    satellites = None

CRC = [FECF_CRC[key] for key in ("num_bits", "poly", "initial_value", "final_xor", "input_reflected", "result_reflected",
                                 "swap_endianness")]
SAMP_RATE = 576e3  # as in the beacon flowgraphs
NOISE = 0.01  # -40 dB: a receiver never sees exact zeros between bursts
BEACONS = 2
LEAD_IN_S = 3  # seconds of noise before the first beacon: gr-satellites settles after its start
# beacon-signals.md: the 600 Bd S-band beacon needs narrower loops than
# gr-satellites' defaults, which are given in Hz and suit faster signals.
OPTIONS = {600: ["--fll_bw", "5", "--costas_bw", "10"]}


@unittest.skipIf(satellites is None, "gr-satellites is not installed")
class qa_gr_satellites_beacon(gr_unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.satyaml = yaml.safe_load(soarr_beacon.fetch("spec/satyaml/SOARR.yml"))
        cls.data = _packet_data(soarr_beacon.frame("valid/001"))  # CSP header and protobuf message

    def _receiver(self, name, transmitter, baudrate):
        """gr-satellites for one transmitter of SOARR.yml, as a block: the file
        reduced to that transmitter, so that only its demodulator runs."""
        description = dict(self.satyaml, transmitters={name: transmitter})
        handle, path = tempfile.mkstemp(suffix=".yml")
        with os.fdopen(handle, "w") as f:
            yaml.safe_dump(description, f)
        self.addCleanup(os.remove, path)
        parser = argparse.ArgumentParser()
        gr_satellites_flowgraph.add_options(parser, file=path)
        options = parser.parse_args(OPTIONS.get(baudrate, []))
        return gr_satellites_flowgraph(file=path, samp_rate=SAMP_RATE, iq=True, grc_block=True, options=options)

    def _wait(self, sink, count, timeout_s):
        deadline = time.time() + timeout_s
        while sink.num_messages() < count and time.time() < deadline:
            time.sleep(0.02)

    def _messages(self, sink):
        return [bytes(pmt.u8vector_elements(pmt.cdr(sink.get_message(i)))) for i in range(sink.num_messages())]

    def _loopback(self, name, transmitter):
        """Two beacons back to back through the transmit chain and
        gr-satellites. In three steps, so that no timing can change what the
        receiver gets: the message chain codes both beacons; the modulator
        turns them into one stream of samples; a fixed lead-in, the bursts
        and seeded noise go to gr-satellites. Returns the frames that went in
        (before Reed-Solomon) and the frames gr-satellites output."""
        baudrate = int(transmitter["baudrate"])
        fsk = transmitter["modulation"] == "FSK"

        # 1. Code: encapsulation header up to the convolutional code.
        source, frames, coded = encapsulation_header(), blocks.message_debug(), blocks.message_debug()
        crc = digital.crc_append(*CRC, 0)
        chain = [source, tm_frame_encoder(scid=0x155, vcid=1, frame_length=transmitter["frame size"], sdls_service="authentication"),
                 key_database(role="tx", scid=0x155, spi=1, vcid=1, service="authentication"), sdls_apply(frame_type="tm"),
                 crc, satellites.encode_rs(transmitter["RS basis"] == "dual", transmitter["RS interleaving"]), tm_randomizer(),
                 tm_cadu_framer(), tm_convolutional_encoder(nrzm=transmitter.get("precoding") == "differential")]
        tb = gr.top_block()
        for a, b in zip(chain, chain[1:]):
            tb.msg_connect((a, "out"), (b, "in"))
        tb.msg_connect((crc, "out"), (frames, "store"))
        tb.msg_connect((chain[-1], "out"), (coded, "store"))
        meta = pmt.dict_add(pmt.dict_add(pmt.make_dict(), pmt.intern("scid"), pmt.from_long(0x155)), pmt.intern("spi"), pmt.from_long(1))
        tb.start()
        for _ in range(BEACONS):
            source.to_basic_block()._post(pmt.intern("in"), pmt.cons(meta, pmt.init_u8vector(len(self.data), list(self.data))))
        self._wait(coded, BEACONS, 10)
        tb.stop()
        tb.wait()
        self.assertEqual(coded.num_messages(), BEACONS)

        # 2. Modulate: both bursts queued, so they follow each other directly.
        sps = int(SAMP_RATE / baudrate)
        modulator = plop_modulator(mode=1, samples_per_symbol=sps, differential=False, acquisition_length=64, tail_length=0,
                                   zero_gaps=True, modulation="fsk" if fsk else "bpsk",
                                   modulation_index=2 * transmitter["deviation"] / baudrate if fsk else 1.0)
        for burst in self._messages(coded):
            modulator.handle_cltu(pmt.cons(pmt.make_dict(), pmt.init_u8vector(len(burst), list(burst))))
        bursts = sum(64 + len(burst) for burst in self._messages(coded)) * 8 * sps
        samples = blocks.vector_sink_c()
        tb = gr.top_block()
        tb.connect(modulator, blocks.head(gr.sizeof_gr_complex, bursts + int(SAMP_RATE)), samples)  # and 1 s after them
        tb.run()
        signal = [0j] * int(LEAD_IN_S * SAMP_RATE) + list(samples.data())  # the station listens before a beacon comes

        # 3. Receive: the signal, repeated, plus noise. Repeating keeps the
        # stream running until the frames are out.
        sink = blocks.message_debug()
        receiver, add = self._receiver(name, transmitter, baudrate), blocks.add_cc()
        tb = gr.top_block()
        tb.connect(blocks.vector_source_c(signal, True), (add, 0))
        tb.connect(analog.noise_source_c(analog.GR_GAUSSIAN, NOISE, 1), (add, 1))
        tb.connect(add, receiver)
        tb.msg_connect((receiver, "out"), (sink, "store"))
        tb.start()
        self._wait(sink, BEACONS, 60)
        tb.stop()
        tb.wait()
        return self._messages(frames), self._messages(sink)[:BEACONS]

    # Each transmitter of SOARR.yml: its modulation, baud rate, deviation,
    # frame size, Reed-Solomon basis and interleaving, and precoding come from
    # the file, so the test follows it.
    def test_001_every_signal_decodes(self):
        self.assertEqual(len(self.satyaml["transmitters"]), 4)
        for name, transmitter in self.satyaml["transmitters"].items():
            with self.subTest(transmitter=name):
                sent, received = self._loopback(name, transmitter)
                self.assertEqual(len(sent), BEACONS)
                self.assertEqual(received, sent)


if __name__ == '__main__':
    gr_unittest.run(qa_gr_satellites_beacon)
