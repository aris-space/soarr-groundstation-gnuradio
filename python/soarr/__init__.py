#
# Copyright 2008,2009 Free Software Foundation, Inc.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

# The presence of this file turns this directory into a Python package

'''
gr-soarr: CCSDS Telecommand (TC) uplink blocks for the ARIS SOARR ground
station.

TX chain: encapsulation_header -> tc_segmenter -> inject_db ->
tc_primary_header -> sdls_encryption -> sdls_header -> sdls_authentication ->
(digital.crc_append) -> lfsr_scrambler -> bch_encoder -> cltu_framer -> plop_modulator (BPSK to the
SDR, PLOP-1 bursts or PLOP-2 continuous carrier, switchable at runtime).
cltu_burst_builder and acquisition_idle_sequencer are byte-level
alternatives for use with GNU Radio's own modulators.

RX chain: cltu_deframer -> ccsds_receiver -> (digital.crc_check) ->
sdls_header_parser -> inject_db -> sdls_authentication_verify ->
sdls_decryption -> ccsds_reader -> tc_reassembler -> encapsulation_parser.

inject_db fetches keys and counters from db_client; data_creator and
system_tester support loopback testing. See docs/architecture.md.
'''
import os

# import pybind11 generated symbols into the soarr namespace
try:
    # this might fail if the module is python-only
    from .soarr_python import *
except ModuleNotFoundError:
    pass

# Every block is importable from gnuradio.soarr itself, whichever folder it is in
from .common.cltu_burst_builder import cltu_burst_builder
from .common.db_client import db_client
from .common.sdls_authentication import sdls_authentication
from .common.sdls_encryption import sdls_encryption
from .common.inject_db import inject_db
from .common.sdls_header import sdls_header
from .common.sdls_header_parser import sdls_header_parser
from .common.encapsulation_header import encapsulation_header
from .common.encapsulation_parser import encapsulation_parser
from .common.sdls_decryption import sdls_decryption
from .common.sdls_authentication_verify import sdls_authentication_verify
from .common.sdls_apply import sdls_apply
from .common.sdls_process import sdls_process
from .common.key_database import key_database

from .tc.cltu_framer import cltu_framer
from .tc.plop_modulator import plop_modulator
from .tc.bch_encoder import bch_encoder
from .tc.lfsr_scrambler import lfsr_scrambler
from .tc.tc_segmenter import tc_segmenter
from .tc.tc_reassembler import tc_reassembler
from .tc.tc_primary_header import tc_primary_header
from .tc.ccsds_reader import ccsds_reader
from .tc.bch_decoder import bch_decoder
from .tc.cltu_deframer import cltu_deframer
from .tc.lfsr_descrambler import lfsr_descrambler
from .tc.ccsds_receiver import ccsds_receiver
from .tc.tc_frame_encoder import tc_frame_encoder
from .tc.tc_frame_decoder import tc_frame_decoder
from .tc.acquisition_idle_sequencer import acquisition_idle_sequencer

from .tm.tm_randomizer import tm_randomizer
from .tm.tm_cadu_framer import tm_cadu_framer
from .tm.tm_convolutional_encoder import tm_convolutional_encoder
from .tm.tm_frame_encoder import tm_frame_encoder
from .tm.tm_frame_decoder import tm_frame_decoder

from .utilities.data_creator import data_creator
from .utilities.system_tester import system_tester
