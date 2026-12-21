#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

import time
import unittest

from gnuradio import blocks, digital, fec, gr, gr_unittest
import numpy as np
import pmt

from gnuradio.soarr import tm_convolutional_encoder
from gnuradio.soarr.tm.tm_cadu_framer import ASM_32
from gnuradio.soarr.tm.tm_randomizer import LFSR_8, sequence_bytes

try:
    import satellites
    from satellites.components.deframers.ccsds_concatenated_deframer import ccsds_concatenated_deframer
except ImportError:  # the TC side needs no gr-satellites
    satellites = None


def _pdu(data, meta=None):
    return pmt.cons(pmt.make_dict() if meta is None else meta, pmt.init_u8vector(len(data), list(data)))


def _bits(data):
    return list(np.unpackbits(np.frombuffer(bytes(data), dtype=np.uint8)))


def _gnuradio(bits, differential=False):
    """The same code from GNU Radio's own blocks, as an independent
    reference: digital.diff_encoder_bb for NRZ-M, and fec.cc_encoder with
    the polynomials gr-satellites' "CCSDS" decoder uses, [79, -109]: G1 and
    G2 in GNU Radio's bit order, the minus for the inverted G2."""
    encoder = fec.cc_encoder_make(len(bits), 7, 2, [79, -109], 0, fec.CC_STREAMING, False)
    tb = gr.top_block()
    chain = [blocks.vector_source_b(bits)]
    if differential:
        chain.append(digital.diff_encoder_bb(2))
    chain += [fec.extended_encoder(encoder, threading=None, puncpat="11"), blocks.vector_sink_b()]
    tb.connect(*chain)
    tb.run()
    return list(chain[-1].data())


class qa_tm_convolutional_encoder(gr_unittest.TestCase):

    def _encode(self, block, *msgs):
        out = []
        block.message_port_pub = lambda port, m: out.append((pmt.car(m), bytes(pmt.u8vector_elements(pmt.cdr(m)))))
        for msg in msgs:
            block.encode(msg)
        return out

    # A single 1 shows the connection vectors themselves (131.0-B-5 3.3):
    # C1 = G1 = 1111001, C2 = inverted G2 = 0100100, interleaved C1, C2.
    def test_001_impulse_response_is_the_connection_vectors(self):
        ((_, coded),) = self._encode(tm_convolutional_encoder(), _pdu(bytes([0x80])))
        c1, c2 = "1111001", "0100100"
        expected = "".join(a + b for a, b in zip(c1 + "0", c2 + "1"))  # the 8th bit: register empty again
        self.assertEqual("".join(map(str, _bits(coded))), expected)

    def test_002_matches_gnuradio(self):
        data = bytes.fromhex(ASM_32) + bytes(np.random.default_rng(1).integers(0, 256, 255, dtype=np.uint8))
        for nrzm in (False, True):
            ((_, coded),) = self._encode(tm_convolutional_encoder(nrzm=nrzm), _pdu(data))
            self.assertEqual(_bits(coded), _gnuradio(_bits(data), differential=nrzm), f"nrzm={nrzm}")

    # Within a burst the encoder continues; the next burst starts from zero.
    def test_003_state_carries_over_within_a_burst(self):
        first, second = bytes(range(10, 40)), bytes(range(40, 70))
        more = pmt.dict_add(pmt.make_dict(), pmt.intern("burst_more"), pmt.PMT_T)
        last = pmt.dict_add(pmt.make_dict(), pmt.intern("burst_more"), pmt.PMT_F)
        for nrzm in (False, True):
            block = tm_convolutional_encoder(nrzm=nrzm)
            (_, a), (meta, b), (_, c) = self._encode(block, _pdu(first, more), _pdu(second, last), _pdu(first))
            self.assertEqual(_bits(a + b), _gnuradio(_bits(first + second), differential=nrzm))
            self.assertEqual(c, a)  # a new burst
            self.assertTrue(pmt.equal(meta, last))  # metadata kept

    def test_004_malformed_input_is_dropped(self):
        block = tm_convolutional_encoder()
        for msg in (pmt.PMT_T, pmt.cons(pmt.intern("no dict"), pmt.init_u8vector(1, [1])),
                    pmt.cons(pmt.make_dict(), pmt.intern("no bytes")), _pdu(b"")):
            self.assertEqual(self._encode(block, msg), [])

    def test_005_publish_failure_is_not_raised(self):
        def fail(port, msg):
            raise RuntimeError("simulated publish failure")

        block = tm_convolutional_encoder()
        block.message_port_pub = fail
        block.encode(_pdu(bytes(4)))  # must not raise

    # The receiving end the SOARR beacons are made for: gr-satellites'
    # CCSDS concatenated deframer with the parameters of soarr-beacon's
    # SOARR.yml. Without NRZ-M the symbols must arrive with the polarity
    # sent; with NRZ-M either polarity decodes, as after a BPSK phase flip.
    @unittest.skipIf(satellites is None, "gr-satellites is not installed (needed for TM Reed-Solomon)")
    def test_006_gr_satellites_decodes_the_frame(self):
        frame = bytes(np.random.default_rng(2).integers(0, 256, 223, dtype=np.uint8))
        codeblock = self._reed_solomon(frame)
        cadu = bytes.fromhex(ASM_32) + bytes(a ^ b for a, b in zip(codeblock, sequence_bytes(LFSR_8, len(codeblock))))
        for nrzm, polarities in ((False, (1,)), (True, (1, -1))):
            ((_, coded),) = self._encode(tm_convolutional_encoder(nrzm=nrzm), _pdu(cadu))
            for polarity in polarities:
                with self.subTest(nrzm=nrzm, polarity=polarity):
                    self.assertEqual(self._gr_satellites(coded, nrzm, polarity), [frame])

    def _reed_solomon(self, frame):
        tb = gr.top_block()
        encoder, sink = satellites.encode_rs(True, 1), blocks.message_debug()
        tb.msg_connect((encoder, "out"), (sink, "store"))
        tb.start()
        encoder.to_basic_block()._post(pmt.intern("in"), _pdu(frame))
        deadline = time.time() + 3
        while not sink.num_messages() and time.time() < deadline:
            time.sleep(0.01)
        tb.stop()
        tb.wait()
        return bytes(pmt.u8vector_elements(pmt.cdr(sink.get_message(0))))

    def _gr_satellites(self, coded, nrzm, polarity):
        """The frames gr-satellites gets from the symbols, as soft symbols
        with a preamble and idle around them, in a stream that keeps
        running: a stream that ends would stop the flowgraph before the
        frame comes out."""
        idle = [i % 2 for i in range(512)]
        symbols = idle + _bits(coded) + idle * 4
        soft = [polarity * (1.0 if s else -1.0) for s in symbols]
        tb = gr.top_block()
        deframer = ccsds_concatenated_deframer(frame_size=223, precoding="differential" if nrzm else None, rs_basis="dual",
                                               rs_interleaving=1, scrambler="CCSDS", convolutional="CCSDS", syncword_threshold=4)
        sink = blocks.message_debug()
        tb.connect(blocks.vector_source_f(soft, True), blocks.throttle(gr.sizeof_float, 200e3), deframer)
        tb.msg_connect((deframer, "out"), (sink, "store"))
        tb.start()
        deadline = time.time() + 5
        while not sink.num_messages() and time.time() < deadline:
            time.sleep(0.01)
        tb.stop()
        tb.wait()
        return [bytes(pmt.u8vector_elements(pmt.cdr(sink.get_message(i)))) for i in range(min(1, sink.num_messages()))]


if __name__ == '__main__':
    gr_unittest.run(qa_tm_convolutional_encoder)
