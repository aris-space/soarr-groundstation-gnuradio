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
    Read a transfer frame's SCID, VCID and SDLS Security Header into the
    metadata, where the RX Key Database and SDLS Process look for them. The
    frame itself passes through unchanged: its MAC covers these bytes, so
    they can only be removed once it is verified.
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
                sdls.security_header:
                    spi, security_param_index (int): the SPI.
                    sdls_counter, initialization_vector (uint64): the
                        counter; a PMT long is only 32 bits signed on
                        Windows.
                Other keys under `sdls` are kept.

        Drops when:
            - msg is not a PDU with a dict and a u8vector (error - the frame passed its FECF check, not raw RF noise)
            - the frame is shorter than its headers and the security header (error - same)
            - parsing or publishing fails (error - same)
        """
        try:
            meta, frame = sdls_frame.unpack(msg)
            start = sdls_frame.header_bytes(frame, self.frame_type)
            header = frame[start:start + sdls_frame.SECURITY_HEADER_BYTES]
            if len(header) < sdls_frame.SECURITY_HEADER_BYTES:
                raise ValueError(f"{len(frame)} bytes hold no complete security header")
            spi = int.from_bytes(header[:SPI_BYTES], "big")
            counter = int.from_bytes(header[SPI_BYTES:], "big")
            if self.frame_type == sdls_frame.TC:
                scid, vcid = ((frame[0] & 0x03) << 8) | frame[1], frame[2] >> 2
            else:
                scid, vcid = ((frame[0] & 0x3F) << 4) | (frame[1] >> 4), (frame[1] >> 1) & 0b111

            fields = pmt.make_dict()
            for key, value in (("spi", pmt.from_long(spi)), ("security_param_index", pmt.from_long(spi)),
                               ("sdls_counter", pmt.from_uint64(counter)),
                               ("initialization_vector", pmt.from_uint64(counter))):
                fields = pmt.dict_add(fields, pmt.intern(key), value)
            sdls = pmt.dict_ref(meta, SDLS, pmt.make_dict())
            meta = pmt.dict_add(meta, SDLS, pmt.dict_add(sdls, SECURITY_HEADER, fields))
            meta = pmt.dict_add(meta, pmt.intern("scid"), pmt.from_long(scid))
            meta = pmt.dict_add(meta, pmt.intern("vcid"), pmt.from_long(vcid))
            self.message_port_pub(pmt.intern("out"), sdls_frame.pack(meta, frame))
        except Exception as exc:
            self.logger.error(f"Security header not read, frame dropped: {exc}.")
