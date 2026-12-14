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


class sdls_authentication(gr.basic_block):
    """
    Append an AES-256-CMAC (16 bytes) to a transfer frame, the last step of
    SDLS ApplySecurity (CCSDS 355.0-B-2). The MAC covers the frame's
    headers, the security header and the (encrypted) data field, so none of
    them can be changed (see sdls_frame.authentication_payload). Raises a
    TC frame's length field before computing it.
    """

    def __init__(self, authentication_state: bool = True, frame_type: str = sdls_frame.TC):
        """
        Args:
            authentication_state (bool): False passes frames through
                unchanged; only `auth_key` is removed from the metadata.
            frame_type (str): "tc" or "tm".

        Raises:
            ValueError: frame_type is neither.
        """
        gr.basic_block.__init__(self, name="SDLS Authentication", in_sig=None, out_sig=None)

        self.authentication_state = bool(authentication_state)
        self.frame_type = sdls_frame.check_frame_type(frame_type)

        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(pmt.intern("out"))
        self.set_msg_handler(pmt.intern("in"), self.add_authentication)

    def add_authentication(self, msg):
        """
        Args:
            msg (pmt_pair): PDU with a transfer frame without FECF, security
                header included, and, if authentication_state is True,
                `auth_key` in the metadata.

        Publishes:
            "out" (pmt_pair): the frame with the MAC appended, and the
                metadata without `auth_key`.

        Drops when:
            - msg is not a PDU with a dict and a u8vector (error - malformed input at the TX boundary, not raw RF noise)
            - the frame is shorter than its headers and the security header, or a TC frame gets too long (error - same)
            - auth_key is absent or invalid (error - same)
            - computing the MAC or publishing fails (error - same)
        """
        try:
            meta, frame = sdls_frame.unpack(msg)
            if self.authentication_state:
                if len(frame) < sdls_frame.header_bytes(frame, self.frame_type) + sdls_frame.SECURITY_HEADER_BYTES:
                    raise ValueError("the frame has no security header")
                mac = CMAC.new(sdls_frame.read_key(meta, "auth_key"), ciphermod=AES)
                frame = sdls_frame.add_to_frame_length(frame, self.frame_type, sdls_frame.MAC_BYTES)
                mac.update(sdls_frame.authentication_payload(frame, self.frame_type))
                frame += mac.digest()
            meta = pmt.dict_delete(meta, pmt.intern("auth_key"))
            self.message_port_pub(pmt.intern("out"), sdls_frame.pack(meta, frame))
        except Exception as exc:
            self.logger.error(f"MAC not added, frame dropped: {exc}.")
