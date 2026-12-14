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
from .sdls_constants import SPI_BYTES

SDLS = pmt.intern("sdls")
SECURITY_HEADER = pmt.intern("security_header")


class sdls_header_parser(gr.basic_block):
    """
    Read a transfer frame's SCID, VCID and Security Parameter Index (SPI)
    into the metadata, where the RX Key Database looks up the frame's
    security association. Only that tells what follows the SPI, so SDLS
    Process reads the rest. The frame itself passes through unchanged.
    """

    def __init__(self, frame_type: str = sdls_frame.TC):
        """
        Args:
            frame_type (str): "tc" or "tm".

        Raises:
            ValueError: frame_type is neither.
        """
        gr.basic_block.__init__(self, name="SDLS Header Parser", in_sig=None, out_sig=None)

        self.frame_type = sdls_frame.check_frame_type(frame_type)

        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(pmt.intern("out"))
        self.set_msg_handler(pmt.intern("in"), self.parse_header)

    def parse_header(self, msg):
        """
        Args:
            msg (pmt_pair): PDU with a received transfer frame, FECF checked
                and removed.

        Publishes:
            "out" (pmt_pair): the same frame, and the metadata plus
                scid, vcid (int): from the primary header.
                sdls.security_header.spi, .security_param_index (int): the
                    SPI. Other keys under `sdls` are kept.

        Drops when:
            - msg is not a PDU with a dict and a u8vector (error - the frame passed its FECF check, not raw RF noise)
            - the frame is shorter than its headers and the SPI (error - same)
            - parsing or publishing fails (error - same)
        """
        try:
            meta, frame = sdls_frame.unpack(msg)
            start = sdls_frame.header_bytes(frame, self.frame_type)
            if len(frame) < start + SPI_BYTES:
                raise ValueError(f"{len(frame)} bytes hold no security header")
            spi = pmt.from_long(int.from_bytes(frame[start:start + SPI_BYTES], "big"))
            if self.frame_type == sdls_frame.TC:
                scid, vcid = ((frame[0] & 0x03) << 8) | frame[1], frame[2] >> 2
            else:
                scid, vcid = ((frame[0] & 0x3F) << 4) | (frame[1] >> 4), (frame[1] >> 1) & 0b111

            fields = pmt.dict_add(pmt.make_dict(), pmt.intern("spi"), spi)
            fields = pmt.dict_add(fields, pmt.intern("security_param_index"), spi)
            sdls = pmt.dict_ref(meta, SDLS, pmt.make_dict())
            meta = pmt.dict_add(meta, SDLS, pmt.dict_add(sdls, SECURITY_HEADER, fields))
            meta = pmt.dict_add(meta, pmt.intern("scid"), pmt.from_long(scid))
            meta = pmt.dict_add(meta, pmt.intern("vcid"), pmt.from_long(vcid))
            self.message_port_pub(pmt.intern("out"), sdls_frame.pack(meta, frame))
        except Exception as exc:
            self.logger.error(f"Security header not read, frame dropped: {exc}.")
