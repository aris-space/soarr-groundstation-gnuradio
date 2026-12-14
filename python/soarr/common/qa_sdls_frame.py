#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import gr_unittest
import pmt

from gnuradio.soarr.common import sdls_frame

KEY = bytes(range(32))


def _meta(**keys):
    meta = pmt.make_dict()
    for key, value in keys.items():
        meta = pmt.dict_add(meta, pmt.intern(key), value)
    return meta


class qa_sdls_frame(gr_unittest.TestCase):

    def test_001_header_bytes(self):
        tc = bytes.fromhex("2155480900C0")  # segment header included
        self.assertEqual(sdls_frame.header_bytes(tc + bytes(3), "tc"), 6)
        tm = bytes.fromhex("155200001800")
        self.assertEqual(sdls_frame.header_bytes(tm + bytes(3), "tm"), 6)
        # Secondary header flag set; its first byte gives its length minus 1.
        tm_secondary = bytes.fromhex("155200009800") + bytes([6]) + b"HB9XYZ"
        self.assertEqual(sdls_frame.header_bytes(tm_secondary + bytes(3), "tm"), 6 + 7)

    def test_002_frames_shorter_than_their_headers_raise(self):
        for frame, frame_type in ((bytes(5), "tc"), (bytes(5), "tm"),
                                  (bytes.fromhex("155200009800") + bytes([6]) + b"HB9", "tm")):
            with self.assertRaises(ValueError):
                sdls_frame.header_bytes(frame, frame_type)

    # The OCF would follow the MAC, which the blocks take from the end.
    def test_003_tm_frame_with_an_ocf_raises(self):
        with self.assertRaises(ValueError):
            sdls_frame.header_bytes(bytes.fromhex("155300001800") + bytes(20), "tm")

    # Everything is authenticated but the master channel frame count of a TM
    # frame, its byte 2 (CCSDS 355.0-B-2, 4.2.2.6.2 d).
    def test_004_authentication_payload(self):
        frame = bytes(range(1, 21))
        self.assertEqual(sdls_frame.authentication_payload(frame, "tc"), frame)
        self.assertEqual(sdls_frame.authentication_payload(frame, "tm"), b"\x01\x02\x00" + frame[3:])

    def test_005_add_to_frame_length(self):
        frame = bytes.fromhex("215548FF00") + b"data"  # VCID 0x12, length field 0x0FF
        self.assertEqual(sdls_frame.add_to_frame_length(frame, "tc", 22), bytes.fromhex("2155491500") + b"data")
        self.assertEqual(sdls_frame.add_to_frame_length(frame, "tm", 22), frame)
        with self.assertRaises(ValueError):  # 0x3F0 + 22 doesn't fit 10 bits
            sdls_frame.add_to_frame_length(bytes.fromhex("21554BF000"), "tc", 22)

    def test_006_read_key(self):
        for value in (pmt.intern(KEY.hex()), pmt.intern(KEY.hex().upper()), pmt.init_u8vector(32, list(KEY))):
            self.assertEqual(sdls_frame.read_key(_meta(auth_key=value), "auth_key"), KEY)
        for value in (pmt.PMT_NIL, pmt.from_long(1), pmt.intern("no hex"), pmt.intern(KEY[:16].hex())):
            with self.assertRaises(ValueError) as caught:
                sdls_frame.read_key(_meta(auth_key=value), "auth_key")
            self.assertNotIn(KEY[:4].hex(), str(caught.exception))
        with self.assertRaises(ValueError):
            sdls_frame.read_key(_meta(), "auth_key")

    def test_007_read_field_top_level_before_nested(self):
        def nested(value):
            return _meta(security_header=_meta(sdls_counter=value))

        seven, nine = pmt.from_long(7), pmt.from_uint64(9)
        self.assertEqual(sdls_frame.read_counter(_meta(sdls_counter=seven)), 7)
        self.assertEqual(sdls_frame.read_counter(_meta(sdls=nested(nine))), 9)
        self.assertEqual(sdls_frame.read_counter(_meta(sdls_counter=seven, sdls=nested(nine))), 7)
        self.assertEqual(sdls_frame.read_counter(_meta(sdls_counter=pmt.from_uint64(2**32 - 1))), 2**32 - 1)
        for meta in (_meta(), _meta(sdls=_meta()), _meta(sdls_counter=pmt.intern("7")),
                     _meta(sdls_counter=pmt.from_long(-1)), _meta(sdls_counter=pmt.from_uint64(2**32)),
                     _meta(sdls_counter=pmt.PMT_NIL, sdls=nested(nine))):  # present but nil is not absent
            with self.assertRaises(ValueError):
                sdls_frame.read_counter(meta)

    def test_008_unpack(self):
        meta, frame = sdls_frame.unpack(sdls_frame.pack(_meta(a=pmt.PMT_T), b"abc"))
        self.assertTrue(pmt.dict_has_key(meta, pmt.intern("a")))
        self.assertEqual(frame, b"abc")
        for msg in (pmt.PMT_T, pmt.cons(pmt.intern("x"), pmt.init_u8vector(1, [1])),
                    pmt.cons(pmt.make_dict(), pmt.intern("x"))):
            with self.assertRaises(ValueError):
                sdls_frame.unpack(msg)

    def test_009_frame_type(self):
        self.assertEqual(sdls_frame.check_frame_type("tm"), "tm")
        with self.assertRaises(ValueError):
            sdls_frame.check_frame_type("aos")

    # SPI 2, counter 4, MAC 16 bytes.
    def test_010_lengths_by_service(self):
        for service, header, added in (("none", 2, 2), ("authentication", 6, 22), ("authenticated_encryption", 6, 22)):
            self.assertEqual(sdls_frame.security_header_bytes(service), header)
            self.assertEqual(sdls_frame.added_bytes(service), added)

    def test_011_read_service(self):
        self.assertEqual(sdls_frame.read_service(_meta(sdls_service=pmt.intern("none"))), "none")
        for meta in (_meta(), _meta(sdls_service=pmt.PMT_NIL), _meta(sdls_service=pmt.intern("encryption")),
                     _meta(sdls_service=pmt.from_long(1))):
            with self.assertRaises(ValueError):
                sdls_frame.read_service(meta)

    def test_012_set_counter_keeps_other_keys(self):
        header = _meta(spi=pmt.from_long(4), sdls_counter=pmt.from_long(1))
        meta = _meta(frame_id=pmt.from_long(7), sdls=_meta(note=pmt.PMT_T, security_header=header))
        for start, keys in ((pmt.make_dict(), 1), (meta, 2)):
            out = sdls_frame.set_counter(start, 2**32 - 1)
            self.assertEqual(sdls_frame.read_counter(out), 2**32 - 1)
            sdls = pmt.dict_ref(out, pmt.intern("sdls"), pmt.PMT_NIL)
            self.assertEqual(pmt.length(pmt.dict_keys(out)), keys)
            self.assertEqual(pmt.length(pmt.dict_keys(sdls)), keys)
        self.assertEqual(sdls_frame.read_field(out, "spi", 0xFFFF), 4)


if __name__ == '__main__':
    gr_unittest.run(qa_sdls_frame)
