#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import gr
import pmt

from ..common.sdls_constants import SERVICE_NONE
from ..common.sdls_frame import SERVICE_KEY, TC_SEGMENT_HEADER_BYTES, read_counter, read_service
from .tc_segmenter import FLAG_FIRST, FLAG_LAST, FLAG_UNSEGMENTED, MAP_ID_MAX, check_map_id

MAX_PACKET_BYTES = 0xFFFF  # bounds the memory a packet in progress can take

OUT = pmt.intern("out")


class _Partial:
    """A packet in progress: its bytes so far, the metadata of its first
    frame, and the SDLS counter of its latest one (None without one)."""

    def __init__(self, data, meta, counter):
        self.data = bytearray(data)
        self.meta = meta
        self.counter = counter


class tc_reassembler(gr.basic_block):
    """
    Remove the Segment Header of TC frames and join the portions of a packet
    split across them - the RX counterpart of tc_segmenter (CCSDS
    232.0-B-4, 4.4.1 and 4.4.3).

    A packet is published only if it is complete. The sequence flags can't
    tell that a frame in the middle was lost, so the frames of a packet must
    also have consecutive SDLS counters.
    """

    def __init__(self, map_id: int = 0):
        """
        Args:
            map_id (int): Multiplexer Access Point Identifier (6 bits) of
                the packets; frames with another one are dropped.

        Raises:
            ValueError: map_id doesn't fit 6 bits.
        """
        gr.basic_block.__init__(self, name="TC Reassembler", in_sig=None, out_sig=None)

        self.map_id = check_map_id(map_id)
        self._partials = {}  # (SCID, VCID) -> _Partial

        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(OUT)
        self.set_msg_handler(pmt.intern("in"), self.add_segment)

    def add_segment(self, msg):
        """
        Args:
            msg (pmt_pair): PDU with metadata dict and u8vector payload, the
                data field of one TC frame, Segment Header included, as
                ccsds_reader publishes it. Metadata keys:
                    telecommand.tc_header.scid, .vcid (int): the frame's
                        virtual channel; packets are kept apart by it.
                    sdls_service (symbol, optional) and
                    sdls.security_header.sdls_counter (int): the frame's
                        counter, unless the service is "none" or absent.

        Publishes:
            "out" (pmt_pair): one PDU per complete packet, with the metadata
                of its first frame.

        Drops when:
            - msg is not a pair, its metadata not a dict, or its payload not a u8vector (warn - the same level as for lost frames below)
            - the payload holds no data after the Segment Header, or the MAP ID is another one (warn - same)
            - a portion continues or ends a packet whose start wasn't received (warn - a frame was lost on the link)
            - the counter doesn't follow the previous frame's (warn - same); the packet in progress is discarded too
            - another packet starts before the one in progress ended (warn - same); only the one in progress is discarded
            - the packet grows beyond 65535 bytes (warn - same)
            - reading the metadata or publishing fails (warn - same)
        """
        try:
            if not pmt.is_pair(msg) or not pmt.is_dict(pmt.car(msg)) or not pmt.is_u8vector(pmt.cdr(msg)):
                self.logger.warn("Input is not a PDU with a dict and a u8vector payload; dropped.")
                return
            meta, segment = pmt.car(msg), bytes(pmt.u8vector_elements(pmt.cdr(msg)))
            if len(segment) <= TC_SEGMENT_HEADER_BYTES:
                self.logger.warn(f"Segment of {len(segment)} bytes holds no data; dropped.")
                return
            flags, map_id = segment[0] >> 6, segment[0] & MAP_ID_MAX
            if map_id != self.map_id:
                self.logger.warn(f"Segment for MAP ID {map_id}, expected {self.map_id}; dropped.")
                return
            data = segment[TC_SEGMENT_HEADER_BYTES:]
            counter = self._counter(meta)
            channel = self._channel(meta)

            partial = self._partials.pop(channel, None)
            if flags in (FLAG_FIRST, FLAG_UNSEGMENTED):
                if partial is not None:
                    self.logger.warn(f"{self._name(channel)}: the next packet starts before the end of the one in "
                                     f"progress ({len(partial.data)} bytes), which is discarded.")
                if flags == FLAG_UNSEGMENTED:
                    self._publish(data, meta)
                else:
                    self._partials[channel] = _Partial(data, meta, counter)
                return

            if partial is None:
                self.logger.warn(f"{self._name(channel)}: portion of a packet whose start wasn't received; dropped.")
                return
            expected = None if partial.counter is None else partial.counter + 1
            if counter != expected:
                self.logger.warn(f"{self._name(channel)}: SDLS counter {counter} instead of {expected}, frames were "
                                 f"lost; packet in progress ({len(partial.data)} bytes) discarded.")
                return
            if len(partial.data) + len(data) > MAX_PACKET_BYTES:
                self.logger.warn(f"{self._name(channel)}: packet longer than {MAX_PACKET_BYTES} bytes; discarded.")
                return
            partial.data += data
            partial.counter = counter
            if flags == FLAG_LAST:
                self._publish(bytes(partial.data), partial.meta)
            else:
                self._partials[channel] = partial
        except Exception as exc:
            self.logger.warn(f"Failed to read a segment or publish a packet: {exc}")

    def _counter(self, meta):
        """
        Args:
            meta (pmt_dict): the frame's metadata.

        Returns:
            int or None: its SDLS counter, None if it carried none.

        Raises:
            ValueError: the service is unknown, or its counter is missing.
        """
        if not pmt.dict_has_key(meta, pmt.intern(SERVICE_KEY)) or read_service(meta) == SERVICE_NONE:
            return None
        return read_counter(meta)

    def _channel(self, meta):
        """
        Args:
            meta (pmt_dict): the frame's metadata.

        Returns:
            tuple[int, int]: the frame's (SCID, VCID).

        Raises:
            ValueError: the metadata has no telecommand.tc_header with them.
        """
        header = meta
        for key in ("telecommand", "tc_header"):
            header = pmt.dict_ref(header, pmt.intern(key), pmt.PMT_NIL)
            if not pmt.is_dict(header):
                raise ValueError("no telecommand.tc_header in the metadata")
        scid, vcid = (pmt.dict_ref(header, pmt.intern(key), pmt.PMT_NIL) for key in ("scid", "vcid"))
        if not pmt.is_integer(scid) or not pmt.is_integer(vcid):
            raise ValueError("no scid and vcid in telecommand.tc_header")
        return pmt.to_long(scid), pmt.to_long(vcid)

    def _name(self, channel):
        """The (SCID, VCID) pair for a log message."""
        return f"SCID {channel[0]} VCID {channel[1]}"

    def _publish(self, packet, meta):
        """
        Args:
            packet (bytes): one complete packet.
            meta (pmt_dict): the metadata of its first frame.

        Publishes:
            "out" (pmt_pair): (meta . packet as u8vector).
        """
        self.message_port_pub(OUT, pmt.cons(meta, pmt.init_u8vector(len(packet), list(packet))))
