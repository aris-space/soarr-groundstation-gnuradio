#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2026 Yannick Kulli.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

from gnuradio import digital, gr

from .bch_encoder import bch_encoder
from .cltu_framer import cltu_framer
from ..common.fecf import FECF_CRC
from ..common.sdls_apply import sdls_apply
from ..common.sdls_constants import NONCE_LEN
from ..common.sdls_frame import TC
from .lfsr_scrambler import lfsr_scrambler
from .tc_primary_header import tc_primary_header


class tc_frame_encoder(gr.hier_block2):
    """
    TC frame data field to CLTU (CCSDS 232.0-B / 355.0-B / 231.0-B) in one
    block: TC primary header, SDLS, FECF, randomizer, BCH (63,56) codewords,
    CLTU start and tail sequences.

    Flow (message ports): in -> tc_primary_header -> sdls_apply ->
    digital.crc_append -> lfsr_scrambler -> bch_encoder -> cltu_framer ->
    out. The data field starts with a Segment Header, as tc_segmenter makes
    it; SDLS expects one in every frame. SDLS works on the frame, since its MAC covers the primary header,
    so it can't be applied before this block. Everything CCSDS
    fixes is built in: the FECF CRC, the randomizer seed, the BCH
    polynomial, the CLTU sequences.
    """

    def __init__(self, scid: int = 0x0, vcid: int = 0x0, sdls: bool = True,
                 nonce: bytes = b"\x00" * NONCE_LEN):
        """
        Args:
            scid (int): Spacecraft ID (10 bits), used when the metadata
                carries none.
            vcid (int): Virtual Channel ID (6 bits), used when the metadata
                carries none.
            sdls (bool): secure the frames, as the service of their SPI
                says: the metadata must carry the service, the keys, the SPI
                and the counter (Key Database).
            nonce (bytes): the fixed 8-byte nonce of the encryption.

        Raises:
            ValueError: scid or vcid doesn't fit its header field, or
                nonce is not 8 bytes.
            TypeError: nonce is not bytes-like.
        """
        gr.hier_block2.__init__(self, "TC Frame Encoder", gr.io_signature(0, 0, 0), gr.io_signature(0, 0, 0))

        self.message_port_register_hier_in("in")
        self.message_port_register_hier_out("out")

        self.primary_header = tc_primary_header(scid=scid, vcid=vcid, is_crc_used=True)
        self.crc = digital.crc_append(FECF_CRC["num_bits"], FECF_CRC["poly"], FECF_CRC["initial_value"],
                                      FECF_CRC["final_xor"], FECF_CRC["input_reflected"],
                                      FECF_CRC["result_reflected"], FECF_CRC["swap_endianness"], 0)
        self.scrambler = lfsr_scrambler()
        self.bch = bch_encoder()
        self.framer = cltu_framer()

        self.msg_connect((self, "in"), (self.primary_header, "in"))
        if sdls:
            self.sdls = sdls_apply(nonce, TC)
            self.msg_connect((self.primary_header, "out"), (self.sdls, "in"))
            self.msg_connect((self.sdls, "out"), (self.crc, "in"))
        else:
            self.msg_connect((self.primary_header, "out"), (self.crc, "in"))
        self.msg_connect((self.crc, "out"), (self.scrambler, "in"))
        self.msg_connect((self.scrambler, "out"), (self.bch, "message"))
        self.msg_connect((self.bch, "codewords"), (self.framer, "in"))
        self.msg_connect((self.framer, "out"), (self, "out"))
