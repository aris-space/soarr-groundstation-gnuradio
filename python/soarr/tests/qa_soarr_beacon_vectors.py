#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""The TM chain against soarr-beacon's test vectors: beacon frames as
gr-satellites outputs them, built by soarr-beacon's own encoder with the
public test key. The station must accept the valid ones and reject the
tampered and replayed ones (test-vectors/README.md there), and its transmit
blocks must build the valid ones byte for byte."""

import json
from pathlib import Path
import time

from gnuradio import blocks, digital, gr, gr_unittest
import pmt

from gnuradio.soarr import (encapsulation_header, encapsulation_parser, key_database, sdls_apply, sdls_header_parser,
                            sdls_process, tm_frame_decoder, tm_frame_encoder)
from gnuradio.soarr.common.fecf import FECF_CRC
from gnuradio.soarr.tests import soarr_beacon

EXAMPLE_DB = str(Path(__file__).resolve().parents[3] / "examples" / "db_client_example.yaml")
CRC = [FECF_CRC[key] for key in ("num_bits", "poly", "initial_value", "final_xor", "input_reflected", "result_reflected",
                                 "swap_endianness")]
VALID = [f"valid/{n:03d}" for n in range(1, 14)]
SECURITY_HEADER_END = 6 + 8 + 6  # primary header, secondary header with the callsign, SPI and counter


def _packet_data(frame):
    """The data field of the encapsulation packet in a beacon frame: CSP
    header and protobuf message (frame-format.md)."""
    header = 2 if frame[SECURITY_HEADER_END] & 0b11 == 1 else 4
    length = frame[SECURITY_HEADER_END + 1] if header == 2 else int.from_bytes(frame[SECURITY_HEADER_END + 2:SECURITY_HEADER_END + 4], "big")
    return frame[SECURITY_HEADER_END + header:SECURITY_HEADER_END + length]


class qa_soarr_beacon_vectors(gr_unittest.TestCase):

    def _receive(self, frames, expected):
        """Frames into one receiver, as gr-satellites hands them over: FECF
        check, security header, key lookup, SDLS, TM frame decoder,
        encapsulation parser. The packets that come out, with their
        metadata."""
        crc = digital.crc_check(*CRC, True, 0)
        sink = blocks.message_debug()
        chain = [(crc, "in", "ok"), (sdls_header_parser("tm"), "in", "out"),
                 (key_database(role="rx", db_type=1, yaml_path=EXAMPLE_DB), "in", "out"),
                 (sdls_process(frame_type="tm"), "in", "out"), (tm_frame_decoder(fecf=False), "in", "out"),
                 (encapsulation_parser(), "in", "out"), (sink, "store")]
        tb = gr.top_block()
        for a, b in zip(chain, chain[1:]):
            tb.msg_connect((a[0], a[-1]), (b[0], b[1]))
        tb.start()
        for frame in frames:
            crc.to_basic_block()._post(pmt.intern("in"), pmt.cons(pmt.make_dict(), pmt.init_u8vector(len(frame), list(frame))))
        deadline = time.time() + (3.0 if expected else 0.5)
        while sink.num_messages() < expected and time.time() < deadline:
            time.sleep(0.01)
        time.sleep(0.2)  # an unexpected extra packet would arrive now
        tb.stop()
        tb.wait()
        return [sink.get_message(i) for i in range(sink.num_messages())]

    # Every valid beacon is authenticated and comes out as its CSP packet,
    # with the counter the vector's JSON gives. 013 has another master
    # channel frame count, which the MAC leaves out.
    def test_001_valid_frames_are_accepted(self):
        for name in VALID:
            with self.subTest(vector=name):
                frame = soarr_beacon.frame(name)
                expected = json.loads(soarr_beacon.fetch(f"test-vectors/{name}.json"))["headers"]
                (msg,) = self._receive([frame], 1)
                self.assertEqual(bytes(pmt.u8vector_elements(pmt.cdr(msg))), _packet_data(frame))
                meta = pmt.car(msg)
                counter = pmt.dict_ref(pmt.dict_ref(pmt.dict_ref(meta, pmt.intern("sdls"), pmt.PMT_NIL),
                                                    pmt.intern("security_header"), pmt.PMT_NIL), pmt.intern("sdls_counter"), pmt.PMT_NIL)
                self.assertEqual(pmt.to_uint64(counter), expected["counter"])
                self.assertEqual(pmt.symbol_to_string(pmt.dict_ref(meta, pmt.intern("sdls_service"), pmt.PMT_NIL)), "authentication")
                for key in ("scid", "vcid"):
                    self.assertEqual(pmt.to_long(pmt.dict_ref(meta, pmt.intern(key), pmt.PMT_NIL)), expected[key])

    # 001: a bit changed, FECF and MAC fail. 002: the same with the FECF
    # recomputed, only the MAC fails. 003: another virtual channel frame
    # count, which the MAC covers.
    def test_002_tampered_frames_are_rejected(self):
        for name in ("tampered/001", "tampered/002", "tampered/003"):
            with self.subTest(vector=name):
                self.assertEqual(self._receive([soarr_beacon.frame(name)], 0), [])

    # After valid/001 (counter 42), a copy of it and a frame with counter 41
    # are authentic but old.
    def test_003_replayed_frames_are_rejected(self):
        frames = [soarr_beacon.frame(name) for name in ("valid/001", "replayed/001", "replayed/002")]
        self.assertEqual(len(self._receive(frames, 1)), 1)


    def _transmit(self, data, frame_length, mc_count, vc_count, counter):
        """The frame the beacon transmit chain of examples/tm_beacon_*.grc
        builds for a packet's data field, from the encapsulation header up to
        the FECF, as the vector's frame counts and counter. Frames on another
        virtual channel, with an SPI the database doesn't know, advance the
        master channel frame count without using up a counter; frames on the
        beacon's channel advance both."""
        def pdu(payload, **meta):
            d = pmt.make_dict()
            for key, value in dict(scid=0x155, **meta).items():
                d = pmt.dict_add(d, pmt.intern(key), pmt.from_long(value))
            return pmt.cons(d, pmt.init_u8vector(len(payload), list(payload)))

        source = encapsulation_header()
        keys = key_database(role="tx", scid=0x155, spi=1, vcid=1, service="authentication")
        keys.store._db["341"]["1"]["sdls_counter"] = counter - vc_count
        sink = blocks.message_debug()
        chain = [(source, "in", "out"),
                 (tm_frame_encoder(scid=0x155, vcid=1, frame_length=frame_length, sdls_service="authentication"), "in", "out"),
                 (keys, "in", "out"), (sdls_apply(frame_type="tm"), "in", "out"), (digital.crc_append(*CRC, 0), "in", "out"),
                 (sink, "store")]
        tb = gr.top_block()
        for a, b in zip(chain, chain[1:]):
            tb.msg_connect((a[0], a[-1]), (b[0], b[1]))
        tb.start()
        msgs = ([pdu(b"\x00", vcid=2, spi=9)] * (mc_count - vc_count) + [pdu(b"\x00", spi=1)] * vc_count + [pdu(data, spi=1)])
        for msg in msgs:
            source.to_basic_block()._post(pmt.intern("in"), msg)
        deadline = time.time() + 10
        while sink.num_messages() < vc_count + 1 and time.time() < deadline:
            time.sleep(0.01)
        tb.stop()
        tb.wait()
        self.assertEqual(sink.num_messages(), vc_count + 1)
        return bytes(pmt.u8vector_elements(pmt.cdr(sink.get_message(vc_count))))

    # The transmit blocks of the beacon flowgraphs build soarr-beacon's frames
    # byte for byte from the same content: headers, callsign, counter, fill,
    # MAC and FECF.
    def test_004_transmitter_builds_the_valid_frames(self):
        for name in VALID:
            with self.subTest(vector=name):
                frame = soarr_beacon.frame(name)
                vector = json.loads(soarr_beacon.fetch(f"test-vectors/{name}.json"))
                headers = vector["headers"]
                built = self._transmit(_packet_data(frame), vector["frame_length"], headers["mc_count"], headers["vc_count"],
                                       headers["counter"])
                self.assertEqual(built.hex(), frame.hex())


if __name__ == '__main__':
    gr_unittest.run(qa_soarr_beacon_vectors)
