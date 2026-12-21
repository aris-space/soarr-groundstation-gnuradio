#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import gr
import numpy as np
import pmt

# CCSDS 131.0-B-5 3.3: rate 1/2, constraint length 7, connection vectors
# G1 = 1111001 and G2 = 1011011 over (current input bit, the 6 previous
# ones), the G2 output inverted, symbols in the order C1, C2.
CONSTRAINT_LENGTH = 7
G1 = 0o171
G2 = 0o133
BURST_MORE = pmt.intern("burst_more")


def _parity(value):
    """The XOR of all bits of value."""
    return bin(value).count("1") & 1


class tm_convolutional_encoder(gr.basic_block):
    """
    Encode CADUs with the CCSDS basic convolutional code (131.0-B-5 3.3):
    rate 1/2, constraint length 7, G1 = 171 and G2 = 133 (octal), G1 first,
    G2 inverted. Optionally NRZ-M differential encoding comes first, as
    3.3.3 recommends.

    The code runs on a continuous stream, so the encoder (and NRZ-M) keeps
    its state from one PDU to the next within a burst: a PDU with the
    metadata `burst_more` = True is followed by another of the same burst.
    Each burst starts from all zeros.
    """

    def __init__(self, nrzm: bool = False):
        """
        Args:
            nrzm (bool): NRZ-M differential encoding before the
                convolutional code: a 1 changes the level, a 0 keeps it.
                For BPSK, it makes the receiver independent of the carrier
                phase; the decoder undoes it after the Viterbi decoder.
        """
        gr.basic_block.__init__(self, name="TM Convolutional Encoder", in_sig=None, out_sig=None)

        self.nrzm = bool(nrzm)
        self._register = 0  # the 6 previous input bits, the latest in bit 5
        self._level = 0     # the NRZ-M level
        self._in_burst = False

        self.message_port_register_in(pmt.intern("in"))
        self.message_port_register_out(pmt.intern("out"))
        self.set_msg_handler(pmt.intern("in"), self.encode)

    def encode(self, msg):
        """
        Args:
            msg (pmt_pair): PDU with metadata dict and u8vector payload, one
                CADU (ASM and codeblock) as packed bytes, e.g. from TM CADU
                Framer. Metadata key:
                    burst_more (bool, optional): True if the next PDU belongs
                        to the same burst, so the encoder continues there.

        Publishes:
            "out" (pmt_pair): the same metadata, and the code symbols packed
                as bytes, most significant bit first: two symbols per input
                bit, so twice as many bytes.

        Drops when:
            - msg is not a pair, its metadata not a dict, or its payload not a u8vector (error - malformed input at the TX boundary, not raw RF noise)
            - the payload is empty (error - same, nothing to encode)
            - encoding or publishing fails (error - same)
        """
        try:
            if not pmt.is_pair(msg) or not pmt.is_dict(pmt.car(msg)) or not pmt.is_u8vector(pmt.cdr(msg)):
                self.logger.error("Input is not a PDU with a dict and a u8vector payload; dropped.")
                return
            meta, data = pmt.car(msg), bytes(pmt.u8vector_elements(pmt.cdr(msg)))
            if not data:
                self.logger.error("Received an empty PDU; nothing to encode.")
                return
            if not self._in_burst:
                self._register, self._level = 0, 0

            symbols = np.empty(16 * len(data), dtype=np.uint8)
            register, level = self._register, self._level
            for index, bit in enumerate(np.unpackbits(np.frombuffer(data, dtype=np.uint8))):
                if self.nrzm:
                    level ^= int(bit)
                    bit = level
                state = (int(bit) << (CONSTRAINT_LENGTH - 1)) | register
                symbols[2 * index] = _parity(state & G1)
                symbols[2 * index + 1] = _parity(state & G2) ^ 1
                register = state >> 1
            self._register, self._level = register, level
            self._in_burst = pmt.eq(pmt.dict_ref(meta, BURST_MORE, pmt.PMT_F), pmt.PMT_T)

            coded = np.packbits(symbols)
            self.message_port_pub(pmt.intern("out"), pmt.cons(meta, pmt.init_u8vector(len(coded), coded.tolist())))
        except Exception as exc:
            self.logger.error(f"Failed to encode or publish a CADU: {exc}")
