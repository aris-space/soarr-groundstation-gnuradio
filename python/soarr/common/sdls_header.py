#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import gr
import pmt

from . import sdls_frame
from .sdls_constants import SDLS_COUNTER_BYTES, SERVICE_NONE, SPI_BYTES, SPI_MAX


class sdls_header(gr.basic_block):
    """
    Insert the SDLS Security Header - SPI (2 bytes) and SDLS counter (4
    bytes, the Initialization Vector field) - between a transfer frame's
    headers and its data field (CCSDS 355.0-B-2, 4.1.1), the second step of
    SDLS ApplySecurity. With the service "none" it is the SPI alone. Raises
    a TC frame's length field accordingly.
    """

    def __init__(self, frame_type: str = sdls_frame.TC):
        """
        Args:
            frame_type (str): "tc" or "tm".

        Raises:
            ValueError: frame_type is neither.
        """
        gr.basic_block.__init__(self, name="SDLS Header", in_sig=None, out_sig=None)

        self.frame_type = sdls_frame.check_frame_type(frame_type)

        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(pmt.intern("out"))
        self.set_msg_handler(pmt.intern("in"), self.add_header)

    def add_header(self, msg):
        """
        Args:
            msg (pmt_pair): PDU with a transfer frame without FECF, and
                `sdls_service`, `sa_vcid`, `spi` (int) and, unless the
                service is "none", `sdls_counter` (int) in the metadata,
                spi and sdls_counter at the top level or under
                `sdls.security_header`.

        Publishes:
            "out" (pmt_pair): the frame with the security header inserted,
                and the metadata as it was.

        Drops when:
            - msg is not a PDU with a dict and a u8vector (error - malformed input at the TX boundary, not raw RF noise)
            - the frame is shorter than its headers, or a TC frame gets too long (error - same)
            - sdls_service, sa_vcid, spi or a needed sdls_counter is absent or invalid (error - same)
            - the frame is on another virtual channel than its SPI's (error - same; the flowgraph's VCID and the Key Database disagree)
            - building or publishing fails (error - same)
        """
        try:
            meta, frame = sdls_frame.unpack(msg)
            start = sdls_frame.header_bytes(frame, self.frame_type)
            sdls_frame.check_channel(meta, frame, self.frame_type)
            header = sdls_frame.read_field(meta, "spi", SPI_MAX).to_bytes(SPI_BYTES, "big")
            if sdls_frame.read_service(meta) != SERVICE_NONE:
                header += sdls_frame.read_counter(meta).to_bytes(SDLS_COUNTER_BYTES, "big")
            frame = sdls_frame.add_to_frame_length(frame, self.frame_type, len(header))
            self.message_port_pub(pmt.intern("out"), sdls_frame.pack(meta, frame[:start] + header + frame[start:]))
        except Exception as exc:
            self.logger.error(f"Security header not added, frame dropped: {exc}.")
