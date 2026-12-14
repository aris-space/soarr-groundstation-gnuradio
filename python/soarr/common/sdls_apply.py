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

# SDLS modes. Without SDLS this block isn't used, so there is no "none".
MODE_ENCRYPTION = 1
MODE_AUTHENTICATION = 2
MODE_BOTH = 3
MODES = (MODE_ENCRYPTION, MODE_AUTHENTICATION, MODE_BOTH)


def check_mode(mode: int) -> int:
    """
    Args:
        mode (int): an SDLS mode.

    Returns:
        int: mode.

    Raises:
        ValueError: mode is not 1, 2 or 3.
    """
    if mode not in MODES:
        raise ValueError(f"mode must be 1 (encryption), 2 (authentication) or 3 (both), got {mode}.")
    return mode


def added_bytes(mode: int) -> int:
    """
    Args:
        mode (int): an SDLS mode.

    Returns:
        int: how many bytes SDLS adds to a frame in this mode.
    """
    return sdls_frame.SECURITY_HEADER_BYTES + (0 if mode == MODE_ENCRYPTION else sdls_frame.MAC_BYTES)


class sdls_apply(gr.hier_block2):
    """
    SDLS ApplySecurity (CCSDS 355.0-B-2), the sending end, on a whole
    transfer frame without FECF: encrypt the data field, insert the security
    header, append the MAC, as one block.

    Flow (message ports): in -> sdls_encryption -> sdls_header ->
    sdls_authentication -> out. A step the mode leaves out passes the frame
    through; each step still removes its own key from the metadata.
    """

    def __init__(self, mode: int = MODE_BOTH, nonce: bytes = b"\x00" * NONCE_LEN, frame_type: str = sdls_frame.TC):
        """
        Args:
            mode (int): 1 = encryption only, 2 = authentication only,
                3 = both.
            nonce (bytes): the fixed 8-byte nonce of the encryption; RX
                must be configured with the same value.
            frame_type (str): "tc" or "tm".

        Raises:
            ValueError: mode is not 1, 2 or 3, nonce is not 8 bytes, or
                frame_type is neither "tc" nor "tm".
            TypeError: nonce is not bytes-like.
        """
        gr.hier_block2.__init__(self, "SDLS Apply", gr.io_signature(0, 0, 0), gr.io_signature(0, 0, 0))

        self.mode = check_mode(mode)

        self.message_port_register_hier_in("in")
        self.message_port_register_hier_out("out")

        self.encryption = sdls_encryption(mode != MODE_AUTHENTICATION, nonce, frame_type)
        self.header = sdls_header(frame_type)
        self.authentication = sdls_authentication(mode != MODE_ENCRYPTION, frame_type)

        self.msg_connect((self, "in"), (self.encryption, "in"))
        self.msg_connect((self.encryption, "out"), (self.header, "in"))
        self.msg_connect((self.header, "out"), (self.authentication, "in"))
        self.msg_connect((self.authentication, "out"), (self, "out"))
