#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""The SDLS blocks one by one, against frames built here by hand from the
link's definition (CCSDS 355.0-B-2, figures 5-1 and 5-2):

    headers | SPI (2) | counter (4) | AES-256-CTR(data) | CMAC (16)

with the service "authentication" the same with plain data, and with "none"
headers | SPI | data.
"""

from Crypto.Cipher import AES
from Crypto.Hash import CMAC
from gnuradio import gr_unittest
import pmt

from gnuradio.soarr import (sdls_authentication, sdls_authentication_verify, sdls_decryption, sdls_encryption,
                            sdls_header, sdls_header_parser)

CRYPT_KEY, AUTH_KEY = bytes(range(32)), bytes(range(32, 64))
NONCE = bytes(range(1, 9))
SPI = 0x0104
COUNTER = 2**31 + 5  # more than a PMT long holds on Windows
DATA = bytes(range(100, 150))  # four AES blocks
NONE, AUTHENTICATION, BOTH = SERVICES = ("none", "authentication", "authenticated_encryption")

# Headers as they leave the frame encoders, and as they go out with SDLS.
TC_HEADER = bytes.fromhex("2155083900C0")  # SCID 0x155, VCID 2, length field 6 + 50 + 2 - 1 = 0x39, segment header C0
TC_SECURED = bytes.fromhex("2155084F00C0")  # + 22 = 0x4F
TC_WITHOUT_MAC = bytes.fromhex("2155083F00C0")  # between sdls_header and sdls_authentication: + 6
TC_SPI_ONLY = bytes.fromhex("2155083B00C0")  # + 2
TM_HEADER = bytes.fromhex("155407089800") + bytes([6]) + b"HB9XYZ"  # SCID 0x155, VCID 2, counts 7 and 8, secondary header
HEADERS = {"tc": (TC_HEADER, TC_SECURED), "tm": (TM_HEADER, TM_HEADER)}


def secured(frame_type, service=BOTH, counter=COUNTER, spi=SPI):
    """The secured frame, without FECF."""
    header = HEADERS[frame_type][1]
    if service == NONE:
        return (TC_SPI_ONLY if frame_type == "tc" else header) + spi.to_bytes(2, "big") + DATA
    data = DATA
    if service == BOTH:
        data = AES.new(CRYPT_KEY, AES.MODE_CTR, nonce=NONCE + counter.to_bytes(4, "big"), initial_value=0).encrypt(DATA)
    frame = header + spi.to_bytes(2, "big") + counter.to_bytes(4, "big") + data
    mac = CMAC.new(AUTH_KEY, ciphermod=AES)
    mac.update(frame if frame_type == "tc" else frame[:2] + b"\x00" + frame[3:])
    return frame + mac.digest()


def without_mac(frame_type, service=BOTH):
    """The frame as it leaves sdls_header."""
    frame = secured(frame_type, service)[:-16]
    return TC_WITHOUT_MAC + frame[6:] if frame_type == "tc" else frame


def metadata(**replace):
    values = dict(sdls_service=pmt.intern(BOTH), sa_vcid=pmt.from_long(2), crypt_key=pmt.intern(CRYPT_KEY.hex()), auth_key=pmt.intern(AUTH_KEY.hex()),
                  spi=pmt.from_long(SPI), sdls_counter=pmt.from_uint64(COUNTER), frame_id=pmt.from_long(7))
    values.update(replace)
    meta = pmt.make_dict()
    for key, value in values.items():
        if value is not None:
            meta = pmt.dict_add(meta, pmt.intern(key), value)
    return meta


def pdu(frame, meta=None):
    return pmt.cons(metadata() if meta is None else meta, pmt.init_u8vector(len(frame), list(frame)))


def call(block, msg):
    """Run the block's handler; what it published, as (metadata, bytes)."""
    handler = {sdls_encryption: "add_encryption", sdls_header: "add_header", sdls_authentication: "add_authentication",
               sdls_header_parser: "parse_header", sdls_authentication_verify: "verify_message",
               sdls_decryption: "decrypt_message"}[type(block)]
    out = []
    block.message_port_pub = lambda port, m: out.append((pmt.car(m), bytes(pmt.u8vector_elements(pmt.cdr(m)))))
    getattr(block, handler)(msg)
    return out


