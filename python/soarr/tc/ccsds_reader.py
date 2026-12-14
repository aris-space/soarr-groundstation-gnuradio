#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from construct import BitsInteger, BitStruct
from gnuradio import gr
import pmt

# Transfer Frame Primary Header (CCSDS 232.0-B-4, 4.1.2), 5 bytes.
TC_HEADER = BitStruct(
    "tfvn" / BitsInteger(2),           # Transfer Frame Version Number
    "bypass_flag" / BitsInteger(1),    # 0 = Type-A, 1 = Type-B
    "control_flag" / BitsInteger(1),   # 0 = Type-D, 1 = Type-C
    "reserve" / BitsInteger(2),
    "scid" / BitsInteger(10),
    "vcid" / BitsInteger(6),
    "frame_length" / BitsInteger(10),  # total length - 1, FECF and SDLS fields included
    "fsn" / BitsInteger(8),            # frame sequence number
)
TC_HEADER_BYTES = 5


class ccsds_reader(gr.basic_block):
    """
    Split a TC transfer frame into its primary header, published as
    metadata, and its data field.

    Expects the frame as it is once the other layers are done: the FECF
    checked and removed, and, with SDLS, the MAC verified and the security
    fields removed (SDLS Process).
    """

    def __init__(self):
        """
        Args: none.
        """
        gr.basic_block.__init__(self, name="CCSDS Reader", in_sig=None, out_sig=None)

        self.message_port_register_in(pmt.intern("ccsds"))
        self.message_port_register_out(pmt.intern("debug"))
        self.set_msg_handler(pmt.intern("ccsds"), self.decode_ccsds)

    def decode_ccsds(self, msg):
        """
        Args:
            msg (pmt_pair): PDU with metadata dict and u8vector payload, one
                TC transfer frame without FECF and SDLS fields.

        Publishes:
            "debug" (pmt_pair): the frame's data field, Segment Header
                included (see tc_reassembler), and the metadata
                plus telecommand.tc_header: tfvn, bypass_flag, control_flag,
                reserve, scid, vcid, frame_length (as transmitted) and fsn
                (int).

        Drops when:
            - msg is not a pair, its metadata not a dict, or its payload not a u8vector (error - the frame passed its FECF check, not raw RF noise)
            - the payload is shorter than the primary header (error - same)
            - parsing or publishing fails (error - same)
        """
        try:
            if not pmt.is_pair(msg) or not pmt.is_dict(pmt.car(msg)) or not pmt.is_u8vector(pmt.cdr(msg)):
                self.logger.error("Input is not a PDU with a dict and a u8vector payload; dropped.")
                return
            frame = bytes(pmt.u8vector_elements(pmt.cdr(msg)))
            if len(frame) < TC_HEADER_BYTES:
                self.logger.error(f"Frame of {len(frame)} bytes is shorter than the TC primary header; dropped.")
                return

            header = pmt.make_dict()
            for key, value in TC_HEADER.parse(frame[:TC_HEADER_BYTES]).items():
                if not key.startswith("_"):
                    header = pmt.dict_add(header, pmt.intern(key), pmt.from_long(int(value)))
            telecommand = pmt.dict_add(pmt.make_dict(), pmt.intern("tc_header"), header)
            meta = pmt.dict_add(pmt.car(msg), pmt.intern("telecommand"), telecommand)

            data = frame[TC_HEADER_BYTES:]
            self.message_port_pub(pmt.intern("debug"), pmt.cons(meta, pmt.init_u8vector(len(data), list(data))))
        except Exception as exc:
            self.logger.error(f"Failed to parse or publish a TC frame: {exc}")
