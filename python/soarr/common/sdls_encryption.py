#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from Crypto.Cipher import AES
from gnuradio import gr
import pmt

from . import sdls_frame
from .sdls_constants import NONCE_LEN, check_nonce, message_prefix


class sdls_encryption(gr.basic_block):
    """
    Encrypt a transfer frame's data field with AES-256-CTR (CCSDS
    355.0-B-2), the first step of SDLS ApplySecurity. The frame's headers
    stay readable.

    Reads the key (`crypt_key`) and the SDLS counter (`sdls_counter`) from
    the metadata; the counter block is described in sdls_constants.
    """

    def __init__(self, encryption_state: bool = True, nonce: bytes = b"\x00" * NONCE_LEN,
                 frame_type: str = sdls_frame.TC):
        """
        Args:
            encryption_state (bool): False passes frames through unchanged;
                only `crypt_key` is removed from the metadata.
            nonce (bytes): the fixed 8-byte start of the AES counter block.
                Never transmitted: sdls_decryption needs the same value.
            frame_type (str): "tc" or "tm".

        Raises:
            TypeError: nonce is not bytes-like.
            ValueError: nonce is not 8 bytes, or frame_type is neither.
        """
        gr.basic_block.__init__(self, name="SDLS Encryption", in_sig=None, out_sig=None)

        self.encryption_state = bool(encryption_state)
        self.nonce = check_nonce(nonce)
        self.frame_type = sdls_frame.check_frame_type(frame_type)

        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(pmt.intern("out"))
        self.set_msg_handler(pmt.intern("in"), self.add_encryption)

    def add_encryption(self, msg):
        """
        Args:
            msg (pmt_pair): PDU with a transfer frame without FECF and, if
                encryption_state is True, `crypt_key` and `sdls_counter` in
                the metadata.

        Publishes:
            "out" (pmt_pair): the frame with its data field encrypted, and
                the metadata without `crypt_key`.

        Drops when:
            - msg is not a PDU with a dict and a u8vector (error - malformed input at the TX boundary, not raw RF noise)
            - the frame is shorter than its headers (error - same)
            - crypt_key or sdls_counter is absent or invalid (error - same)
            - encrypting or publishing fails (error - same)
        """
        try:
            meta, frame = sdls_frame.unpack(msg)
            if self.encryption_state:
                start = sdls_frame.header_bytes(frame, self.frame_type)
                key = sdls_frame.read_key(meta, "crypt_key")
                prefix = message_prefix(self.nonce, sdls_frame.read_counter(meta))
                cipher = AES.new(key, AES.MODE_CTR, nonce=prefix, initial_value=0)
                frame = frame[:start] + cipher.encrypt(frame[start:])
            meta = pmt.dict_delete(meta, pmt.intern("crypt_key"))
            self.message_port_pub(pmt.intern("out"), sdls_frame.pack(meta, frame))
        except Exception as exc:
            self.logger.error(f"Frame not encrypted, dropped: {exc}.")
