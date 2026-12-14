#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import gr_unittest
import pmt

from gnuradio.soarr import tc_segmenter


def _pdu(data, meta=None):
    return pmt.cons(pmt.make_dict() if meta is None else meta, pmt.init_u8vector(len(data), list(data)))


class qa_tc_segmenter(gr_unittest.TestCase):

    def _run(self, block, msg):
        out = []
        block.message_port_pub = lambda port, m: out.append((pmt.car(m), bytes(pmt.u8vector_elements(pmt.cdr(m)))))
        block.segment_packet(msg)
        return out

    # 256-byte frames with SDLS leave 256 - 6 (headers) - 22 (SDLS) - 2
    # (FECF) = 226 bytes for the packet.
    def test_001_sequence_flags_and_portions(self):
        packet = bytes(i & 0xFF for i in range(1028))  # 1024 bytes and a 4-byte encapsulation header
        for length, flags in ((1, [0xC0]), (226, [0xC0]), (227, [0x40, 0x80]), (452, [0x40, 0x80]),
                              (453, [0x40, 0x00, 0x80]), (1028, [0x40, 0x00, 0x00, 0x00, 0x80])):
            segments = [segment for _, segment in self._run(tc_segmenter(), _pdu(packet[:length]))]
            self.assertEqual([segment[0] for segment in segments], flags, length)
            self.assertEqual(b"".join(segment[1:] for segment in segments), packet[:length])
            self.assertTrue(all(len(segment) == 227 for segment in segments[:-1]))

    def test_002_map_id_and_metadata_in_every_segment(self):
        meta = pmt.dict_add(pmt.make_dict(), pmt.intern("spi"), pmt.from_long(4))
        segments = self._run(tc_segmenter(map_id=0x2A), _pdu(bytes(500), meta))
        self.assertEqual([segment[0] for _, segment in segments], [0x6A, 0x2A, 0xAA])
        self.assertTrue(all(pmt.equal(out_meta, meta) for out_meta, _ in segments))

    def test_003_room_for_each_service(self):
        for service, portion in (("authenticated_encryption", 70), ("authentication", 70), ("none", 90), ("", 92)):
            segments = self._run(tc_segmenter(max_frame_length=100, sdls_service=service), _pdu(bytes(200)))
            self.assertEqual(len(segments[0][1]) - 1, portion, service)

    def test_004_malformed_input_is_dropped(self):
        for msg in (pmt.PMT_T, pmt.cons(pmt.intern("no dict"), pmt.init_u8vector(1, [1])),
                    pmt.cons(pmt.make_dict(), pmt.intern("no bytes")), _pdu(b"")):
            self.assertEqual(self._run(tc_segmenter(), msg), [])

    def test_005_publish_failure_is_not_raised(self):
        def fail(port, msg):
            raise RuntimeError("simulated publish failure")

        block = tc_segmenter()
        block.message_port_pub = fail
        block.segment_packet(_pdu(bytes(10)))  # must not raise

    def test_006_invalid_settings_raise(self):
        for kwargs in ({"map_id": -1}, {"map_id": 64}, {"max_frame_length": 1025}, {"max_frame_length": 30},
                       {"max_frame_length": 8, "sdls_service": ""}, {"sdls_service": "encryption"}):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                tc_segmenter(**kwargs)
        tc_segmenter(max_frame_length=31)  # one byte of data


if __name__ == '__main__':
    gr_unittest.run(qa_tc_segmenter)
