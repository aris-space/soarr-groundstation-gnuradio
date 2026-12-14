#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import gr, gr_unittest, digital
import pmt
import time
from types import MethodType
from pathlib import Path

from Crypto.Cipher import AES
from Crypto.Hash import CMAC

from gnuradio.soarr import inject_db
from gnuradio.soarr import bch_encoder
from gnuradio.soarr import cltu_framer
from gnuradio.soarr import data_creator
from gnuradio.soarr import db_client
from gnuradio.soarr import encapsulation_header
from gnuradio.soarr.common import encapsulation_packet
from gnuradio.soarr.common.db_client import TEST_AUTH_KEY, TEST_CRYPT_KEY
from gnuradio.soarr import lfsr_scrambler
from gnuradio.soarr import sdls_authentication
from gnuradio.soarr import sdls_encryption
from gnuradio.soarr import sdls_header
from gnuradio.soarr import system_tester
from gnuradio.soarr import tc_primary_header


LAYOUT_DB_TYPE = 0
LAYOUT_SDLS_ENABLED = True
LAYOUT_TC_SCID = 0 # Default
LAYOUT_TC_VCID = 0 # Default

SCRAMBLER_SEED = 0xFF

BCH_POLYNOMIAL = 0xC5

CLTU_START_SEQUENCE = 0xEB90
CLTU_TAIL_SEQUENCE = 0xC5C5C5C5C5C5C579

# CCSDS 232.0-B-4's FECF: 16-bit CRC-CCITT (poly 0x1021, init 0xFFFF, no
# reflection, no final XOR) - not the 32-bit CRC-32/Ethernet parameters
# this previously used, which didn't match either the FECF's real 2-byte
# width or tc_primary_header's own additional_crc_bytes=2
# assumption.
CRC_APPEND_NUM_BITS = 16
CRC_APPEND_POLYNOMIAL = 0x1021
CRC_APPEND_INITIAL_VALUE = 0xFFFF
CRC_APPEND_FINAL_XOR = 0x0000
CRC_APPEND_INPUT_REFLECTED = False
CRC_APPEND_RESULT_REFLECTED = False
CRC_APPEND_SWAP_ENDIANNESS = False
CRC_APPEND_SKIP_HEADER_BYTES = 0

# Real-handler chain run (test_013): the layout's db_client dummy entry
# (SCID 0x155, SPI 1, VCID 0x12) with distinctive counters.
REAL_CHAIN_SCID = 0x155
REAL_CHAIN_SPI = 1
REAL_CHAIN_VCID = 0x12
REAL_CHAIN_SDLS_COUNTER = 0x1234
REAL_CHAIN_VCID_COUNTER = 0x56
REAL_CHAIN_PAYLOAD = bytes([0xDE, 0xAD, 0xBE, 0xEF, 0x01, 0x02])
TC_HEADER_BYTES = 5
MAC_BYTES = 16
DEFAULT_NONCE = b"\x00" * 14


def _crc16_ccitt(data):
    """CRC-16/CCITT with crc_append's parameters above, computed independently."""
    crc = CRC_APPEND_INITIAL_VALUE
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ CRC_APPEND_POLYNOMIAL) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc ^ CRC_APPEND_FINAL_XOR


class layout(gr.top_block):
    """Test layout wiring all non-qa SOARR blocks left-to-right, top-to-bottom."""

    def __init__(self):
        """Instantiate the full SOARR message-flow test layout."""
        gr.top_block.__init__(self, "soarr_layout_test")

        # Row 1: Inject DB path
        self.inject_db = inject_db()
        self.db_client = db_client(type=LAYOUT_DB_TYPE)
        self.encapsulation_header = encapsulation_header(user_defined_field=0)

        # Row 2: SDLS protection path
        self.sdls_encryption = sdls_encryption(encryption_state=LAYOUT_SDLS_ENABLED)
        self.sdls_authentication = sdls_authentication(authentication_state=LAYOUT_SDLS_ENABLED)
        self.sdls_header = sdls_header(iv_length_bytes=2)

        # Row 3: TC framing path
        self.tc_primary_header = tc_primary_header(scid=LAYOUT_TC_SCID, vcid=LAYOUT_TC_VCID)
        self.crc_append = digital.crc_append(
            CRC_APPEND_NUM_BITS,
            CRC_APPEND_POLYNOMIAL,
            CRC_APPEND_INITIAL_VALUE,
            CRC_APPEND_FINAL_XOR,
            CRC_APPEND_INPUT_REFLECTED,
            CRC_APPEND_RESULT_REFLECTED,
            CRC_APPEND_SWAP_ENDIANNESS,
            CRC_APPEND_SKIP_HEADER_BYTES,
        )

        # Row 4: Channel coding path
        self.lfsr_scrambler = lfsr_scrambler(seed=SCRAMBLER_SEED, register_length=8)
        self.bch_encoder = bch_encoder(generator_polynomial=BCH_POLYNOMIAL)
        self.cltu_framer = cltu_framer(start_sequence=CLTU_START_SEQUENCE, tail_sequence=CLTU_TAIL_SEQUENCE)

        # Row 5: Ground tooling, not part of the signal chain (fed manually by tests, not msg_connect-wired).
        self.system_tester = system_tester(stats_path=None)

        # Internal DB request/response wiring.
        self.msg_connect((self.inject_db, "db_call"), (self.db_client, "db_call"))
        self.msg_connect((self.db_client, "db_callback"), (self.inject_db, "db_callback"))

        # Left-to-right, top-to-bottom functional flow.
        self.msg_connect((self.inject_db, "out"), (self.encapsulation_header, "in"))
        self.msg_connect((self.encapsulation_header, "out"), (self.sdls_encryption, "in"))
        self.msg_connect((self.sdls_encryption, "out"), (self.sdls_authentication, "in"))
        self.msg_connect((self.sdls_authentication, "out"), (self.sdls_header, "in"))
        self.msg_connect((self.sdls_header, "out"), (self.tc_primary_header, "in"))
        self.msg_connect((self.tc_primary_header, "out"), (self.crc_append, "in"))
        self.msg_connect((self.crc_append, "out"), (self.lfsr_scrambler, "in"))
        self.msg_connect((self.lfsr_scrambler, "out"), (self.bch_encoder, "message"))
        self.msg_connect((self.bch_encoder, "codewords"), (self.cltu_framer, "in"))

