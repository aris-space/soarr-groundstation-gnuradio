#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""Packets split over several TC frames, TX to RX in one flowgraph, with
the example key database. Between the CRCs only the frames' bytes cross, as
on a real link, and any of them can be lost."""

from pathlib import Path
import time

from gnuradio import blocks, digital, gr, gr_unittest
import pmt

from gnuradio.soarr import (ccsds_reader, data_creator, encapsulation_header, encapsulation_parser, key_database,
                            sdls_apply, sdls_header_parser, sdls_process, system_tester, tc_primary_header,
                            tc_reassembler, tc_segmenter)
from gnuradio.soarr.common.fecf import FECF_CRC

SCID, SPI = 0x155, 4
DB = dict(db_type=1, yaml_path=str(Path(__file__).resolve().parents[3] / "examples" / "db_client_example.yaml"))
CRC = [FECF_CRC[key] for key in ("num_bits", "poly", "initial_value", "final_xor", "input_reflected", "result_reflected",
                                 "swap_endianness")]


class _link(gr.basic_block):
    """Frames over the air: only the bytes arrive, without the lost ones."""

    def __init__(self, lost=()):
        gr.basic_block.__init__(self, name="link", in_sig=None, out_sig=None)
        self.lost = lost
        self.frames = []
        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(pmt.intern("out"))
        self.set_msg_handler(pmt.intern("in"), self._send)

    def _send(self, msg):
        self.frames.append(bytes(pmt.u8vector_elements(pmt.cdr(msg))))
        if len(self.frames) - 1 not in self.lost:
            self.message_port_pub(pmt.intern("out"), pmt.cons(pmt.make_dict(), pmt.cdr(msg)))


class qa_tc_segmentation_chain(gr_unittest.TestCase):

    def _run(self, payload, packets=1, lost=(), frames=1):
        """Send the payload `packets` times. Returns the payloads received,
        the frames sent, and the System Tester's statistics."""
        source, link, sink = data_creator(data=payload, scid=SCID, spi=SPI, vcid=4), _link(lost), blocks.message_debug()
        keys, parser = key_database(role="tx", **DB), encapsulation_parser()
        chain = [(source, "out"), (encapsulation_header(), "in", "out"), (tc_segmenter(), "in", "out"), (keys, "in", "out"),
                 (tc_primary_header(), "in", "out"), (sdls_apply(), "in", "out"), (digital.crc_append(*CRC, 0), "in", "out"),
                 (link, "in", "out"), (digital.crc_check(*CRC, True, 0), "in", "ok"), (sdls_header_parser(), "in", "out"),
                 (key_database(role="rx", **DB), "in", "out"), (sdls_process(), "in", "out"), (ccsds_reader(), "ccsds", "debug"),
                 (tc_reassembler(), "in", "out"), (parser, "in", "out"), (sink, "store")]
        # The reference for the System Tester: the segments with the counters
        # they are sent with, joined again before they leave.
        tester = system_tester(stats_path=None, timeout_s=0)
        reference = [(keys, "out"), (tc_reassembler(), "in", "out"), (encapsulation_parser(), "in", "out"), (tester, "original")]
        tb = gr.top_block()
        for wires in (chain, reference, [(parser, "out"), (tester, "received")]):
            for a, b in zip(wires, wires[1:]):
                tb.msg_connect((a[0], a[-1]), (b[0], b[1]))
        tb.start()
        for _ in range(packets):
            source.to_basic_block()._post(pmt.intern("ping"), pmt.PMT_T)
        deadline = time.time() + 3.0
        while len(link.frames) < frames and time.time() < deadline:
            time.sleep(0.01)
        time.sleep(0.2)
        tb.stop()
        tb.wait()
        payloads = [bytes(pmt.u8vector_elements(pmt.cdr(sink.get_message(i)))) for i in range(sink.num_messages())]
        return payloads, link.frames, tester.get_stats()

    # 1024 bytes take five frames of at most 256 bytes, each with a counter
    # of its own.
    def test_001_longest_packet(self):
        payload = bytes(i * 7 & 0xFF for i in range(1024))
        payloads, frames, stats = self._run(payload, frames=5)
        self.assertEqual(payloads, [payload])
        self.assertEqual([len(frame) for frame in frames], [256] * 4 + [30 + 1028 - 4 * 226])
        self.assertEqual([((frame[2] & 3) << 8 | frame[3]) + 1 for frame in frames], [len(frame) for frame in frames])
        self.assertEqual([frame[5] for frame in frames], [0x40, 0x00, 0x00, 0x00, 0x80])
        self.assertEqual([frame[6:12].hex() for frame in frames], [f"0004{counter:08x}" for counter in range(5)])
        self.assertEqual([stats[key] for key in ("original_packets", "received_packets", "bit_errors")], [1, 1, 0])

    # A 10-byte command with its CSP header (version 1, 4 bytes) and CRC-32
    # (4) is one frame of 50 bytes: 18 + 2 (encapsulation) + 6 (primary and
    # segment header) + 6 (security header) + 16 (MAC) + 2 (FECF).
    def test_002_short_command(self):
        payload = bytes(range(18))
        payloads, frames, _ = self._run(payload)
        self.assertEqual(payloads, [payload])
        self.assertEqual([(len(frame), frame[5]) for frame in frames], [(50, 0xC0)])

    # One lost frame costs its packet, and only that one.
    def test_003_lost_frame(self):
        payload = bytes(range(250)) * 2  # three frames
        for lost in range(3):
            payloads, frames, stats = self._run(payload, packets=2, lost=(lost,), frames=6)
            self.assertEqual(len(frames), 6)
            self.assertEqual(payloads, [payload], f"frame {lost} lost")
            self.assertEqual((stats["original_packets"], stats["received_packets"]), (2, 1))


if __name__ == '__main__':
    gr_unittest.run(qa_tc_segmentation_chain)
