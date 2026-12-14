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
would use the keystream of block 1 of the next.
"""

SDLS_COUNTER_BYTES = 4
SDLS_COUNTER_MIN = 0
SDLS_COUNTER_MAX = (1 << (8 * SDLS_COUNTER_BYTES)) - 1

AES_BLOCK_BYTES = 16
BLOCK_COUNTER_BYTES = 4
NONCE_LEN = AES_BLOCK_BYTES - SDLS_COUNTER_BYTES - BLOCK_COUNTER_BYTES

SPI_BYTES = 2
SPI_MAX = (1 << (8 * SPI_BYTES)) - 1

# What a security association does to its frames (355.0-B-2 3.4.2.2.2; "none"
# is the public beacon, which carries only the SPI). The key database entry
# of the SPI defines it.
SERVICE_NONE = "none"
SERVICE_AUTHENTICATION = "authentication"
SERVICE_AUTHENTICATED_ENCRYPTION = "authenticated_encryption"
SERVICES = (SERVICE_NONE, SERVICE_AUTHENTICATION, SERVICE_AUTHENTICATED_ENCRYPTION)


def check_nonce(nonce: bytes) -> bytes:
    """
    Args:
        nonce (bytes): the fixed nonce a block is configured with.

    Returns:
        bytes: nonce.

    Raises:
        TypeError: nonce is not bytes-like.
        ValueError: nonce is not NONCE_LEN bytes.
    """
    if not isinstance(nonce, (bytes, bytearray)):
        raise TypeError("nonce must be bytes-like")
    if len(nonce) != NONCE_LEN:
        raise ValueError(f"nonce must be exactly {NONCE_LEN} bytes")
    return bytes(nonce)


def message_prefix(nonce: bytes, counter: int) -> bytes:
    """
    Args:
        nonce (bytes): the fixed NONCE_LEN-byte nonce.
        counter (int): the message's SDLS counter.

    Returns:
        bytes: nonce || counter, the part of the AES counter block that is
            the same for the whole message; the block counter follows it.

    Raises:
        TypeError, ValueError: see check_nonce.
        ValueError: counter is outside SDLS_COUNTER_MIN-SDLS_COUNTER_MAX.
    """
    if not SDLS_COUNTER_MIN <= counter <= SDLS_COUNTER_MAX:
        raise ValueError(f"sdls_counter must be in range {SDLS_COUNTER_MIN}..{SDLS_COUNTER_MAX}")
    return check_nonce(nonce) + counter.to_bytes(SDLS_COUNTER_BYTES, "big")
