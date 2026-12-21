#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""What the SDLS blocks share: the layout of a secured transfer frame
(CCSDS 355.0-B-2, figures 5-1 and 5-2) and the PDU fields they read.

    TC  primary header (5) | segment header (1) | security header | data
        | MAC | FECF
    TM  primary header (6) | secondary header (0-64) | security header
        | data | MAC | FECF

The service of the frame's SPI decides what is there: "none" has only the
SPI and no MAC, the others SPI, counter and MAC. The blocks take and return
whole frames without the FECF, which is added after and removed before
them. The MAC covers everything in front of it. Every TC frame has a
segment header (tc_segmenter); it is neither encrypted nor optional here.
"""

import pmt

from .sdls_constants import SDLS_COUNTER_BYTES, SDLS_COUNTER_MAX, SERVICE_NONE, SERVICES, SPI_BYTES

TC = "tc"
TM = "tm"
FRAME_TYPES = (TC, TM)

SERVICE_KEY = "sdls_service"  # metadata key
SA_VCID_KEY = "sa_vcid"  # metadata key: the virtual channel of the frame's security association

MAC_BYTES = 16
KEY_BYTES = 32  # AES-256

TC_PRIMARY_HEADER_BYTES = 5
TC_SEGMENT_HEADER_BYTES = 1
TC_HEADER_BYTES = TC_PRIMARY_HEADER_BYTES + TC_SEGMENT_HEADER_BYTES
TC_FRAME_LENGTH_MAX = 0x3FF  # the 10-bit field: total length - 1
TM_PRIMARY_HEADER_BYTES = 6


def check_frame_type(frame_type: str) -> str:
    """
    Args:
        frame_type (str): "tc" or "tm".

    Returns:
        str: frame_type.

    Raises:
        ValueError: frame_type is neither.
    """
    if frame_type not in FRAME_TYPES:
        raise ValueError(f"frame_type must be 'tc' or 'tm', got {frame_type!r}.")
    return frame_type


def check_service(service: str) -> str:
    """
    Args:
        service (str): an SDLS service.

    Returns:
        str: service.

    Raises:
        ValueError: service is none of sdls_constants.SERVICES.
    """
    if service not in SERVICES:
        raise ValueError(f"the SDLS service must be one of {SERVICES}, got {service!r}")
    return service


def security_header_bytes(service: str) -> int:
    """
    Args:
        service (str): the frame's SDLS service.

    Returns:
        int: the length of its security header.
    """
    return SPI_BYTES + (0 if service == SERVICE_NONE else SDLS_COUNTER_BYTES)


def added_bytes(service: str) -> int:
    """
    Args:
        service (str): the frame's SDLS service.

    Returns:
        int: how many bytes SDLS adds to the frame, security header and MAC.
    """
    return security_header_bytes(service) + (0 if service == SERVICE_NONE else MAC_BYTES)


def header_bytes(frame: bytes, frame_type: str) -> int:
    """
    Args:
        frame (bytes): a transfer frame.
        frame_type (str): "tc" or "tm".

    Returns:
        int: the length of the frame's own headers, a TC frame's segment
            header included - where the security header goes or is.

    Raises:
        ValueError: the frame is shorter than its headers, or a TM frame
            has an Operational Control Field, which the SDLS blocks don't
            support (it would follow the MAC).
    """
    length = TC_HEADER_BYTES if frame_type == TC else TM_PRIMARY_HEADER_BYTES
    if frame_type == TM and len(frame) > length:
        if frame[1] & 1:
            raise ValueError("a TM frame with an Operational Control Field can't be secured")
        if frame[4] >> 7:  # Transfer Frame Secondary Header flag
            length += (frame[length] & 0x3F) + 1
    if len(frame) < length:
        raise ValueError(f"a {frame_type.upper()} frame of {len(frame)} bytes is shorter than its headers")
    return length


def channel_ids(frame: bytes, frame_type: str) -> tuple:
    """
    Args:
        frame (bytes): a transfer frame, at least its primary header.
        frame_type (str): "tc" or "tm".

    Returns:
        tuple[int, int]: the frame's (SCID, VCID), read from its primary
            header (232.0-B-4 4.1.2, 132.0-B-3 4.1.2).
    """
    if frame_type == TC:
        return ((frame[0] & 0x03) << 8) | frame[1], frame[2] >> 2
    return ((frame[0] & 0x3F) << 4) | (frame[1] >> 4), (frame[1] >> 1) & 0b111


def check_channel(meta, frame: bytes, frame_type: str) -> None:
    """
    Check that the frame's security association belongs to its virtual
    channel (355.0-B-2 4.2.4.3; one SA per channel, 5.2 c).

    Args:
        meta (pmt_dict): PDU metadata with `sa_vcid` (int), the VCID of the
            SA, which the Key Database puts there.
        frame (bytes): the transfer frame.
        frame_type (str): "tc" or "tm".

    Raises:
        ValueError: `sa_vcid` is absent or not an integer, or the frame is on
            another virtual channel.
    """
    value = pmt.dict_ref(meta, pmt.intern(SA_VCID_KEY), pmt.PMT_NIL)
    if not pmt.is_integer(value):
        raise ValueError(f"{SA_VCID_KEY} is missing: no Key Database before this block?")
    vcid = channel_ids(frame, frame_type)[1]
    if vcid != pmt.to_long(value):
        raise ValueError(f"the frame is on virtual channel {vcid}, but its SPI belongs to {pmt.to_long(value)}")


def authentication_payload(frame: bytes, frame_type: str) -> bytes:
    """
    Args:
        frame (bytes): the secured frame up to, not including, the MAC.
        frame_type (str): "tc" or "tm".

    Returns:
        bytes: what the MAC is computed over: the whole frame, with the
            Master Channel Frame Count of a TM frame (byte 2) zeroed
            (355.0-B-2 4.2.2.6.2 d).
    """
    return frame if frame_type == TC else frame[:2] + b"\x00" + frame[3:]


def add_to_frame_length(frame: bytes, frame_type: str, added: int) -> bytes:
    """
    Args:
        frame (bytes): a transfer frame.
        frame_type (str): "tc" or "tm".
        added (int): how many bytes an SDLS block adds to the frame.

    Returns:
        bytes: the frame with its length field raised by added. A TM frame
            has no length field (its length is fixed) and is returned as
            it is.

    Raises:
        ValueError: the new length doesn't fit a TC frame.
    """
    if frame_type == TM:
        return frame
    length = (((frame[2] & 0x03) << 8) | frame[3]) + added
    if length > TC_FRAME_LENGTH_MAX:
        raise ValueError(f"the TC frame would be {length + 1} bytes with SDLS, more than {TC_FRAME_LENGTH_MAX + 1}")
    return frame[:2] + bytes([(frame[2] & 0xFC) | (length >> 8), length & 0xFF]) + frame[4:]


def unpack(msg):
    """
    Args:
        msg (pmt_any): expected to be a PDU, (metadata dict . u8vector).

    Returns:
        tuple[pmt_dict, bytes]: the metadata and the payload.

    Raises:
        ValueError: msg is not such a PDU.
    """
    if not pmt.is_pair(msg) or not pmt.is_dict(pmt.car(msg)) or not pmt.is_u8vector(pmt.cdr(msg)):
        raise ValueError("the input is not a PDU with a dict and a u8vector payload")
    return pmt.car(msg), bytes(pmt.u8vector_elements(pmt.cdr(msg)))


def pack(meta, frame: bytes):
    """
    Args:
        meta (pmt_dict): the metadata.
        frame (bytes): the payload.

    Returns:
        pmt_pair: the PDU (meta . u8vector).
    """
    return pmt.cons(meta, pmt.init_u8vector(len(frame), list(frame)))


def read_key(meta, name: str) -> bytes:
    """
    Args:
        meta (pmt_dict): PDU metadata.
        name (str): "crypt_key" or "auth_key".

    Returns:
        bytes: the 32-byte AES-256 key, given as a symbol of hex digits or
            a u8vector.

    Raises:
        ValueError: the key is absent, PMT_NIL (an inactive key), of
            another type or not 32 bytes. The message never holds the key.
    """
    value = pmt.dict_ref(meta, pmt.intern(name), pmt.PMT_NIL)
    if pmt.is_symbol(value):
        try:
            key = bytes.fromhex(pmt.symbol_to_string(value).strip())
        except ValueError:
            raise ValueError(f"{name} is not a hex string") from None
    elif pmt.is_u8vector(value):
        key = bytes(pmt.u8vector_elements(value))
    else:
        raise ValueError(f"{name} is missing, inactive or of an unsupported type")
    if len(key) != KEY_BYTES:
        raise ValueError(f"{name} must be {KEY_BYTES} bytes (AES-256), got {len(key)}")
    return key


def read_field(meta, name: str, maximum: int) -> int:
    """
    Args:
        meta (pmt_dict): PDU metadata.
        name (str): "spi" or "sdls_counter".
        maximum (int): the largest value the field holds.

    Returns:
        int: the integer at meta[name], or at
            meta["sdls"]["security_header"][name] if the top level has no
            such key.

    Raises:
        ValueError: the value is absent, not an integer (long or uint64) or
            outside 0-maximum.
    """
    key = pmt.intern(name)
    if not pmt.dict_has_key(meta, key):
        for level in ("sdls", "security_header"):
            meta = pmt.dict_ref(meta, pmt.intern(level), pmt.PMT_NIL)
            if not pmt.is_dict(meta):
                raise ValueError(f"{name} is missing")
    value = pmt.dict_ref(meta, key, pmt.PMT_NIL)
    if pmt.is_uint64(value):
        number = int(pmt.to_uint64(value))
    elif pmt.is_integer(value):
        number = int(pmt.to_long(value))
    else:
        raise ValueError(f"{name} is missing or not an integer")
    if not 0 <= number <= maximum:
        raise ValueError(f"{name} must be 0-{maximum}, got {number}")
    return number


def read_service(meta) -> str:
    """
    Args:
        meta (pmt_dict): PDU metadata.

    Returns:
        str: the frame's SDLS service, the symbol under "sdls_service" that
            the Key Database put there.

    Raises:
        ValueError: it is absent or none of sdls_constants.SERVICES.
    """
    value = pmt.dict_ref(meta, pmt.intern(SERVICE_KEY), pmt.PMT_NIL)
    if not pmt.is_symbol(value):
        raise ValueError(f"{SERVICE_KEY} is missing: no Key Database before this block?")
    return check_service(pmt.symbol_to_string(value))


def set_counter(meta, counter: int):
    """
    Args:
        meta (pmt_dict): PDU metadata.
        counter (int): a received frame's SDLS counter.

    Returns:
        pmt_dict: meta with the counter (uint64) under
            sdls.security_header.sdls_counter; other keys are kept.
    """
    sdls_key, header_key = pmt.intern("sdls"), pmt.intern("security_header")
    sdls = pmt.dict_ref(meta, sdls_key, pmt.make_dict())
    header = pmt.dict_ref(sdls, header_key, pmt.make_dict())
    header = pmt.dict_add(header, pmt.intern("sdls_counter"), pmt.from_uint64(counter))
    return pmt.dict_add(meta, sdls_key, pmt.dict_add(sdls, header_key, header))


def read_counter(meta) -> int:
    """
    Args:
        meta (pmt_dict): PDU metadata.

    Returns:
        int: the message's SDLS counter (see read_field).

    Raises:
        ValueError: see read_field.
    """
    return read_field(meta, "sdls_counter", SDLS_COUNTER_MAX)
