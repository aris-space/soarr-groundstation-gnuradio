#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""TC from payload to payload without a flowgraph: every block's handler
called in turn, over the sizes that change the encapsulation header."""

from gnuradio import gr_unittest
import pmt

from gnuradio.soarr import (ccsds_reader, encapsulation_header, encapsulation_parser, sdls_authentication,
                            sdls_authentication_verify, sdls_decryption, sdls_encryption, sdls_header,
                            sdls_header_parser, tc_primary_header, tc_reassembler, tc_segmenter)

KEYS = {"crypt_key": "00112233445566778899AABBCCDDEEFF" * 2, "auth_key": "FFEEDDCCBBAA99887766554433221100" * 2}
COUNTER = 2**31 + 42  # more than a PMT long holds on Windows
SERVICES = ("none", "authentication", "authenticated_encryption")


class qa_sdls_rx_chain(gr_unittest.TestCase):

    def _run(self, steps, msg):
        for block, handler in steps:
            out = []
            block.message_port_pub = lambda port, m: out.append(m)
            getattr(block, handler)(msg)
            if not out:
                return None
            (msg,) = out
        return msg

    def _with_keys(self, msg, service):
        """What the Key Database adds for an SPI with this service."""
        meta = pmt.car(msg)
        for key, value in dict(KEYS, sdls_service=service).items():
            meta = pmt.dict_add(meta, pmt.intern(key), pmt.intern(value))
        meta = pmt.dict_add(meta, pmt.intern("sa_vcid"), pmt.from_long(4))
        return pmt.cons(meta, pmt.cdr(msg))

    def _transmit(self, payload, service):
        """The secured frame as bytes, all that crosses the link."""
        meta = pmt.dict_add(pmt.make_dict(), pmt.intern("spi"), pmt.from_long(1))
        meta = pmt.dict_add(meta, pmt.intern("sdls_counter"), pmt.from_uint64(COUNTER))
        msg = self._with_keys(pmt.cons(meta, pmt.init_u8vector(len(payload), list(payload))), service)
        msg = self._run([(encapsulation_header(), "add_header"), (tc_segmenter(max_frame_length=1024), "segment_packet"),
                         (tc_primary_header(scid=0x155, vcid=4), "build_header"),
                         (sdls_encryption(), "add_encryption"), (sdls_header(), "add_header"),
                         (sdls_authentication(), "add_authentication")], msg)
        return bytes(pmt.u8vector_elements(pmt.cdr(msg)))

    def _receive(self, frame, service):
        msg = pmt.cons(pmt.make_dict(), pmt.init_u8vector(len(frame), list(frame)))
        msg = self._run([(sdls_header_parser(), "parse_header")], msg)
        return self._run([(sdls_authentication_verify(), "verify_message"), (sdls_decryption(), "decrypt_message"),
                          (ccsds_reader(), "decode_ccsds"), (tc_reassembler(), "add_segment"), (encapsulation_parser(), "parse_packets")], self._with_keys(msg, service))

    def test_001_round_trip(self):
        for service in SERVICES:
            for size in (1, 5, 253, 254, 900):  # 2-byte encapsulation header up to 253, 4-byte above
                with self.subTest(service=service, size=size):
                    payload = bytes((i * 7) & 0xFF for i in range(size))
                    frame = self._transmit(payload, service)
                    self.assertEqual(((frame[2] & 3) << 8) | frame[3], len(frame) + 2 - 1)  # FECF included
                    self.assertEqual(bytes(pmt.u8vector_elements(pmt.cdr(self._receive(frame, service)))), payload)

    # Redirecting a command to another virtual channel or spacecraft is
    # caught as much as changing it.
    def test_002_changed_frame_is_rejected(self):
        for service in ("authentication", "authenticated_encryption"):
            frame = self._transmit(bytes(64), service)
            for index in (1, 2, 5, 8, 20, len(frame) - 1):  # 5: segment header
                changed = bytearray(frame)
                changed[index] ^= 0x04
                self.assertIsNone(self._receive(bytes(changed), service), f"{service}, byte {index}")


if __name__ == '__main__':
    gr_unittest.run(qa_sdls_rx_chain)
