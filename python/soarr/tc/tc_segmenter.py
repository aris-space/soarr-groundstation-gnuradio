#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import gr
import pmt

from ..common.fecf import FECF_BYTES
from ..common.sdls_constants import SERVICE_AUTHENTICATED_ENCRYPTION
from ..common.sdls_frame import TC_FRAME_LENGTH_MAX, TC_HEADER_BYTES, added_bytes, check_service

# Segment Header (CCSDS 232.0-B-4, 4.1.3.2.2): sequence flags (2 bits) and
# MAP ID (6 bits).
FLAG_CONTINUING = 0b00
FLAG_FIRST = 0b01
FLAG_LAST = 0b10
FLAG_UNSEGMENTED = 0b11
MAP_ID_MAX = 0x3F

OUT = pmt.intern("out")


def check_map_id(map_id: int) -> int:
    """
    Args:
        map_id (int): a Multiplexer Access Point Identifier.

    Returns:
        int: map_id.

    Raises:
        ValueError: map_id doesn't fit its 6 bits.
    """
    if not 0 <= map_id <= MAP_ID_MAX:
        raise ValueError(f"map_id must be 0-{MAP_ID_MAX} (6 bits), got {map_id}.")
    return int(map_id)


class tc_segmenter(gr.basic_block):
    """
    Split a packet into the data fields of TC Transfer Frames, each starting
    with a Segment Header (CCSDS 232.0-B-4, 4.1.3.2.2 and 4.3.1), so that no
    frame gets longer than the link allows. A packet that fits into one
    frame gets a Segment Header too.

    Comes before the Key Database, so that every frame gets an SDLS counter
    of its own.
    """

    def __init__(self, map_id: int = 0, max_frame_length: int = 256,
                 sdls_service: str = SERVICE_AUTHENTICATED_ENCRYPTION):
        """
        Args:
            map_id (int): Multiplexer Access Point Identifier (6 bits), the
                same in every frame of the virtual channel.
            max_frame_length (int): the longest complete TC frame in bytes,
                headers, SDLS fields and FECF included; at most 1024.
            sdls_service (str): "authenticated_encryption",
                "authentication", "none" (SPI only) or "" (no SDLS): how
                much room to leave for SDLS. Must be the service of the SPI
                the frames are sent with, see the Key Database.

        Raises:
            ValueError: map_id doesn't fit 6 bits, sdls_service is another
                value, or max_frame_length is above 1024 or leaves no room
                for data.
        """
        gr.basic_block.__init__(self, name="TC Segmenter", in_sig=None, out_sig=None)

        self.map_id = check_map_id(map_id)
        overhead = TC_HEADER_BYTES + FECF_BYTES + (added_bytes(check_service(sdls_service)) if sdls_service else 0)
        if not overhead < max_frame_length <= TC_FRAME_LENGTH_MAX + 1:
            raise ValueError(f"max_frame_length must be {overhead + 1}-{TC_FRAME_LENGTH_MAX + 1} bytes, got {max_frame_length}.")
        self.portion_length = int(max_frame_length) - overhead

        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(OUT)
        self.set_msg_handler(pmt.intern("in"), self.segment_packet)

    def segment_packet(self, msg):
        """
        Args:
            msg (pmt_pair): PDU with metadata dict and u8vector payload, one
                packet (e.g. from encapsulation_header).

        Publishes:
            "out" (pmt_pair): one PDU per frame, in order: the Segment
                Header (1 byte) and the next portion of the packet, with
                the input metadata.

        Drops when:
            - msg is not a pair, its metadata not a dict, or its payload not a u8vector (error - malformed input, not raw RF noise)
            - the payload is empty (error - same)
            - building or publishing fails (error - same); the segments already published stay sent
        """
        try:
            if not pmt.is_pair(msg) or not pmt.is_dict(pmt.car(msg)) or not pmt.is_u8vector(pmt.cdr(msg)):
                self.logger.error("Input is not a PDU with a dict and a u8vector payload; dropped.")
                return
            packet = bytes(pmt.u8vector_elements(pmt.cdr(msg)))
            if not packet:
                self.logger.error("Input PDU is empty; dropped.")
                return

            for start in range(0, len(packet), self.portion_length):
                end = start + self.portion_length
                if len(packet) <= self.portion_length:
                    flags = FLAG_UNSEGMENTED
                elif start == 0:
                    flags = FLAG_FIRST
                else:
                    flags = FLAG_CONTINUING if end < len(packet) else FLAG_LAST
                segment = bytes([(flags << 6) | self.map_id]) + packet[start:end]
                self.message_port_pub(OUT, pmt.cons(pmt.car(msg), pmt.init_u8vector(len(segment), list(segment))))
        except Exception as exc:
            self.logger.error(f"Failed to segment a packet or publish its segments: {exc}")
