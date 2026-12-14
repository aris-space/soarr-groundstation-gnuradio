#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from Crypto.Cipher import AES
from Crypto.Hash import CMAC
from gnuradio import gr
import pmt

from . import sdls_frame


class sdls_authentication_verify(gr.basic_block):
    """
    Verify and remove the MAC sdls_authentication appended, the first step
    of SDLS ProcessSecurity (CCSDS 355.0-B-2). A frame whose MAC is wrong is
    dropped: its data, headers, SPI or counter were changed, or the key is
    another one.
    """

    def __init__(self, authentication_state: bool = True, frame_type: str = sdls_frame.TC):
        """
        Args:
            authentication_state (bool): False passes frames through
                unchanged and unverified; only `auth_key` is removed from
                the metadata.
            frame_type (str): "tc" or "tm".

        Raises:
            ValueError: frame_type is neither.
        """
        gr.basic_block.__init__(self, name="SDLS MAC Verifier", in_sig=None, out_sig=None)

        self.authentication_state = bool(authentication_state)
        self.frame_type = sdls_frame.check_frame_type(frame_type)

        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(pmt.intern("out"))
        self.set_msg_handler(pmt.intern("in"), self.verify_message)

    def verify_message(self, msg):
        """
        Args:
            msg (pmt_pair): PDU with a received transfer frame, FECF
                removed, and, if authentication_state is True, `auth_key`
                in the metadata.

        Publishes:
            "out" (pmt_pair): the frame without its MAC, and the metadata
                without `auth_key`.

        Drops when:
            - msg is not a PDU with a dict and a u8vector (error - the frame was checked and parsed before, not raw RF noise)
            - the frame is too short for its headers, the security header and a MAC (error - same)
            - auth_key is absent or invalid (error - same)
            - the MAC doesn't match (error - same; the frame passed its FECF, so this is a wrong key or a forged frame)
            - verifying or publishing fails (error - same)
        """
        try:
            meta, frame = sdls_frame.unpack(msg)
            if self.authentication_state:
                shortest = (sdls_frame.header_bytes(frame, self.frame_type) + sdls_frame.SECURITY_HEADER_BYTES
                            + sdls_frame.MAC_BYTES)
                if len(frame) < shortest:
                    raise ValueError(f"{len(frame)} bytes are too short for a security header and a MAC")
                frame, tag = frame[:-sdls_frame.MAC_BYTES], frame[-sdls_frame.MAC_BYTES:]
                mac = CMAC.new(sdls_frame.read_key(meta, "auth_key"), ciphermod=AES)
                mac.update(sdls_frame.authentication_payload(frame, self.frame_type))
                try:
                    mac.verify(tag)
                except ValueError:
                    raise ValueError("the MAC doesn't match") from None
            meta = pmt.dict_delete(meta, pmt.intern("auth_key"))
            self.message_port_pub(pmt.intern("out"), sdls_frame.pack(meta, frame))
        except Exception as exc:
            self.logger.error(f"Frame not authenticated, dropped: {exc}.")
