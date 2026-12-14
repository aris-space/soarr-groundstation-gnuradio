#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import gr, gr_unittest
from Crypto.Cipher import AES
import pmt

from gnuradio.soarr import sdls_decryption

class qa_sdls_decryption(gr_unittest.TestCase):

    def setUp(self):
        self.tb = gr.top_block()
        self.block = sdls_decryption(decryption_state=True, nonce=b"\x00" * 8)
        self.published = []

    def tearDown(self):
        self.tb = None
        self.block = None
        self.published = []

    def _capture_pub(self):
        original_pub = self.block.message_port_pub

        def _capture(port, msg):
            self.published.append((port, msg))

        self.block.message_port_pub = _capture
        return original_pub

    def _restore_pub(self, original_pub):
        self.block.message_port_pub = original_pub

    def _make_pdu(self, payload_bytes, key_hex=None, counter=1):
        if key_hex is None:
            key_hex = "00112233445566778899AABBCCDDEEFF00112233445566778899AABBCCDDEEFF"
        meta = pmt.make_dict()
        meta = pmt.dict_add(meta, pmt.intern("crypt_key"), pmt.intern(key_hex))
        meta = pmt.dict_add(meta, pmt.intern("sdls_counter"), pmt.from_uint64(counter))
        return pmt.cons(meta, pmt.init_u8vector(len(payload_bytes), list(payload_bytes)))

    def _make_pdu_from_parts(self, meta, payload_obj):
        return pmt.cons(meta, payload_obj)

    def test_instance(self):
        instance = sdls_decryption()
        self.assertIsNotNone(instance)

    def test_001_state_false_passthrough(self):
        self.block.decryption_state = False
        msg = self._make_pdu(bytes([9, 8]), counter=5)

        original_pub = self._capture_pub()
        try:
            self.block.decrypt_message(msg)
        finally:
            self._restore_pub(original_pub)

        self.assertEqual(len(self.published), 1)
        out_port, out_msg = self.published[0]
        self.assertTrue(pmt.eqv(out_port, pmt.intern("out")))

        out_payload = bytes(pmt.u8vector_elements(pmt.cdr(out_msg)))
        self.assertEqual(out_payload, bytes([9, 8]))
        # Disabled, the block still drops its own key: nothing downstream
        # needs it, and it would otherwise reach every later block and sink.
        self.assertFalse(pmt.dict_has_key(pmt.car(out_msg), pmt.intern("crypt_key")))

    def test_002_aes_ctr_decrypts_payload_and_removes_key(self):
        self.block.decryption_state = True
        key_hex = "00112233445566778899AABBCCDDEEFF00112233445566778899AABBCCDDEEFF"
        counter = 0x1234
        plaintext = bytes([1, 2, 3, 4])
        ciphertext = AES.new(
            bytes.fromhex(key_hex),
            AES.MODE_CTR,
            nonce=bytes(8) + counter.to_bytes(4, "big"),
            initial_value=0,
        ).encrypt(plaintext)
        msg = self._make_pdu(ciphertext, key_hex=key_hex, counter=counter)

        original_pub = self._capture_pub()
        try:
            self.block.decrypt_message(msg)
        finally:
            self._restore_pub(original_pub)

        self.assertEqual(len(self.published), 1)
        out_port, out_msg = self.published[0]
        self.assertTrue(pmt.eqv(out_port, pmt.intern("out")))

        out_meta = pmt.car(out_msg)
        self.assertFalse(pmt.dict_has_key(out_meta, pmt.intern("crypt_key")))

        out_payload = bytes(pmt.u8vector_elements(pmt.cdr(out_msg)))
        self.assertEqual(out_payload, plaintext)

    def test_003_invalid_key_length_no_output(self):
        msg = self._make_pdu(bytes([1, 2, 3]), key_hex="0011", counter=1)

        original_pub = self._capture_pub()
        try:
            self.block.decrypt_message(msg)
        finally:
            self._restore_pub(original_pub)

        self.assertEqual(len(self.published), 0)

    def test_004_counter_overflow_no_output(self):
        msg = self._make_pdu(bytes([1, 2, 3]), counter=2**32)

        original_pub = self._capture_pub()
        try:
            self.block.decrypt_message(msg)
        finally:
            self._restore_pub(original_pub)

        self.assertEqual(len(self.published), 0)

    def test_005_missing_crypt_key_no_output(self):
        meta = pmt.make_dict()
        meta = pmt.dict_add(meta, pmt.intern("sdls_counter"), pmt.from_long(1))
        msg = self._make_pdu_from_parts(meta, pmt.init_u8vector(2, [1, 2]))

        original_pub = self._capture_pub()
        try:
            self.block.decrypt_message(msg)
        finally:
            self._restore_pub(original_pub)

        self.assertEqual(len(self.published), 0)

    def test_006_missing_counter_no_output(self):
        meta = pmt.make_dict()
        meta = pmt.dict_add(
            meta,
            pmt.intern("crypt_key"),
            pmt.intern("00112233445566778899AABBCCDDEEFF00112233445566778899AABBCCDDEEFF"),
        )
        msg = self._make_pdu_from_parts(meta, pmt.init_u8vector(2, [1, 2]))

        original_pub = self._capture_pub()
        try:
            self.block.decrypt_message(msg)
        finally:
            self._restore_pub(original_pub)

        self.assertEqual(len(self.published), 0)

    def test_007_non_dict_meta_dropped_cleanly(self):
        msg = self._make_pdu_from_parts(pmt.PMT_T, pmt.init_u8vector(2, [1, 2]))

        original_pub = self._capture_pub()
        try:
            result = self.block.decrypt_message(msg)
        finally:
            self._restore_pub(original_pub)

        self.assertIsNone(result)
        self.assertEqual(len(self.published), 0)

    def test_008_non_u8vector_payload_dropped_cleanly(self):
        meta = pmt.make_dict()
        meta = pmt.dict_add(
            meta,
            pmt.intern("crypt_key"),
            pmt.intern("00112233445566778899AABBCCDDEEFF00112233445566778899AABBCCDDEEFF"),
        )
        meta = pmt.dict_add(meta, pmt.intern("sdls_counter"), pmt.from_long(1))
        msg = self._make_pdu_from_parts(meta, pmt.from_long(123))

        original_pub = self._capture_pub()
        try:
            result = self.block.decrypt_message(msg)
        finally:
            self._restore_pub(original_pub)

        self.assertIsNone(result)
        self.assertEqual(len(self.published), 0)

    def test_009_nonce_validation_in_constructor(self):
        with self.assertRaises(ValueError):
            sdls_decryption(nonce=b"\x00" * 7)

    def test_010_nonce_type_validation_in_constructor(self):
        with self.assertRaises(TypeError):
            sdls_decryption(nonce=0x1234)

    def test_011_publish_failure_dropped_cleanly(self):
        key_hex = "00112233445566778899AABBCCDDEEFF00112233445566778899AABBCCDDEEFF"
        counter = 0x1234
        plaintext = bytes([1, 2, 3, 4])
        ciphertext = AES.new(
            bytes.fromhex(key_hex),
            AES.MODE_CTR,
            nonce=bytes(8) + counter.to_bytes(4, "big"),
            initial_value=0,
        ).encrypt(plaintext)
        msg = self._make_pdu(ciphertext, key_hex=key_hex, counter=counter)

        def _raise_on_publish(port, out_msg):
            raise RuntimeError("forced publish failure")

        self.block.message_port_pub = _raise_on_publish
        result = self.block.decrypt_message(msg)
        self.assertIsNone(result)

    def test_012_top_level_counter_pmt_nil_not_confused_with_absent(self):
        """A top-level sdls_counter explicitly set to PMT_NIL is present,
        not absent - it must not be silently overridden by a nested
        sdls.security_header.sdls_counter fallback."""
        key_hex = "00112233445566778899AABBCCDDEEFF00112233445566778899AABBCCDDEEFF"
        nested_counter = 5
        plaintext = bytes([1, 2, 3, 4])
        ciphertext = AES.new(
            bytes.fromhex(key_hex),
            AES.MODE_CTR,
            nonce=bytes(8) + nested_counter.to_bytes(4, "big"),
            initial_value=0,
        ).encrypt(plaintext)

        meta = pmt.make_dict()
        meta = pmt.dict_add(meta, pmt.intern("crypt_key"), pmt.intern(key_hex))
        meta = pmt.dict_add(meta, pmt.intern("sdls_counter"), pmt.PMT_NIL)

        nested_header = pmt.make_dict()
        nested_header = pmt.dict_add(nested_header, pmt.intern("sdls_counter"), pmt.from_long(nested_counter))
        nested_sdls = pmt.make_dict()
        nested_sdls = pmt.dict_add(nested_sdls, pmt.intern("security_header"), nested_header)
        meta = pmt.dict_add(meta, pmt.intern("sdls"), nested_sdls)

        msg = self._make_pdu_from_parts(meta, pmt.init_u8vector(len(ciphertext), list(ciphertext)))

        original_pub = self._capture_pub()
        try:
            self.block.decrypt_message(msg)
        finally:
            self._restore_pub(original_pub)

        self.assertEqual(len(self.published), 0)


if __name__ == '__main__':
    gr_unittest.run(qa_sdls_decryption)
