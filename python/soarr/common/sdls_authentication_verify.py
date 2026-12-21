#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from Crypto.Cipher import AES
from Crypto.Hash import CMAC
from gnuradio import gr
import pmt

from . import sdls_frame
from .sdls_constants import SERVICE_NONE, SPI_BYTES


class sdls_authentication_verify(gr.basic_block):
    """
    Verify and remove the MAC sdls_authentication appended, the first step
    of SDLS ProcessSecurity (CCSDS 355.0-B-2). A frame whose MAC is wrong is
    dropped: its data, headers, SPI or counter were changed, or the key is
    another one. The counter of a verified frame goes into the metadata.

    The frame's SPI must belong to its virtual channel (355.0-B-2 4.2.4.3),
    whatever the service: otherwise a forged frame could pick the SPI of an
    unprotected security association on any channel.

    A frame whose counter isn't higher than the last one accepted for its
    spacecraft and SPI is dropped too: a recorded frame sent again has a
    valid MAC (355.0-B-2 4.2.4.4 f-j). The last counters are kept in memory
    only, so after a restart the first frame of each SPI sets them.

    A frame with the service "none" has no MAC and passes through: anyone
    can have sent it. `sdls_service` stays in the metadata to tell.
    """

    def __init__(self, frame_type: str = sdls_frame.TC):
        """
        Args:
            frame_type (str): "tc" or "tm".

        Raises:
            ValueError: frame_type is neither.
        """
        gr.basic_block.__init__(self, name="SDLS MAC Verifier", in_sig=None, out_sig=None)

        self.frame_type = sdls_frame.check_frame_type(frame_type)
        self._last = {}  # (SCID, SPI) -> the last counter accepted

        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(pmt.intern("out"))
        self.set_msg_handler(pmt.intern("in"), self.verify_message)

    def verify_message(self, msg):
        """
        Args:
            msg (pmt_pair): PDU with a received transfer frame, FECF
                removed, and `sdls_service`, `sa_vcid` and, unless the
                service is "none", `auth_key` in the metadata.

        Publishes:
            "out" (pmt_pair): the frame without its MAC, and the metadata
                without `auth_key`, plus, if there was a MAC,
                sdls.security_header.sdls_counter (uint64, since a PMT long
                is 32 bits signed on Windows).

        Drops when:
            - msg is not a PDU with a dict and a u8vector (error - the frame was checked and parsed before, not raw RF noise)
            - the frame is too short for its headers, the security header and a MAC (error - same)
            - sdls_service, sa_vcid or a needed auth_key is absent or invalid (error - same)
            - the frame is on another virtual channel than its SPI's (error - same; a misrouted or forged frame)
            - the MAC doesn't match (error - same; the frame passed its FECF, so this is a wrong key or a forged frame)
            - the counter isn't higher than the last one accepted for the frame's SCID and SPI (error - same; a replayed frame, or one that arrives out of order)
            - verifying or publishing fails (error - same)
        """
        try:
            meta, frame = sdls_frame.unpack(msg)
            service = sdls_frame.read_service(meta)
            sdls_frame.check_channel(meta, frame, self.frame_type)
            if service != SERVICE_NONE:
                start = sdls_frame.header_bytes(frame, self.frame_type)
                if len(frame) < start + sdls_frame.added_bytes(service):
                    raise ValueError(f"{len(frame)} bytes are too short for a security header and a MAC")
                frame, tag = frame[:-sdls_frame.MAC_BYTES], frame[-sdls_frame.MAC_BYTES:]
                mac = CMAC.new(sdls_frame.read_key(meta, "auth_key"), ciphermod=AES)
                mac.update(sdls_frame.authentication_payload(frame, self.frame_type))
                try:
                    mac.verify(tag)
                except ValueError:
                    raise ValueError("the MAC doesn't match") from None
                counter = int.from_bytes(frame[start + SPI_BYTES:start + sdls_frame.security_header_bytes(service)], "big")
                association = (sdls_frame.channel_ids(frame, self.frame_type)[0], frame[start:start + SPI_BYTES])
                last = self._last.get(association)
                if last is not None and counter <= last:
                    raise ValueError(f"counter {counter} is not higher than the last one accepted, {last}: replayed")
                self._last[association] = counter
                meta = sdls_frame.set_counter(meta, counter)
            meta = pmt.dict_delete(meta, pmt.intern("auth_key"))
            self.message_port_pub(pmt.intern("out"), sdls_frame.pack(meta, frame))
        except Exception as exc:
            self.logger.error(f"Frame not authenticated, dropped: {exc}.")