class qa_sdls_blocks(gr_unittest.TestCase):

    def _one(self, block, msg):
        (result,) = call(block, msg)
        self.assertTrue(pmt.dict_has_key(result[0], pmt.intern("frame_id")))  # other metadata is kept
        return result

    def _keys(self, meta):
        return {key for key in ("crypt_key", "auth_key") if pmt.dict_has_key(meta, pmt.intern(key))}

    def _security_header(self, meta):
        """The keys under sdls.security_header, as {name: integer}."""
        header = pmt.dict_ref(pmt.dict_ref(meta, pmt.intern("sdls"), pmt.PMT_NIL), pmt.intern("security_header"), pmt.PMT_NIL)
        fields, items = {}, pmt.dict_items(header)
        while pmt.is_pair(items):
            key, value = pmt.car(pmt.car(items)), pmt.cdr(pmt.car(items))
            fields[pmt.symbol_to_string(key)] = pmt.to_uint64(value) if pmt.is_uint64(value) else pmt.to_long(value)
            items = pmt.cdr(items)
        return fields

    # --- sending ---------------------------------------------------------

    # Encryption, header, MAC one after another give the secured frame.
    def test_001_apply_step_by_step(self):
        for frame_type, (header, secured_header) in HEADERS.items():
            with self.subTest(frame_type=frame_type):
                reference = secured(frame_type)
                meta, frame = self._one(sdls_encryption(NONCE, frame_type), pdu(header + DATA))
                self.assertEqual(frame, header + reference[len(header) + 6:-16])
                self.assertEqual(self._keys(meta), {"auth_key"})

                meta, frame = self._one(sdls_header(frame_type), pdu(frame, meta))
                self.assertEqual(frame, without_mac(frame_type))

                meta, frame = self._one(sdls_authentication(frame_type), pdu(frame, meta))
                self.assertEqual(frame, reference)
                self.assertEqual(self._keys(meta), set())

    # The steps a service doesn't need pass the frame on, without the key
    # and counter the Key Database then doesn't supply.
    def test_002_skipped_steps_only_remove_their_key(self):
        blocks = {NONE: (sdls_encryption(), sdls_authentication(), sdls_authentication_verify()),
                  AUTHENTICATION: (sdls_encryption(),)}
        for service, steps in blocks.items():
            frame = secured("tc", service)
            for block in steps:
                key = "crypt_key" if isinstance(block, sdls_encryption) else "auth_key"
                meta = metadata(sdls_service=pmt.intern(service), sdls_counter=None, **{key: pmt.PMT_NIL})
                meta, out = self._one(block, pdu(frame, meta))
                self.assertEqual(out, frame)
                self.assertFalse(pmt.dict_has_key(meta, pmt.intern(key)))

    # A message of zeros encrypts to the keystream itself: none of its
    # 16-byte blocks may appear in another message's.
    def test_003_messages_share_no_keystream(self):
        keystream_blocks = []
        for counter in (0, 1, 2, 2**31, 2**32 - 1):
            _, frame = self._one(sdls_encryption(NONCE), pdu(TC_HEADER + bytes(64), metadata(sdls_counter=pmt.from_uint64(counter))))
            keystream_blocks += [frame[i:i + 16] for i in range(6, 70, 16)]
        self.assertEqual(len(set(keystream_blocks)), 20)

    # SPI and counter are also found where inject_db puts them.
    def test_004_header_reads_nested_metadata(self):
        header = pmt.dict_add(pmt.make_dict(), pmt.intern("spi"), pmt.from_long(SPI))
        header = pmt.dict_add(header, pmt.intern("sdls_counter"), pmt.from_uint64(COUNTER))
        sdls = pmt.dict_add(pmt.make_dict(), pmt.intern("security_header"), header)
        _, frame = self._one(sdls_header(), pdu(TC_HEADER + DATA, metadata(spi=None, sdls_counter=None, sdls=sdls)))
        self.assertEqual(frame, without_mac("tc", AUTHENTICATION))

    # A frame that fits without SDLS but not with it: 1002 + 22 + 2 bytes.
    def test_005_tc_frame_too_long_with_sdls_is_dropped(self):
        length = 1002 + 2 - 1
        header = TC_HEADER[:2] + bytes([0x08 | (length >> 8), length & 0xFF, 0, 0xC0])
        (with_header,) = call(sdls_header(), pdu(header + bytes(996)))
        self.assertEqual(call(sdls_authentication(), pdu(with_header[1])), [])

    # --- receiving -------------------------------------------------------

    def test_006_process_step_by_step(self):
        for frame_type, (header, secured_header) in HEADERS.items():
            with self.subTest(frame_type=frame_type):
                reference = secured(frame_type)
                meta, frame = self._one(sdls_header_parser(frame_type), pdu(reference, metadata(spi=None, sdls_counter=None)))
                self.assertEqual(frame, reference)  # only read, the MAC covers it
                fields = self._security_header(meta)
                self.assertEqual(fields, {"spi": SPI, "security_param_index": SPI})
                ids = [pmt.to_long(pmt.dict_ref(meta, pmt.intern(key), pmt.PMT_NIL)) for key in ("scid", "vcid")]
                self.assertEqual(ids, [0x155, 2])

                meta, frame = self._one(sdls_authentication_verify(frame_type), pdu(frame, meta))
                self.assertEqual(frame, reference[:-16])
                self.assertEqual(self._security_header(meta)["sdls_counter"], COUNTER)  # of a verified frame
                meta, frame = self._one(sdls_decryption(NONCE, frame_type), pdu(frame, meta))
                self.assertEqual(frame, secured_header + DATA)
                self.assertEqual(self._keys(meta), set())

    # Without decryption the security header still goes, whatever its length.
    def test_007_decryption_removes_every_security_header(self):
        for service, frame, header in ((AUTHENTICATION, secured("tc", AUTHENTICATION)[:-16], TC_SECURED),
                                       (NONE, secured("tc", NONE), TC_SPI_ONLY)):
            meta = metadata(sdls_service=pmt.intern(service), crypt_key=pmt.PMT_NIL)
            self.assertEqual(self._one(sdls_decryption(), pdu(frame, meta))[1], header + DATA)

    # The MAC covers every byte of a TC frame - primary, segment and security
    # header, data - and of a TM frame all but the master channel count.
    def test_008_any_changed_byte_is_detected(self):
        for frame_type in HEADERS:
            reference = secured(frame_type)
            block = sdls_authentication_verify(frame_type)
            accepted = []
            for index in range(len(reference)):
                changed = bytearray(reference)
                changed[index] ^= 0x10 if frame_type == "tm" and index == 6 else 0x01
                if call(block, pdu(bytes(changed))):
                    accepted.append(index)
            self.assertEqual(accepted, [] if frame_type == "tc" else [2], frame_type)

    def test_009_wrong_key_is_rejected(self):
        meta = metadata(auth_key=pmt.intern(CRYPT_KEY.hex()))
        self.assertEqual(call(sdls_authentication_verify(), pdu(secured("tc"), meta)), [])

    # The frame's own counter decrypts it, not one already in the metadata.
    def test_016_decryption_takes_the_counter_from_the_frame(self):
        meta = metadata(sdls_counter=pmt.from_uint64(COUNTER + 1))
        self.assertEqual(self._one(sdls_decryption(NONCE), pdu(secured("tc")[:-16], meta))[1], TC_SECURED + DATA)

    # A frame is accepted only with a counter higher than the last one of
    # its spacecraft and SPI; a frame whose MAC fails doesn't count.
    def test_017_replayed_frames_are_dropped(self):
        for frame_type in HEADERS:
            block = sdls_authentication_verify(frame_type)

            def accepted(counter, spi=SPI, frame=None):
                return bool(call(block, pdu(frame or secured(frame_type, counter=counter, spi=spi))))

            self.assertEqual([accepted(c) for c in (10, 10, 9, 12, 11, 13)], [True, False, False, True, False, True])
            self.assertTrue(accepted(1, spi=SPI + 1))  # another security association
            forged = bytearray(secured(frame_type, counter=1000))
            forged[-1] ^= 1
            self.assertFalse(accepted(None, frame=bytes(forged)))
            self.assertTrue(accepted(14))  # the forged frame didn't move the last counter
            self.assertTrue(accepted(2**32 - 1))
            self.assertFalse(accepted(2**32 - 1))

    # Without a counter (service "none") frames can't be checked.
    def test_018_frames_without_counter_are_not_checked(self):
        block = sdls_authentication_verify()
        meta = metadata(sdls_service=pmt.intern(NONE), auth_key=pmt.PMT_NIL)
        self.assertEqual(len(call(block, pdu(secured("tc", NONE), meta)) + call(block, pdu(secured("tc", NONE), meta))), 2)

    # A frame whose SPI belongs to another virtual channel is dropped on
    # both sides; on RX also with the service "none", which has no MAC.
    def test_019_spi_of_another_virtual_channel(self):
        for frame_type in HEADERS:
            other = metadata(sa_vcid=pmt.from_long(1))
            self.assertEqual(call(sdls_header(frame_type), pdu(HEADERS[frame_type][0] + DATA, other)), [])
            self.assertEqual(call(sdls_authentication_verify(frame_type), pdu(secured(frame_type), other)), [])
            open_sa = metadata(sa_vcid=pmt.from_long(1), sdls_service=pmt.intern(NONE), auth_key=pmt.PMT_NIL)
            self.assertEqual(call(sdls_authentication_verify(frame_type), pdu(secured(frame_type, NONE), open_sa)), [])

    # Keys already under sdls are kept.
    def test_010_parser_keeps_other_sdls_keys(self):
        sdls = pmt.dict_add(pmt.make_dict(), pmt.intern("note"), pmt.from_long(1))
        meta, _ = self._one(sdls_header_parser(), pdu(secured("tc"), metadata(sdls=sdls)))
        self.assertTrue(pmt.dict_has_key(pmt.dict_ref(meta, pmt.intern("sdls"), pmt.PMT_NIL), pmt.intern("note")))

    # --- dropping --------------------------------------------------------

    def _blocks(self):
        return (sdls_encryption(), sdls_header(), sdls_authentication(), sdls_header_parser(),
                sdls_authentication_verify(), sdls_decryption())

    def test_011_malformed_input_is_dropped(self):
        for block in self._blocks():
            for msg in (pmt.PMT_T, pmt.cons(pmt.intern("no dict"), pmt.init_u8vector(60, [0] * 60)),
                        pmt.cons(metadata(), pmt.intern("no bytes")), pdu(b""), pdu(bytes(4))):
                self.assertEqual(call(block, msg), [], type(block).__name__)

    # Long enough for the frame's own headers, too short for the next field.
    def test_012_truncated_frames_are_dropped(self):
        frame = secured("tc")
        for block, length in ((sdls_authentication(), 11), (sdls_header_parser(), 7),
                              (sdls_authentication_verify(), 27), (sdls_decryption(), 11)):
            self.assertEqual(call(block, pdu(frame[:length])), [], type(block).__name__)

    def test_013_missing_or_invalid_metadata_is_dropped(self):
        frame = secured("tc")
        for block, key in ((sdls_encryption(), "crypt_key"), (sdls_encryption(), "sdls_counter"), (sdls_header(), "spi"),
                           (sdls_header(), "sdls_counter"), (sdls_authentication(), "auth_key"),
                           (sdls_authentication_verify(), "auth_key"), (sdls_decryption(), "crypt_key"),
                           (sdls_encryption(), "sdls_service"), (sdls_header(), "sdls_service"),
                           (sdls_authentication(), "sdls_service"), (sdls_authentication_verify(), "sdls_service"),
                           (sdls_decryption(), "sdls_service"), (sdls_header(), "sa_vcid"),
                           (sdls_authentication_verify(), "sa_vcid")):
            for value in (None, pmt.PMT_NIL, pmt.intern("xy"), pmt.from_uint64(2**32)):
                self.assertEqual(call(block, pdu(frame, metadata(**{key: value}))), [], f"{type(block).__name__} {key}")

    def test_014_publish_failure_is_not_raised(self):
        def fail(port, msg):
            raise RuntimeError("simulated publish failure")

        for block, handler in zip(self._blocks(), ("add_encryption", "add_header", "add_authentication", "parse_header",
                                                   "verify_message", "decrypt_message")):
            block.message_port_pub = fail
            getattr(block, handler)(pdu(secured("tc")))  # must not raise

    def test_015_invalid_settings_raise(self):
        for block in (sdls_encryption, sdls_decryption):
            with self.assertRaises(ValueError):
                block(nonce=bytes(14))
            with self.assertRaises(TypeError):
                block(nonce=0x1234)
        for block in (sdls_encryption, sdls_header, sdls_authentication, sdls_header_parser, sdls_authentication_verify,
                      sdls_decryption):
            with self.assertRaises(ValueError):
                block(frame_type="aos")


if __name__ == '__main__':
    gr_unittest.run(qa_sdls_blocks)
