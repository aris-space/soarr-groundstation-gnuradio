#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

"""SDLS Apply and SDLS Process as hierarchical blocks, in running
flowgraphs: every service, for TC and TM frames."""

import time

from gnuradio import blocks, gr, gr_unittest
import pmt

from gnuradio.soarr import sdls_apply, sdls_process
from gnuradio.soarr.common.qa_sdls_blocks import DATA, HEADERS, NONCE, NONE, SERVICES, metadata, pdu, secured


class qa_sdls_apply_process(gr_unittest.TestCase):

    def _run(self, dut, msg, expect=True):
        """The message into the block's own in port, in a running
        flowgraph; its first output as (metadata, bytes), or None."""
        tb = gr.top_block()
        source = blocks.message_strobe(msg, 20)
        sink = blocks.message_debug()
        tb.msg_connect((source, "strobe"), (dut, "in"))
        tb.msg_connect((dut, "out"), (sink, "store"))
        tb.start()
        deadline = time.time() + (3.0 if expect else 0.3)
        while not sink.num_messages() and time.time() < deadline:
            time.sleep(0.01)
        tb.stop()
        tb.wait()
        if not sink.num_messages():
            return None
        out = sink.get_message(0)
        return pmt.car(out), bytes(pmt.u8vector_elements(pmt.cdr(out)))

    def test_001_apply_every_service(self):
        for frame_type, (header, _) in HEADERS.items():
            for service in SERVICES:
                msg = pdu(header + DATA, metadata(sdls_service=pmt.intern(service)))
                meta, frame = self._run(sdls_apply(NONCE, frame_type), msg)
                self.assertEqual(frame, secured(frame_type, service), f"{frame_type} {service}")
                for key in ("crypt_key", "auth_key"):
                    self.assertFalse(pmt.dict_has_key(meta, pmt.intern(key)))

    def test_002_process_every_service(self):
        for frame_type in HEADERS:
            for service in SERVICES:
                frame = secured(frame_type, service)
                header = frame[:len(HEADERS[frame_type][0])]  # as received, TC length field included
                meta, out = self._run(sdls_process(NONCE, frame_type), pdu(frame, metadata(sdls_service=pmt.intern(service))))
                self.assertEqual(out, header + DATA, f"{frame_type} {service}")
                for key in ("crypt_key", "auth_key"):
                    self.assertFalse(pmt.dict_has_key(meta, pmt.intern(key)))

    def test_003_frame_with_a_wrong_mac_is_dropped(self):
        for service in SERVICES:
            if service != NONE:
                frame = secured("tc", service)
                msg = pdu(frame[:-1] + bytes([frame[-1] ^ 1]), metadata(sdls_service=pmt.intern(service)))
                self.assertIsNone(self._run(sdls_process(NONCE), msg, expect=False))

    def test_004_invalid_settings_raise(self):
        for block in (sdls_apply, sdls_process):
            for kwargs in ({"nonce": bytes(14)}, {"frame_type": "aos"}):
                with self.assertRaises(ValueError, msg=str(kwargs)):
                    block(**kwargs)


if __name__ == '__main__':
    gr_unittest.run(qa_sdls_apply_process)