class qa_tx_chain(gr_unittest.TestCase):

    def setUp(self):
        """Create a fresh flowgraph for each test case."""
        self.tb = layout()

    def tearDown(self):
        """Stop and release the test flowgraph after each test case."""
        if self.tb is not None:
            try:
                self.tb.stop()
                self.tb.wait()
            except Exception:
                pass
        self.tb = None

    def test_instance(self):
        """Test that layout can be instantiated."""
        self.assertIsNotNone(self.tb)
        self.assertIsNotNone(self.tb.inject_db)
        self.assertIsNotNone(self.tb.db_client)
        self.assertIsNotNone(self.tb.encapsulation_header)
        self.assertIsNotNone(self.tb.sdls_encryption)
        self.assertIsNotNone(self.tb.sdls_authentication)
        self.assertIsNotNone(self.tb.sdls_header)
        self.assertIsNotNone(self.tb.tc_primary_header)
        self.assertIsNotNone(self.tb.crc_append)
        self.assertIsNotNone(self.tb.lfsr_scrambler)
        self.assertIsNotNone(self.tb.bch_encoder)
        self.assertIsNotNone(self.tb.cltu_framer)
        self.assertIsNotNone(self.tb.system_tester)


    def test_001_simple_setup(self):
        """Test full flowgraph can start and stop cleanly."""
        self.tb.start()
        self.tb.stop()
        self.tb.wait()

    def _pmt_get_int(self, meta, key):
        """Read an integer PMT value from metadata or fail the test."""
        value = pmt.dict_ref(meta, pmt.intern(key), pmt.PMT_NIL)
        if pmt.eqv(value, pmt.PMT_NIL):
            self.fail(f"Missing expected metadata key '{key}'")

        try:
            return int(pmt.to_long(value))
        except Exception:
            try:
                return int(pmt.to_uint64(value))
            except Exception as exc:
                self.fail(f"Metadata key '{key}' is not an integer PMT: {exc}")

    def _capture_port(self, block, port_name, captured):
        """Capture and forward messages published on a specific port."""
        original_pub = block.message_port_pub

        def _capture(port, msg):
            """Record matching port traffic while preserving the original publish call."""
            if pmt.eqv(port, pmt.intern(port_name)):
                captured.append(msg)
            original_pub(port, msg)

        block.message_port_pub = _capture
        return original_pub

    def _capture_specific_port(self, block, port_name, captured):
        """Capture messages from one port without forwarding them onward."""
        original_pub = block.message_port_pub

        def _capture(port, msg):
            """Record matching port traffic for later assertions."""
            if pmt.eqv(port, pmt.intern(port_name)):
                captured.append(msg)

        block.message_port_pub = _capture
        return original_pub

    def _restore_port(self, block, original_pub):
        """Restore the block's original message publisher."""
        block.message_port_pub = original_pub

    def _make_pdu(self, meta=None, payload_bytes=b""):
        """Build a GNU Radio PDU from metadata and payload bytes."""
        if meta is None:
            meta = pmt.make_dict()
        return pmt.cons(meta, pmt.init_u8vector(len(payload_bytes), list(payload_bytes)))

    def _bind_passthrough(self, block, method_name, in_port, out_port):
        """Replace a block handler with a pass-through shim for topology testing."""
        def _handler(this, msg):
            """Forward the incoming message to the configured output port."""
            this.message_port_pub(pmt.intern(out_port), msg)

        _handler.__name__ = method_name
        setattr(block, method_name, MethodType(_handler, block))
        block.set_msg_handler(pmt.intern(in_port), getattr(block, method_name))

    def test_002_end_to_end_message_routing(self):
        """Inject one PDU and verify it reaches final output through all wired stages."""

        FRAME_SEQUENCE_NUMBER = 7
        PAYLOAD_BYTES = bytes([0xDE, 0xAD, 0xBE, 0xEF])

        # Replace all real handlers with pass-through shims to verify the message routing and integrity through the layout.
        self._bind_passthrough(self.tb.inject_db, "send_db_call", "in", "db_call")
        self._bind_passthrough(self.tb.db_client, "make_db_call", "db_call", "db_callback")
        self._bind_passthrough(self.tb.inject_db, "send_msg_out", "db_callback", "out")
        self._bind_passthrough(self.tb.encapsulation_header, "add_header", "in", "out")
        self._bind_passthrough(self.tb.sdls_encryption, "add_encryption", "in", "out")
        self._bind_passthrough(self.tb.sdls_authentication, "add_authentication", "in", "out")
        self._bind_passthrough(self.tb.sdls_header, "add_header", "in", "out")
        self._bind_passthrough(self.tb.tc_primary_header, "build_header", "in", "out")
        self._bind_passthrough(self.tb.lfsr_scrambler, "handle_msg", "in", "out")
        self._bind_passthrough(self.tb.bch_encoder, "encode_bch", "message", "codewords")
        self._bind_passthrough(self.tb.cltu_framer, "add_sequences", "in", "out")

        # Capture the pdu_out outputs
        captured = []
        original_pub = self._capture_port(self.tb.cltu_framer, "out", captured)

        # Build a test PDU with metadata and payload to inject into the flowgraph.
        meta = pmt.make_dict()
        meta = pmt.dict_add(meta, pmt.intern("frame_sequence_number"), pmt.from_long(FRAME_SEQUENCE_NUMBER))
        payload = pmt.init_u8vector(len(PAYLOAD_BYTES), list(PAYLOAD_BYTES))
        pdu_in = pmt.cons(meta, payload)

        # Start the flowgraph and inject the test PDU
        self.tb.start()
        self.tb.inject_db.to_basic_block()._post(pmt.intern("in"), pdu_in)

        for _ in range(50):
            if captured:
                break
            time.sleep(0.01)

        self.tb.stop()
        self.tb.wait()

        # Restore the original publisher for the final block to avoid side effects on other tests.
        self._restore_port(self.tb.cltu_framer, original_pub)

        # Verify the captured message. With the real GNU Radio CRC append block in the chain,
        # payload should be the original payload plus a 2-byte FECF (CCSDS 232.0-B-4)
        # while metadata is preserved.
        self.assertEqual(len(captured), 1)
        out_msg = captured[0]
        out_meta = pmt.car(out_msg)
        out_body = pmt.cdr(out_msg)
        out_bytes = bytes(pmt.u8vector_elements(out_body))

        self.assertEqual(self._pmt_get_int(out_meta, "frame_sequence_number"), FRAME_SEQUENCE_NUMBER)
        self.assertEqual(out_bytes[:len(PAYLOAD_BYTES)], PAYLOAD_BYTES)
        self.assertEqual(len(out_bytes), len(PAYLOAD_BYTES) + 2)

    def test_003_dbclient_distinct_spi_entries_for_same_scid(self):
        """Verify one SCID can resolve to multiple distinct SPI entries with unique material."""

        TEST_SCID = 341
        TEST_SPI_1 = 1
        TEST_SPI_2 = 2
        TEST_VCID_1 = 18
        TEST_VCID_2 = 5
        TEST_SDLS_COUNTER_1 = 0
        TEST_SDLS_COUNTER_2 = 120
        TEST_VCID_COUNTER_1 = 0
        TEST_VCID_COUNTER_2 = 44

        # Use a real db_client instance with the example YAML
        # to verify it can resolve two distinct SPI entries for the same SCID and that the returned metadata contains expected fields with different values.
        yaml_path = Path(__file__).resolve().parents[3] / "examples" / "db_client_example.yaml"
        client = db_client(type=1, yaml_path=str(yaml_path))

        # Capture the db_callback outputs
        captured = []
        original_pub = self._capture_specific_port(client, "db_callback", captured)

        def _query(scid, spi):
            """Issue a DB query for one SCID/SPI pair."""
            meta = pmt.make_dict()
            meta = pmt.dict_add(meta, pmt.intern("scid"), pmt.from_long(scid))
            meta = pmt.dict_add(meta, pmt.intern("spi"), pmt.from_long(spi))
            msg = pmt.cons(meta, pmt.PMT_NIL)
            client.make_db_call(msg)

        try:
            _query(TEST_SCID, TEST_SPI_1) # SCID 341 with SPI 1 should return one entry
            _query(TEST_SCID, TEST_SPI_2) # SCID 341 with SPI 2 should return an other entry
        finally:
            self._restore_port(client, original_pub)

        # Wait for both callbacks to be captured
        self.assertEqual(len(captured), 2)

        first_meta = pmt.car(captured[0])
        second_meta = pmt.car(captured[1])

        # Verify both entries have the same SCID but different VCIDs
        self.assertEqual(self._pmt_get_int(first_meta, "vcid"), TEST_VCID_1)
        self.assertEqual(self._pmt_get_int(second_meta, "vcid"), TEST_VCID_2)

        # Verify both entries have cryptographic keys and that they are different
        first_crypt = pmt.symbol_to_string(pmt.dict_ref(first_meta, pmt.intern("crypt_key"), pmt.PMT_NIL))
        second_crypt = pmt.symbol_to_string(pmt.dict_ref(second_meta, pmt.intern("crypt_key"), pmt.PMT_NIL))
        first_auth = pmt.symbol_to_string(pmt.dict_ref(first_meta, pmt.intern("auth_key"), pmt.PMT_NIL))
        second_auth = pmt.symbol_to_string(pmt.dict_ref(second_meta, pmt.intern("auth_key"), pmt.PMT_NIL))

        self.assertNotEqual(first_crypt, second_crypt)
        self.assertNotEqual(first_auth, second_auth)

        # Verify both entries have sequence counters and that they are different
        first_sdls = self._pmt_get_int(first_meta, "sdls_counter")
        second_sdls = self._pmt_get_int(second_meta, "sdls_counter")
        first_vcid_counter = self._pmt_get_int(first_meta, "vcid_counter")
        second_vcid_counter = self._pmt_get_int(second_meta, "vcid_counter")

        self.assertEqual(first_sdls, TEST_SDLS_COUNTER_1)
        self.assertEqual(first_vcid_counter, TEST_VCID_COUNTER_1)
        self.assertEqual(second_sdls, TEST_SDLS_COUNTER_2)
        self.assertEqual(second_vcid_counter, TEST_VCID_COUNTER_2)

    def test_004_tc_primary_header_real_handler(self):
        """Verify the real TC primary header block populates SCID/VCID defaults and keeps upstream sequence metadata."""

        TEST_SCID = 0x155
        TEST_VCID = 0x12
        TEST_SEQUENCE_NUMBER = 9
        TEST_VCID_COUNTER = 0
        PAYLOAD_BYTES = bytes([0x11, 0x22, 0x33])

        block = tc_primary_header(scid=TEST_SCID, vcid=TEST_VCID)
        captured = []
        original_pub = self._capture_specific_port(block, "out", captured)

        meta = pmt.make_dict()
        meta = pmt.dict_add(meta, pmt.intern("vcid_counter"), pmt.from_long(TEST_VCID_COUNTER))
        payload = pmt.init_u8vector(len(PAYLOAD_BYTES), list(PAYLOAD_BYTES))
        msg = pmt.cons(meta, payload)

        try:
            block.build_header(msg)
        finally:
            self._restore_port(block, original_pub)

        self.assertEqual(len(captured), 1)

        out_msg = captured[0]
        out_meta = pmt.car(out_msg)
        out_body = pmt.cdr(out_msg)
        out_bytes = bytes(pmt.u8vector_elements(out_body))

        self.assertEqual(self._pmt_get_int(out_meta, "scid"), TEST_SCID)
        self.assertEqual(self._pmt_get_int(out_meta, "vcid"), TEST_VCID)
        self.assertFalse(pmt.dict_has_key(out_meta, pmt.intern("vcid_counter")))
        self.assertEqual(out_bytes[-len(PAYLOAD_BYTES):], PAYLOAD_BYTES)

    def test_005_sdls_header_real_handler(self):
        """Verify the real SDLS header block prepends SPI and IV bytes and removes consumed metadata."""

        FRAME_ID = 21
        SPI_BYTES = bytes([0x12, 0x34])
        SDLS_COUNTER = 0
        PAYLOAD_BYTES = bytes([0x55, 0x66, 0x77])

        block = sdls_header(iv_length_bytes=2)
        captured = []
        original_pub = self._capture_specific_port(block, "out", captured)

        meta = pmt.make_dict()
        meta = pmt.dict_add(meta, pmt.intern("spi"), pmt.init_u8vector(len(SPI_BYTES), list(SPI_BYTES)))
        meta = pmt.dict_add(meta, pmt.intern("sdls_counter"), pmt.from_long(SDLS_COUNTER))
        meta = pmt.dict_add(meta, pmt.intern("frame_id"), pmt.from_long(FRAME_ID))
        msg = pmt.cons(meta, pmt.init_u8vector(len(PAYLOAD_BYTES), list(PAYLOAD_BYTES)))

        try:
            block.add_header(msg)
        finally:
            self._restore_port(block, original_pub)

        self.assertEqual(len(captured), 1)

        out_msg = captured[0]
        out_meta = pmt.car(out_msg)
        out_body = pmt.cdr(out_msg)
        out_bytes = bytes(pmt.u8vector_elements(out_body))

        self.assertTrue(pmt.dict_has_key(out_meta, pmt.intern("frame_id")))
        self.assertFalse(pmt.dict_has_key(out_meta, pmt.intern("spi")))
        self.assertEqual(out_bytes, SPI_BYTES + SDLS_COUNTER.to_bytes(2, byteorder="big") + PAYLOAD_BYTES)

    def test_006_sdls_encryption_real_handler(self):
        """Verify the real SDLS encryption block encrypts with AES-CTR and removes the key from metadata."""

        FRAME_ID = 42
        KEY_BYTES = bytes(range(32))
        COUNTER = 23
        PAYLOAD_BYTES = bytes([0x10, 0x20, 0x30, 0x40, 0x50])

        block = sdls_encryption(encryption_state=True, nonce=b"\x00" * 14)
        captured = []
        original_pub = self._capture_specific_port(block, "out", captured)
        expected_ciphertext = AES.new(KEY_BYTES, AES.MODE_CTR, nonce=b"\x00" * 14, initial_value=COUNTER).encrypt(PAYLOAD_BYTES)

        meta = pmt.make_dict()
        meta = pmt.dict_add(meta, pmt.intern("crypt_key"), pmt.intern(KEY_BYTES.hex().upper()))
        meta = pmt.dict_add(meta, pmt.intern("sdls_counter"), pmt.from_long(COUNTER))
        meta = pmt.dict_add(meta, pmt.intern("frame_id"), pmt.from_long(FRAME_ID))
        msg = pmt.cons(meta, pmt.init_u8vector(len(PAYLOAD_BYTES), list(PAYLOAD_BYTES)))

        try:
            block.add_encryption(msg)
        finally:
            self._restore_port(block, original_pub)

        self.assertEqual(len(captured), 1)

        out_msg = captured[0]
        out_meta = pmt.car(out_msg)
        out_body = pmt.cdr(out_msg)
        out_bytes = bytes(pmt.u8vector_elements(out_body))

        self.assertTrue(pmt.dict_has_key(out_meta, pmt.intern("sdls_counter")))
        self.assertTrue(pmt.dict_has_key(out_meta, pmt.intern("frame_id")))
        self.assertFalse(pmt.dict_has_key(out_meta, pmt.intern("crypt_key")))
        self.assertEqual(self._pmt_get_int(out_meta, "sdls_counter"), COUNTER)
        self.assertEqual(out_bytes, expected_ciphertext)

    def test_007_sdls_authentication_real_handler(self):
        """Verify the real SDLS authentication block appends a CMAC tag and removes the auth key."""

        FRAME_ID = 99
        KEY_BYTES = bytes(range(32, 64))
        COUNTER = 31
        PAYLOAD_BYTES = bytes([0xA1, 0xB2, 0xC3, 0xD4])

        block = sdls_authentication(authentication_state=True, nonce=b"\x00" * 14)
        captured = []
        original_pub = self._capture_specific_port(block, "out", captured)
        mac_input = b"\x00" * 14 + COUNTER.to_bytes(2, byteorder="big", signed=False) + PAYLOAD_BYTES
        expected_tag = CMAC.new(KEY_BYTES, ciphermod=AES)
        expected_tag.update(mac_input)
        expected_tag_bytes = expected_tag.digest()

        meta = pmt.make_dict()
        meta = pmt.dict_add(meta, pmt.intern("auth_key"), pmt.intern(KEY_BYTES.hex().upper()))
        meta = pmt.dict_add(meta, pmt.intern("sdls_counter"), pmt.from_long(COUNTER))
        meta = pmt.dict_add(meta, pmt.intern("frame_id"), pmt.from_long(FRAME_ID))
        msg = pmt.cons(meta, pmt.init_u8vector(len(PAYLOAD_BYTES), list(PAYLOAD_BYTES)))

        try:
            block.add_authentication(msg)
        finally:
            self._restore_port(block, original_pub)

        self.assertEqual(len(captured), 1)

        out_msg = captured[0]
        out_meta = pmt.car(out_msg)
        out_body = pmt.cdr(out_msg)
        out_bytes = bytes(pmt.u8vector_elements(out_body))

        self.assertTrue(pmt.dict_has_key(out_meta, pmt.intern("sdls_counter")))
        self.assertTrue(pmt.dict_has_key(out_meta, pmt.intern("frame_id")))
        self.assertFalse(pmt.dict_has_key(out_meta, pmt.intern("auth_key")))
        self.assertEqual(self._pmt_get_int(out_meta, "sdls_counter"), COUNTER)
        self.assertEqual(out_bytes, PAYLOAD_BYTES + expected_tag_bytes)

    def test_008_encapsulation_header_real_handler(self):
        """Verify the real encapsulation header block prepends the expected CCSDS header bytes."""

        FRAME_ID = 77
        PAYLOAD_BYTES = bytes([0x01, 0x02, 0x03])

        block = encapsulation_header(user_defined_field=0)
        captured = []
        original_pub = self._capture_specific_port(block, "out", captured)

        meta = pmt.make_dict()
        meta = pmt.dict_add(meta, pmt.intern("frame_id"), pmt.from_long(FRAME_ID))
        msg = pmt.cons(meta, pmt.init_u8vector(len(PAYLOAD_BYTES), list(PAYLOAD_BYTES)))

        try:
            block.add_header(msg)
        finally:
            self._restore_port(block, original_pub)

        self.assertEqual(len(captured), 1)

        out_msg = captured[0]
        out_meta = pmt.car(out_msg)
        out_body = pmt.cdr(out_msg)
        out_bytes = bytes(pmt.u8vector_elements(out_body))

        self.assertTrue(pmt.dict_has_key(out_meta, pmt.intern("frame_id")))
        self.assertEqual(out_bytes, bytes([0xFD, 0x05]) + PAYLOAD_BYTES)

    def test_009_lfsr_scrambler_real_handler(self):
        """Verify the real LFSR scrambler XORs payload bytes with the CCSDS randomizer sequence."""

        FRAME_ID = 88
        PAYLOAD_BYTES = bytes([0x00])

        block = lfsr_scrambler(seed=0xFF, register_length=8)
        captured = []
        original_pub = self._capture_specific_port(block, "out", captured)

        meta = pmt.make_dict()
        meta = pmt.dict_add(meta, pmt.intern("frame_id"), pmt.from_long(FRAME_ID))
        msg = pmt.cons(meta, pmt.init_u8vector(len(PAYLOAD_BYTES), list(PAYLOAD_BYTES)))

        try:
            block.handle_msg(msg)
        finally:
            self._restore_port(block, original_pub)

        self.assertEqual(len(captured), 1)

        out_msg = captured[0]
        out_meta = pmt.car(out_msg)
        out_body = pmt.cdr(out_msg)
        out_bytes = bytes(pmt.u8vector_elements(out_body))

        self.assertTrue(pmt.dict_has_key(out_meta, pmt.intern("frame_id")))
        self.assertEqual(out_bytes, bytes([0xFF]))

    def test_010_bch_encoder_real_handler(self):
        """Verify the real BCH encoder emits a 64-bit codeword with expected parity bits for one code block."""

        FRAME_ID = 101
        PAYLOAD_BYTES = bytes([0x00] * 7)
        EXPECTED_PARITY_BYTE = 0xFE

        block = bch_encoder(generator_polynomial=0xC5)
        captured = []
        original_pub = self._capture_specific_port(block, "codewords", captured)

        meta = pmt.make_dict()
        meta = pmt.dict_add(meta, pmt.intern("frame_id"), pmt.from_long(FRAME_ID))
        msg = pmt.cons(meta, pmt.init_u8vector(len(PAYLOAD_BYTES), list(PAYLOAD_BYTES)))

        try:
            block.encode_bch(msg)
        finally:
            self._restore_port(block, original_pub)

        self.assertEqual(len(captured), 1)

        out_msg = captured[0]
        out_meta = pmt.car(out_msg)
        out_body = pmt.cdr(out_msg)
        out_bytes = bytes(pmt.u8vector_elements(out_body))

        self.assertTrue(pmt.dict_has_key(out_meta, pmt.intern("frame_id")))
        self.assertEqual(len(out_bytes), 8)
        self.assertEqual(out_bytes[:7], PAYLOAD_BYTES)
        self.assertEqual(out_bytes[7], EXPECTED_PARITY_BYTE)

    def test_011_cltu_framer_real_handler(self):
        """Verify the real CLTU framer prepends the start sequence and appends the tail sequence."""

        FRAME_ID = 202
        START_SEQUENCE = 0xEB90
        TAIL_SEQUENCE = 0xC5C5C5C5C5C5C579
        PAYLOAD_BYTES = bytes([0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08])

        block = cltu_framer(start_sequence=START_SEQUENCE, tail_sequence=TAIL_SEQUENCE)
        captured = []
        original_pub = self._capture_specific_port(block, "out", captured)

        meta = pmt.make_dict()
        meta = pmt.dict_add(meta, pmt.intern("frame_id"), pmt.from_long(FRAME_ID))
        msg = pmt.cons(meta, pmt.init_u8vector(len(PAYLOAD_BYTES), list(PAYLOAD_BYTES)))

        try:
            block.add_sequences(msg)
        finally:
            self._restore_port(block, original_pub)

        self.assertEqual(len(captured), 1)

        out_msg = captured[0]
        out_meta = pmt.car(out_msg)
        out_body = pmt.cdr(out_msg)
        out_bytes = bytes(pmt.u8vector_elements(out_body))

        self.assertTrue(pmt.dict_has_key(out_meta, pmt.intern("frame_id")))
        self.assertEqual(out_bytes, bytes.fromhex("EB90") + PAYLOAD_BYTES + bytes.fromhex("C5C5C5C5C5C5C579"))

    def test_012_system_tester_tracks_real_tx_chain_output(self):
        """Verify system_tester tracks a packet through the real, unmodified TX chain.

        telecommand.tc_header.vcid_counter survives every block in this
        chain unchanged (confirmed directly: tc_primary_header only
        deletes a top-level vcid_counter key, and inject_db never writes
        one there - only nested), so it's read from cltu_framer's real
        captured output as-is, with no patching. bch_encoder encodes the
        frame into one PDU of codewords, so cltu_framer publishes exactly
        one CLTU for a single injected packet, handed to handle_received
        as-is. There is no RX/decode chain in this test file, so the
        received payload is the fully encoded transmission unit, not a
        byte match for the original payload - this test verifies packet
        tracking through the real chain, not round-trip byte equality.
        """
        VCID_COUNTER = 0
        PAYLOAD_BYTES = bytes([0xAA, 0xBB, 0xCC, 0xDD])

        # Must match self.db_client's type=0 dummy-mode defaults (scid=0x155,
        # spi=1) so the query resolves to its one dummy entry.
        DB_QUERY_SCID = 0x155
        DB_QUERY_SPI = 1
        DB_QUERY_BYPASS = False
        DB_QUERY_CONTROL = False

        original_tc_header = pmt.dict_add(pmt.make_dict(), pmt.intern("vcid_counter"), pmt.from_long(VCID_COUNTER))
        original_telecommand = pmt.dict_add(pmt.make_dict(), pmt.intern("tc_header"), original_tc_header)
        original_meta = pmt.dict_add(pmt.make_dict(), pmt.intern("telecommand"), original_telecommand)
        original_pdu = pmt.cons(original_meta, pmt.init_u8vector(len(PAYLOAD_BYTES), list(PAYLOAD_BYTES)))
        self.tb.system_tester.handle_original(original_pdu)

        captured = []
        original_pub = self._capture_specific_port(self.tb.cltu_framer, "out", captured)

        query_meta = pmt.make_dict()
        query_meta = pmt.dict_add(query_meta, pmt.intern("scid"), pmt.from_long(DB_QUERY_SCID))
        query_meta = pmt.dict_add(query_meta, pmt.intern("spi"), pmt.from_long(DB_QUERY_SPI))
        query_meta = pmt.dict_add(query_meta, pmt.intern("bypass"), pmt.from_bool(DB_QUERY_BYPASS))
        query_meta = pmt.dict_add(query_meta, pmt.intern("control"), pmt.from_bool(DB_QUERY_CONTROL))
        query_pdu = pmt.cons(query_meta, pmt.init_u8vector(len(PAYLOAD_BYTES), list(PAYLOAD_BYTES)))

        self.tb.start()
        self.tb.inject_db.to_basic_block()._post(pmt.intern("in"), query_pdu)

        # Wait for the output count to go quiet. A generous quiet window
        # (200ms) guards against declaring done while a message is still
        # mid-flight through the chain's 9 message-passing hops - the
        # exact count and length are then checked below, so an early exit
        # here fails loudly instead of silently scoring a partial capture
        # as a complete packet.
        last_len = -1
        stable_checks = 0
        for _ in range(1000):
            if len(captured) == last_len:
                stable_checks += 1
                if stable_checks >= 40:
                    break
            else:
                stable_checks = 0
                last_len = len(captured)
            time.sleep(0.005)

        self.tb.stop()
        self.tb.wait()
        self._restore_port(self.tb.cltu_framer, original_pub)

        # This chain's overhead is fixed and deterministic for this
        # payload/config: +2 (encapsulation_header) +16
        # (sdls_authentication's CMAC tag) +4 (sdls_header's 2-byte SPI +
        # iv_length_bytes=2 counter) +5 (tc_primary_header) +2
        # (crc_append's 16-bit FECF) - sdls_encryption/lfsr_scrambler
        # don't change length. bch_encoder then encodes it into
        # ceil(encoded_length / 7) 8-byte codewords, and cltu_framer wraps
        # all of them into one CLTU (2-byte start + codewords + 8-byte
        # tail, CCSDS 231.0-B-4 Figure 5-1).
        ENCODED_FRAME_LENGTH = len(PAYLOAD_BYTES) + 2 + 16 + 4 + 5 + 2
        EXPECTED_CODEWORDS = -(-ENCODED_FRAME_LENGTH // 7)
        self.assertEqual(len(captured), 1)
        self.assertEqual(len(pmt.u8vector_elements(pmt.cdr(captured[0]))), 2 + 8 * EXPECTED_CODEWORDS + 8)

        self.tb.system_tester.handle_received(captured[0])

        stats = self.tb.system_tester.get_stats()
        self.assertEqual(stats["generated_packets"], 1)
        self.assertEqual(stats["received_packets"], 1)
        self.assertEqual(stats["lost_packets"], 0)

    def _run_real_chain(self):
        """Run one data_creator PDU through the real inject_db/db_client and
        SDLS/TC handlers, and return the frame crc_append hands the scrambler."""
        # data_creator nests every field (telecommand.tc_header /
        # sdls.security_header) and inject_db nests the db_client counters
        # it merges in: the metadata shape the pipeline actually produces.
        creator = data_creator(data=REAL_CHAIN_PAYLOAD, data_length_bytes=len(REAL_CHAIN_PAYLOAD),
                               scid=REAL_CHAIN_SCID, spi=REAL_CHAIN_SPI, vcid=REAL_CHAIN_VCID)
        created = []
        original_creator_pub = self._capture_specific_port(creator, "out", created)
        creator.generate_message(pmt.PMT_NIL)
        self._restore_port(creator, original_creator_pub)
        self.assertEqual(len(created), 1)

        # Distinctive counters, so a field can only come out right if the
        # block read it from where inject_db put it. The layout's
        # tc_primary_header defaults (scid=0, vcid=0) are equally wrong.
        entry = self.tb.db_client._db[str(REAL_CHAIN_SCID)][str(REAL_CHAIN_SPI)]
        entry["sdls_counter"] = REAL_CHAIN_SDLS_COUNTER
        entry["vcid_counter"] = REAL_CHAIN_VCID_COUNTER

        frames = []

        def capture_frame(this, msg):
            """Record the frame instead of scrambling it."""
            frames.append(msg)

        # GNU Radio dispatches a Python handler by its __name__ on the
        # block, so the attribute name must match the function name.
        scrambler = self.tb.lfsr_scrambler
        scrambler.capture_frame = MethodType(capture_frame, scrambler)
        scrambler.set_msg_handler(pmt.intern("in"), scrambler.capture_frame)

        self.tb.start()
        self.tb.inject_db.to_basic_block()._post(pmt.intern("in"), created[0])
        for _ in range(200):
            if frames:
                break
            time.sleep(0.01)
        self.tb.stop()
        self.tb.wait()

        self.assertEqual(len(frames), 1, "the real chain dropped the PDU")
        return bytes(pmt.u8vector_elements(pmt.cdr(frames[0])))

    def test_013_real_chain_reads_nested_metadata(self):
        """Every SDLS/TC field read from inject_db's nested metadata ends up on the wire."""
        frame = self._run_real_chain()

        tc_header = frame[:TC_HEADER_BYTES]
        scid = ((tc_header[0] & 0x03) << 8) | tc_header[1]
        vcid = tc_header[2] >> 2
        frame_sequence_number = tc_header[4]
        # tc_primary_header: nested scid/vcid and the required vcid_counter.
        self.assertEqual(scid, REAL_CHAIN_SCID)
        self.assertEqual(vcid, REAL_CHAIN_VCID)
        self.assertEqual(frame_sequence_number, REAL_CHAIN_VCID_COUNTER)

        sdls_start = TC_HEADER_BYTES
        spi = int.from_bytes(frame[sdls_start:sdls_start + 2], "big")
        sdls_counter = int.from_bytes(frame[sdls_start + 2:sdls_start + 4], "big")
        # sdls_header: nested spi and sdls_counter.
        self.assertEqual(spi, REAL_CHAIN_SPI)
        self.assertEqual(sdls_counter, REAL_CHAIN_SDLS_COUNTER)

        protected = frame[sdls_start + 4:-CRC_APPEND_NUM_BITS // 8]
        ciphertext, mac = protected[:-MAC_BYTES], protected[-MAC_BYTES:]
        counter_block = DEFAULT_NONCE + REAL_CHAIN_SDLS_COUNTER.to_bytes(2, "big")

        # sdls_authentication: tag computed with the nested sdls_counter.
        cmac = CMAC.new(bytes.fromhex(TEST_AUTH_KEY), ciphermod=AES)
        cmac.update(counter_block + ciphertext)
        cmac.verify(mac)

        # sdls_encryption: encrypted with the nested sdls_counter.
        cipher = AES.new(bytes.fromhex(TEST_CRYPT_KEY), AES.MODE_CTR,
                         nonce=DEFAULT_NONCE, initial_value=REAL_CHAIN_SDLS_COUNTER)
        expected_packet = encapsulation_packet.header_for_payload(len(REAL_CHAIN_PAYLOAD)) + REAL_CHAIN_PAYLOAD
        self.assertEqual(cipher.decrypt(ciphertext), expected_packet)

    def test_014_frame_length_matches_real_crc_append_output(self):
        """tc_primary_header's frame_length counts the FECF the real crc_append appends."""
        frame = self._run_real_chain()

        # CCSDS 232.0-B-4: frame_length is the total frame length in
        # octets minus one, FECF included.
        frame_length = ((frame[2] & 0x03) << 8) | frame[3]
        self.assertEqual(frame_length, len(frame) - 1)

        # The 2 bytes frame_length counts past the data are crc_append's
        # FECF: CRC-16/CCITT (poly 0x1021, init 0xFFFF) over the rest.
        fecf_bytes = CRC_APPEND_NUM_BITS // 8
        self.assertEqual(frame[-fecf_bytes:], _crc16_ccitt(frame[:-fecf_bytes]).to_bytes(fecf_bytes, "big"))


if __name__ == '__main__':
    gr_unittest.run(qa_tx_chain)
