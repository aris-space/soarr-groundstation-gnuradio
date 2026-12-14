#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""SDLS (CCSDS 355.0-B-2) field widths and the AES counter block, shared by
every block that builds, reads, or uses the per-message SDLS counter.

The counter is transmitted as the Security Header's IV field. The AES-CTR
counter block of sdls_encryption/sdls_decryption is

    nonce (8 bytes, fixed) || SDLS counter (4) || block counter (4)

with the block counter starting at 0 in every message and counting its
16-byte blocks. Without a block counter of its own, block 2 of one message
would use the keystream of block 1 of the next. The MAC covers the same
block, block counter 0.
"""

SDLS_COUNTER_BYTES = 4
SDLS_COUNTER_MIN = 0
SDLS_COUNTER_MAX = (1 << (8 * SDLS_COUNTER_BYTES)) - 1

AES_BLOCK_BYTES = 16
BLOCK_COUNTER_BYTES = 4
NONCE_LEN = AES_BLOCK_BYTES - SDLS_COUNTER_BYTES - BLOCK_COUNTER_BYTES

SPI_BYTES = 2


def message_prefix(nonce: bytes, counter: int) -> bytes:
    """
    Args:
        nonce (bytes): the fixed NONCE_LEN-byte nonce.
        counter (int): the message's SDLS counter.

    Returns:
        bytes: nonce || counter, the part of the AES counter block that is
            the same for the whole message; the block counter follows it.

    Raises:
        ValueError: nonce has the wrong length, or counter is outside
            SDLS_COUNTER_MIN-SDLS_COUNTER_MAX.
    """
    if len(nonce) != NONCE_LEN:
        raise ValueError(f"nonce must be exactly {NONCE_LEN} bytes")
    if not SDLS_COUNTER_MIN <= counter <= SDLS_COUNTER_MAX:
        raise ValueError(f"sdls_counter must be in range {SDLS_COUNTER_MIN}..{SDLS_COUNTER_MAX}")
    return nonce + counter.to_bytes(SDLS_COUNTER_BYTES, "big")


def initial_counter_block(nonce: bytes, counter: int) -> bytes:
    """
    Args:
        nonce (bytes): the fixed NONCE_LEN-byte nonce.
        counter (int): the message's SDLS counter.

    Returns:
        bytes: the 16-byte AES counter block of the message's first block
            (block counter 0).

    Raises:
        ValueError: see message_prefix.
    """
    return message_prefix(nonce, counter) + bytes(BLOCK_COUNTER_BYTES)
