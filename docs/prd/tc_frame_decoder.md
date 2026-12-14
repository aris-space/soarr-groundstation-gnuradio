# tc_frame_decoder

## Purpose

Turns a received bit stream into TC transfer frames (CCSDS
231.0-B / 232.0-B) as one hierarchical block: the stock
`digital.correlate_access_code_tag_bb` on the CLTU start sequence,
`cltu_deframer`, `ccsds_receiver`, the stock `digital.crc_check` (FECF),
and, with SDLS, [sdls_header_parser](sdls_header_parser.md). The RX counterpart of
[tc_frame_encoder](tc_frame_encoder.md). GRC label **TC Frame Decoder**,
category `[Soarr]/TC (Telecommand)`. See
[ADR-0007](../adr/0007-grc-block-tree-and-labels.md) for the hierarchical
block rule.

## Pipeline position

RX chain, from the demodulator's bits to the RX key lookup:

```
(binary slicer: one bit per byte) → tc_frame_decoder (stream in)
tc_frame_decoder.out → key_database (role "rx") → sdls_process → ccsds_reader
                       (without SDLS straight to ccsds_reader)
```

The frames come out whole, but for the FECF, and are parsed after SDLS:
the MAC covers the primary header.

The individual blocks stay in the tree for debugging and custom chains.

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input (stream) | `uint8` items, one bit per item (`0`/`1`), unpacked. | — |
| `out` | output | PDU: `(metadata_dict . u8vector)`, one TC transfer frame without its FECF; with `sdls`, metadata with `scid`, `vcid` and `sdls.security_header` (see [sdls_header_parser.md](sdls_header_parser.md)). | `pmt.cons({scid: 341, vcid: 18, sdls: {…}}, u8vector(frame))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `threshold` | int | `1` | Bit errors allowed in the 16-bit CLTU start sequence (and in the tail), for **both** the correlator and `cltu_deframer` — one value, so the two can't disagree. `0`–`16`, otherwise `ValueError`. |
| `scid_filter_enable`, `scid` | bool, int | `False`, `0` | Keep only frames of this SCID (see [ccsds_receiver.md](ccsds_receiver.md)); `scid` outside 10 bits raises. |
| `vcid_filter_enable`, `vcid` | bool, int | `False`, `0` | Keep only frames of this VCID; `vcid` outside 6 bits raises. |
| `sdls` | bool | `True` | The frames carry a security header: read it into the metadata. |

Built in, as CCSDS fixes them: the access code (`cltu_deframer`'s
default start sequence `EB90`, so correlator and deframer search for the
same pattern), the CLTU tail, the 8-byte codeword, `max_codewords`, the
BCH code and randomizer inside `ccsds_receiver`, and the FECF CRC
(`fecf.FECF_CRC`, shared with TX and TM). Only `crc_check`'s `ok`
output is wired, so a frame failing the FECF check is dropped; it removes
the FECF.

## Behavior / edge cases / current error handling

The block adds no handler of its own, only the wiring; every drop rule is
the inner blocks' own (see their PRDs). The inner blocks are reachable as
`correlator`, `deframer`, `receiver`, `crc` and, with `sdls`,
`security_header`.

## CCSDS reference

CCSDS 231.0-B-4 (TC Synchronization and Channel Coding) — CLTU, BCH
(63,56), randomizer; CCSDS 232.0-B-4 (TC Space Data Link Protocol) —
primary header and FECF.

## Known issues / TODOs

None currently.

## Test coverage

- `python/soarr/tc/qa_tc_frame_decoder.py` — 4 test methods (`test_001`–`test_004`),
  each feeding a running bit stream (CLTUs repeated between carrier-idle
  bits, throttled, so the flowgraph doesn't shut down before the message
  hops have run): the TC Frame Encoder's CLTU decoded back to its frame
  (`test_001`), a frame with a wrong FECF but valid codewords never coming
  out while a good one does (`test_002`), the closed loop from hierarchical
  blocks — `encapsulation_header` → `tc_segmenter` → `key_database` →
  `tc_frame_encoder` → bits → this block → `key_database` (RX) →
  `sdls_process` → `ccsds_reader` → `tc_reassembler` → `encapsulation_parser`
  — returning the original payload with every SDLS service (`test_003`), and an out-of-range threshold or VCID raising
  (`test_004`).
