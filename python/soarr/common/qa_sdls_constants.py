#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import gr_unittest

from gnuradio.soarr.common import sdls_constants as sc


class qa_sdls_constants(gr_unittest.TestCase):

    # The layout agreed for the link: nonce 8, SDLS counter 4, block
    # counter 4 bytes.
    def test_001_counter_block_layout(self):
        nonce = bytes(range(1, 9))
        self.assertEqual(sc.message_prefix(nonce, 0x01020304), nonce + bytes.fromhex("01020304"))
        self.assertEqual((sc.NONCE_LEN, sc.SDLS_COUNTER_BYTES, sc.BLOCK_COUNTER_BYTES), (8, 4, 4))

    # The counter range is exactly what SDLS_COUNTER_BYTES can hold.
    def test_002_counter_range_matches_its_width(self):
        self.assertEqual(sc.SDLS_COUNTER_MIN, 0)
        sc.SDLS_COUNTER_MAX.to_bytes(sc.SDLS_COUNTER_BYTES, "big")
        with self.assertRaises(OverflowError):
            (sc.SDLS_COUNTER_MAX + 1).to_bytes(sc.SDLS_COUNTER_BYTES, "big")

    def test_003_bad_nonce_or_counter_raises(self):
        for nonce, counter in ((bytes(7), 0), (bytes(14), 0), (bytes(8), -1), (bytes(8), 2**32)):
            with self.assertRaises(ValueError):
                sc.message_prefix(nonce, counter)
        with self.assertRaises(TypeError):
            sc.check_nonce(0x1234)


if __name__ == '__main__':
    gr_unittest.run(qa_sdls_constants)
