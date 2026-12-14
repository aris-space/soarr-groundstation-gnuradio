#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import gr

from . import sdls_frame
from .sdls_authentication import sdls_authentication
from .sdls_constants import NONCE_LEN
from .sdls_encryption import sdls_encryption
from .sdls_header import sdls_header

class sdls_apply(gr.hier_block2):
    """
    SDLS ApplySecurity (CCSDS 355.0-B-2), the sending end, on a whole
    transfer frame without FECF: encrypt the data field, insert the security
    header, append the MAC, as one block.

    Flow (message ports): in -> sdls_encryption -> sdls_header ->
    sdls_authentication -> out. What each step does follows the frame's
    service, which the Key Database puts into the metadata with the keys;
    each step removes its own key.
    """

    def __init__(self, nonce: bytes = b"\x00" * NONCE_LEN, frame_type: str = sdls_frame.TC):
        """
        Args:
            nonce (bytes): the fixed 8-byte nonce of the encryption; RX
                must be configured with the same value.
            frame_type (str): "tc" or "tm".

        Raises:
            ValueError: nonce is not 8 bytes, or frame_type is neither
                "tc" nor "tm".
            TypeError: nonce is not bytes-like.
        """
        gr.hier_block2.__init__(self, "SDLS Apply", gr.io_signature(0, 0, 0), gr.io_signature(0, 0, 0))

        self.message_port_register_hier_in("in")
        self.message_port_register_hier_out("out")

        self.encryption = sdls_encryption(nonce, frame_type)
        self.header = sdls_header(frame_type)
        self.authentication = sdls_authentication(frame_type)

        self.msg_connect((self, "in"), (self.encryption, "in"))
        self.msg_connect((self.encryption, "out"), (self.header, "in"))
        self.msg_connect((self.header, "out"), (self.authentication, "in"))
        self.msg_connect((self.authentication, "out"), (self, "out"))
