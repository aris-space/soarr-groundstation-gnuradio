#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""The TM chain with SDLS, TX to RX in one flowgraph. Between the CRCs the
metadata is cleared, as on a real link: RX gets SCID, SPI and counter from
the received bytes only, and the service from its own Key Database."""

from pathlib import Path
import time

from gnuradio import blocks, digital, gr, gr_unittest
import pmt

from gnuradio.soarr import (data_creator, encapsulation_header, encapsulation_parser, key_database, sdls_apply,
                            sdls_header_parser, sdls_process, tm_frame_decoder, tm_frame_encoder)
from gnuradio.soarr.common.fecf import FECF_CRC

SCID = 0x155
DB = dict(db_type=1, yaml_path=str(Path(__file__).resolve().parents[3] / "examples" / "db_client_example.yaml"))
SERVICES = {1: "none", 2: "authentication", 4: "authenticated_encryption"}  # of the example database's SPIs
PAYLOAD = bytes(range(256)) * 2  # three frames
CRC = [FECF_CRC[key] for key in ("num_bits", "poly", "initial_value", "final_xor", "input_reflected", "result_reflected",
                                 "swap_endianness")]


class _link(gr.basic_block):
    """Frames over the air: only the bytes arrive; optionally one byte of
    the first frame is changed."""

    def __init__(self, flip_at=None):
        gr.basic_block.__init__(self, name="link", in_sig=None, out_sig=None)
        self.flip_at = flip_at
        self.frames = []
        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(pmt.intern("out"))
        self.set_msg_handler(pmt.intern("in"), self._send)

    def _send(self, msg):
        frame = bytearray(pmt.u8vector_elements(pmt.cdr(msg)))
        self.frames.append(bytes(frame))
        if self.flip_at is not None:
            frame[self.flip_at] ^= 0x01
            self.flip_at = None
        self.message_port_pub(pmt.intern("out"), pmt.cons(pmt.make_dict(), pmt.init_u8vector(len(frame), list(frame))))


class qa_tm_sdls_chain(gr_unittest.TestCase):

    def _run(self, spi, flip_at=None, expected=1, timeout_s=3.0):
        """One payload from the Data Creator through TX, link and RX; the
        payloads that come out, and the frames that went over the link."""
        source, link, sink = data_creator(data=PAYLOAD, scid=SCID, spi=spi), _link(flip_at), blocks.message_debug()
        secondary = dict(secondary_header=True, secondary_header_data=b"HB9XYZ".hex())
        chain = [(source, "out"), (encapsulation_header(), "in", "out"),
                 (tm_frame_encoder(scid=SCID, vcid=2, frame_length=223, fecf=True, sdls_service=SERVICES[spi], **secondary), "in", "out"),
                 (key_database(role="tx", **DB), "in", "out"), (sdls_apply(frame_type="tm"), "in", "out"),
                 (digital.crc_append(*CRC, 0), "in", "out"), (link, "in", "out"), (digital.crc_check(*CRC, True, 0), "in", "ok"),
                 (sdls_header_parser("tm"), "in", "out"), (key_database(role="rx", **DB), "in", "out"),
                 (sdls_process(frame_type="tm"), "in", "out"), (tm_frame_decoder(), "in", "out"),
                 (encapsulation_parser(), "in", "out"), (sink, "store")]
        tb = gr.top_block()
        for a, b in zip(chain, chain[1:]):
            tb.msg_connect((a[0], a[-1]), (b[0], b[1]))
        tb.start()
        source.to_basic_block()._post(pmt.intern("ping"), pmt.PMT_T)
        deadline = time.time() + timeout_s
        while sink.num_messages() < expected and time.time() < deadline:
            time.sleep(0.01)
        time.sleep(0.1)
        tb.stop()
        tb.wait()
        return [bytes(pmt.u8vector_elements(pmt.cdr(sink.get_message(i)))) for i in range(sink.num_messages())], link.frames

    # The receiver is the same for every SPI: beacon and session frames can
    # arrive at one.
    def test_001_round_trip_with_every_service(self):
        for spi, service in SERVICES.items():
            payloads, frames = self._run(spi)
            self.assertEqual(payloads, [PAYLOAD], service)
            self.assertEqual([len(frame) for frame in frames], [223] * 3)
            self.assertEqual([int.from_bytes(frame[13:15], "big") for frame in frames], [spi] * 3)  # after the headers
            if service != "none":  # then a counter of its own in each frame
                self.assertEqual([int.from_bytes(frame[15:19], "big") for frame in frames], [0, 1, 2])

    # A changed byte - data, or the VCID in the header - is found by the
    # FECF; the MAC behind it is tested in qa_sdls_blocks.
    def test_002_altered_frame_is_dropped(self):
        for flip_at in (1, 100):
            self.assertEqual(self._run(4, flip_at=flip_at, expected=0, timeout_s=0.4)[0], [])


if __name__ == '__main__':
    gr_unittest.run(qa_tm_sdls_chain)
