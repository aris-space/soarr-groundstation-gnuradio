#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import gr_unittest
import pmt

from gnuradio.soarr import tc_reassembler

FIRST, CONTINUING, LAST, WHOLE = 0x40, 0x00, 0x80, 0xC0  # segment headers with MAP ID 0


def _dict(**values):
    meta = pmt.make_dict()
    for key, value in values.items():
        meta = pmt.dict_add(meta, pmt.intern(key), value)
    return meta


def _segment(header, data, counter=None, vcid=4, service="authentication"):
    """A segment as ccsds_reader publishes it; without a counter, as a frame
    without SDLS."""
    meta = _dict(telecommand=_dict(tc_header=_dict(scid=pmt.from_long(0x155), vcid=pmt.from_long(vcid))))
    if counter is not None:
        meta = pmt.dict_add(meta, pmt.intern("sdls_service"), pmt.intern(service))
        meta = pmt.dict_add(meta, pmt.intern("sdls"), _dict(security_header=_dict(sdls_counter=pmt.from_uint64(counter))))
    segment = bytes([header]) + data
    return pmt.cons(meta, pmt.init_u8vector(len(segment), list(segment)))


class qa_tc_reassembler(gr_unittest.TestCase):

    def _run(self, *segments, block=None):
        """The packets that come out, as bytes; their metadata in self.metas."""
        block = block or tc_reassembler()
        packets, self.metas = [], []

        def publish(port, msg):
            packets.append(bytes(pmt.u8vector_elements(pmt.cdr(msg))))
            self.metas.append(pmt.car(msg))

        block.message_port_pub = publish
        for segment in segments:
            block.add_segment(segment)
        return packets

    def test_001_unsegmented_packet(self):
        self.assertEqual(self._run(_segment(WHOLE, b"abc", 7)), [b"abc"])

    def test_002_packet_over_several_frames(self):
        high = 2**31 + 5  # more than a PMT long holds on Windows
        self.assertEqual(self._run(_segment(FIRST, b"abc", high), _segment(CONTINUING, b"def", high + 1),
                                   _segment(CONTINUING, b"ghi", high + 2), _segment(LAST, b"j", high + 3)), [b"abcdefghij"])
        header = self.metas[0]
        for key in ("sdls", "security_header", "sdls_counter"):
            header = pmt.dict_ref(header, pmt.intern(key), pmt.PMT_NIL)
        self.assertEqual(pmt.to_uint64(header), high)  # metadata of the first frame

    # Whichever frame is lost, nothing of the packet comes out, and the next
    # packet is not affected.
    def test_003_lost_frame_drops_the_packet(self):
        packet = [_segment(FIRST, b"a", 1), _segment(CONTINUING, b"b", 2), _segment(CONTINUING, b"c", 3), _segment(LAST, b"d", 4)]
        following = [_segment(FIRST, b"e", 5), _segment(LAST, b"f", 6)]
        for lost in range(4):
            received = packet[:lost] + packet[lost + 1:]
            self.assertEqual(self._run(*received, *following), [b"ef"], f"frame {lost} lost")

    # The end of one packet and the start of the next are lost: the flags
    # alone look like one valid packet.
    def test_004_two_packets_are_not_joined(self):
        self.assertEqual(self._run(_segment(FIRST, b"a", 1), _segment(CONTINUING, b"b", 2), _segment(LAST, b"d", 8)), [])

    def test_005_repeated_frame_drops_the_packet(self):
        self.assertEqual(self._run(_segment(FIRST, b"a", 1), _segment(CONTINUING, b"b", 2), _segment(CONTINUING, b"b", 2),
                                   _segment(LAST, b"c", 3)), [])

    # A forged frame without a MAC can't get into an authenticated packet.
    def test_006_unauthenticated_portion_is_rejected(self):
        for forged in (_segment(LAST, b"x"), _segment(LAST, b"x", 2, service="none")):
            self.assertEqual(self._run(_segment(FIRST, b"a", 1), forged), [])

    def test_007_virtual_channels_are_kept_apart(self):
        self.assertEqual(self._run(_segment(FIRST, b"a", 1, vcid=4), _segment(FIRST, b"x", 9, vcid=5),
                                   _segment(LAST, b"b", 2, vcid=4), _segment(LAST, b"y", 10, vcid=5)), [b"ab", b"xy"])

    def test_008_without_sdls_the_flags_decide(self):
        self.assertEqual(self._run(_segment(FIRST, b"a"), _segment(LAST, b"b"), _segment(LAST, b"c")), [b"ab"])

    def test_009_map_id(self):
        block = tc_reassembler(map_id=3)
        self.assertEqual(self._run(_segment(FIRST | 3, b"a", 1), _segment(WHOLE, b"x", 9), _segment(LAST | 3, b"b", 2),
                                   block=block), [b"ab"])

    def test_010_packet_length_is_bounded(self):
        portion = bytes(1000)
        segments = [_segment(FIRST, portion, 0)] + [_segment(CONTINUING, portion, i) for i in range(1, 70)]
        self.assertEqual(self._run(*segments, _segment(LAST, portion, 70)), [])

    def test_011_malformed_input_is_dropped(self):
        no_channel = pmt.cons(pmt.make_dict(), pmt.init_u8vector(2, [WHOLE, 1]))
        no_counter = pmt.cons(pmt.dict_add(pmt.car(_segment(WHOLE, b"a")), pmt.intern("sdls_service"), pmt.intern("authentication")),
                              pmt.init_u8vector(2, [WHOLE, 1]))
        for msg in (pmt.PMT_T, pmt.cons(pmt.intern("no dict"), pmt.init_u8vector(2, [WHOLE, 1])),
                    pmt.cons(pmt.make_dict(), pmt.intern("no bytes")), _segment(WHOLE, b"", 1), no_channel, no_counter):
            self.assertEqual(self._run(msg), [])

    def test_012_publish_failure_is_not_raised(self):
        def fail(port, msg):
            raise RuntimeError("simulated publish failure")

        block = tc_reassembler()
        block.message_port_pub = fail
        block.add_segment(_segment(WHOLE, b"a", 1))  # must not raise

    def test_013_invalid_settings_raise(self):
        for map_id in (-1, 64):
            with self.assertRaises(ValueError):
                tc_reassembler(map_id=map_id)


if __name__ == '__main__':
    gr_unittest.run(qa_tc_reassembler)
