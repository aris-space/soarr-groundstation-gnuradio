#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import gr

from . import sdls_frame
from .sdls_apply import MODE_AUTHENTICATION, MODE_BOTH, MODE_ENCRYPTION, check_mode
from .sdls_authentication_verify import sdls_authentication_verify
from .sdls_constants import NONCE_LEN
from .sdls_decryption import sdls_decryption


class sdls_process(gr.hier_block2):
    """
    SDLS ProcessSecurity (CCSDS 355.0-B-2), the receiving end, on a whole
    transfer frame without FECF: verify and remove the MAC, decrypt the data
    field, remove the security header, as one block. Out comes the frame as
    it was before SDLS Apply.

    Flow (message ports): in -> sdls_authentication_verify ->
    sdls_decryption -> out. A frame whose MAC fails is dropped there. Each
    step removes its own key from the metadata.
    """

    def __init__(self, mode: int = MODE_BOTH, nonce: bytes = b"\x00" * NONCE_LEN, frame_type: str = sdls_frame.TC):
        """
        Args:
            mode (int): 1 = encryption only, 2 = authentication only,
                3 = both - the same as sdls_apply on TX.
            nonce (bytes): the fixed 8-byte nonce TX encrypted with.
            frame_type (str): "tc" or "tm".

        Raises:
            ValueError: mode is not 1, 2 or 3, nonce is not 8 bytes, or
                frame_type is neither "tc" nor "tm".
            TypeError: nonce is not bytes-like.
        """
        gr.hier_block2.__init__(self, "SDLS Process", gr.io_signature(0, 0, 0), gr.io_signature(0, 0, 0))

        self.mode = check_mode(mode)

        self.message_port_register_hier_in("in")
        self.message_port_register_hier_out("out")

        self.verification = sdls_authentication_verify(mode != MODE_ENCRYPTION, frame_type)
        self.decryption = sdls_decryption(mode != MODE_AUTHENTICATION, nonce, frame_type)

        self.msg_connect((self, "in"), (self.verification, "in"))
        self.msg_connect((self.verification, "out"), (self.decryption, "in"))
        self.msg_connect((self.decryption, "out"), (self, "out"))
