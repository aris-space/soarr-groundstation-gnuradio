#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import gr_unittest
import pmt

from gnuradio.soarr import ccsds_reader


def _pdu(data, meta=None):
    return pmt.cons(pmt.make_dict() if meta is None else meta, pmt.init_u8vector(len(data), list(data)))


class qa_ccsds_reader(gr_unittest.TestCase):

    def _call(self, msg):
        out = []
        block = ccsds_reader()
        block.message_port_pub = lambda port, m: out.append((pmt.symbol_to_string(port), m))
        block.decode_ccsds(msg)
        return out

    def _header(self, msg):
        header = pmt.dict_ref(pmt.dict_ref(pmt.car(msg), pmt.intern("telecommand"), pmt.PMT_NIL), pmt.intern("tc_header"), pmt.PMT_NIL)
        keys = pmt.dict_keys(header)
        keys = [pmt.nth(i, keys) for i in range(pmt.length(keys))]
        return {pmt.symbol_to_string(key): pmt.to_long(pmt.dict_ref(header, key, pmt.PMT_NIL)) for key in keys}

    # 0x21554838 00: Type-B, SCID 0x155, VCID 0x12, length field 0x38.
    def test_001_header_into_metadata_data_field_out(self):
        meta = pmt.dict_add(pmt.make_dict(), pmt.intern("frame_id"), pmt.from_long(7))
        ((port, msg),) = self._call(_pdu(bytes.fromhex("2155483800") + b"data", meta))
        self.assertEqual(port, "debug")
        self.assertEqual(bytes(pmt.u8vector_elements(pmt.cdr(msg))), b"data")
        self.assertEqual(self._header(msg), {"tfvn": 0, "bypass_flag": 1, "control_flag": 0, "reserve": 0, "scid": 0x155,
                                             "vcid": 0x12, "frame_length": 0x38, "fsn": 0})
        self.assertTrue(pmt.dict_has_key(pmt.car(msg), pmt.intern("frame_id")))

    # Every field from its own bits.
    def test_002_every_bit_of_the_header(self):
        ((_, msg),) = self._call(_pdu(bytes.fromhex("D6AAB3FF81")))
        self.assertEqual(self._header(msg), {"tfvn": 3, "bypass_flag": 0, "control_flag": 1, "reserve": 1, "scid": 0x2AA,
                                             "vcid": 0x2C, "frame_length": 0x3FF, "fsn": 0x81})
        self.assertEqual(pmt.length(pmt.cdr(msg)), 0)

    def test_003_malformed_input_is_dropped(self):
        for msg in (pmt.PMT_T, pmt.cons(pmt.intern("no dict"), pmt.init_u8vector(9, [0] * 9)),
                    pmt.cons(pmt.make_dict(), pmt.intern("no bytes")), _pdu(bytes(4)), _pdu(b"")):
            self.assertEqual(self._call(msg), [])

    def test_004_publish_failure_is_not_raised(self):
        block = ccsds_reader()

        def fail(port, msg):
            raise RuntimeError("simulated publish failure")

        block.message_port_pub = fail
        block.decode_ccsds(_pdu(bytes(9)))  # must not raise


if __name__ == '__main__':
    gr_unittest.run(qa_ccsds_reader)
