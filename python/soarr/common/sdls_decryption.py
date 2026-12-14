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
from .sdls_constants import NONCE_LEN, SERVICE_AUTHENTICATED_ENCRYPTION, SPI_BYTES, check_nonce, message_prefix


class sdls_decryption(gr.basic_block):
    """
    Decrypt a transfer frame's data field with AES-256-CTR and remove the
    security header, the last step of SDLS ProcessSecurity (CCSDS
    355.0-B-2). What comes out is the frame as it was before security, its
    headers as received.

    The frame's service (`sdls_service`, from the Key Database) decides: only
    "authenticated_encryption" decrypts, with `crypt_key` from the metadata
    and the counter from the frame itself. The security header of every
    frame is removed.
    """

    def __init__(self, nonce: bytes = b"\x00" * NONCE_LEN, frame_type: str = sdls_frame.TC):
        """
        Args:
            nonce (bytes): the fixed 8-byte start of the AES counter block,
                the same as sdls_encryption's.
            frame_type (str): "tc" or "tm".

        Raises:
            TypeError: nonce is not bytes-like.
            ValueError: nonce is not 8 bytes, or frame_type is neither.
        """
        gr.basic_block.__init__(self, name="SDLS Decryption", in_sig=None, out_sig=None)

        self.nonce = check_nonce(nonce)
        self.frame_type = sdls_frame.check_frame_type(frame_type)

        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(pmt.intern("out"))
        self.set_msg_handler(pmt.intern("in"), self.decrypt_message)

    def decrypt_message(self, msg):
        """
        Args:
            msg (pmt_pair): PDU with a transfer frame without MAC and FECF,
                security header included, and `sdls_service` and, to
                decrypt, `crypt_key` in the metadata.

        Publishes:
            "out" (pmt_pair): the frame without its security header, the
                data field decrypted, and the metadata without `crypt_key`.

        Drops when:
            - msg is not a PDU with a dict and a u8vector (error - the frame was checked and parsed before, not raw RF noise)
            - the frame is shorter than its headers and the security header (error - same)
            - sdls_service or a needed crypt_key is absent or invalid (error - same)
            - decrypting or publishing fails (error - same)
        """
        try:
            meta, frame = sdls_frame.unpack(msg)
            service = sdls_frame.read_service(meta)
            start = sdls_frame.header_bytes(frame, self.frame_type)
            end = start + sdls_frame.security_header_bytes(service)
            if len(frame) < end:
                raise ValueError("the frame has no security header")
            data = frame[end:]
            if service == SERVICE_AUTHENTICATED_ENCRYPTION:
                key = sdls_frame.read_key(meta, "crypt_key")
                prefix = message_prefix(self.nonce, int.from_bytes(frame[start + SPI_BYTES:end], "big"))
                data = AES.new(key, AES.MODE_CTR, nonce=prefix, initial_value=0).decrypt(data)
            meta = pmt.dict_delete(meta, pmt.intern("crypt_key"))
            self.message_port_pub(pmt.intern("out"), sdls_frame.pack(meta, frame[:start] + data))
        except Exception as exc:
            self.logger.error(f"Frame not decrypted, dropped: {exc}.")
