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


class sdls_decryption(gr.basic_block):
    """
    Decrypt a transfer frame's data field with AES-256-CTR and remove the
    security header, the last step of SDLS ProcessSecurity (CCSDS
    355.0-B-2). What comes out is the frame as it was before security, its
    headers as received.

    Reads the key (`crypt_key`) and the SDLS counter (`sdls_counter`, put
    there by sdls_header_parser) from the metadata.
    """

    def __init__(self, decryption_state: bool = True, nonce: bytes = b"\x00" * NONCE_LEN,
                 frame_type: str = sdls_frame.TC):
        """
        Args:
            decryption_state (bool): False leaves the data field as it is;
                the security header and `crypt_key` are removed all the
                same.
            nonce (bytes): the fixed 8-byte start of the AES counter block,
                the same as sdls_encryption's.
            frame_type (str): "tc" or "tm".

        Raises:
            TypeError: nonce is not bytes-like.
            ValueError: nonce is not 8 bytes, or frame_type is neither.
        """
        gr.basic_block.__init__(self, name="SDLS Decryption", in_sig=None, out_sig=None)

        self.decryption_state = bool(decryption_state)
        self.nonce = check_nonce(nonce)
        self.frame_type = sdls_frame.check_frame_type(frame_type)

        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(pmt.intern("out"))
        self.set_msg_handler(pmt.intern("in"), self.decrypt_message)

    def decrypt_message(self, msg):
        """
        Args:
            msg (pmt_pair): PDU with a transfer frame without MAC and FECF,
                security header included, and, if decryption_state is True,
                `crypt_key` and `sdls_counter` in the metadata.

        Publishes:
            "out" (pmt_pair): the frame without its security header, the
                data field decrypted, and the metadata without `crypt_key`.

        Drops when:
            - msg is not a PDU with a dict and a u8vector (error - the frame was checked and parsed before, not raw RF noise)
            - the frame is shorter than its headers and the security header (error - same)
            - crypt_key or sdls_counter is absent or invalid (error - same)
            - decrypting or publishing fails (error - same)
        """
        try:
            meta, frame = sdls_frame.unpack(msg)
            start = sdls_frame.header_bytes(frame, self.frame_type)
            if len(frame) < start + sdls_frame.SECURITY_HEADER_BYTES:
                raise ValueError("the frame has no security header")
            data = frame[start + sdls_frame.SECURITY_HEADER_BYTES:]
            if self.decryption_state:
                key = sdls_frame.read_key(meta, "crypt_key")
                prefix = message_prefix(self.nonce, sdls_frame.read_counter(meta))
                data = AES.new(key, AES.MODE_CTR, nonce=prefix, initial_value=0).decrypt(data)
            meta = pmt.dict_delete(meta, pmt.intern("crypt_key"))
            self.message_port_pub(pmt.intern("out"), sdls_frame.pack(meta, frame[:start] + data))
        except Exception as exc:
            self.logger.error(f"Frame not decrypted, dropped: {exc}.")
