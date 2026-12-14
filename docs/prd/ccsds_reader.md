# ccsds_reader

## Purpose

Splits a TC transfer frame into its primary header, published as metadata,
and its data field: the counterpart of
[tc_primary_header](tc_primary_header.md). GRC label **TC Frame Parser**,
category `[Soarr]/TC (Telecommand)/Frame`.

## Pipeline position

RX chain, after the security layer, which needs the whole frame:

```
sdls_process.out → ccsds_reader.ccsds      (without SDLS: tc_frame_decoder.out)
ccsds_reader.debug → tc_reassembler.in
```

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `ccsds` | input | PDU: `(metadata_dict . u8vector)`, one TC transfer frame without FECF, MAC and security header. | `pmt.cons({}, u8vector(21 55 48 39 00 ‖ c0 ‖ data))` |
| `debug` | output | PDU: the data field, segment header included; metadata plus `telecommand.tc_header` with `tfvn`, `bypass_flag`, `control_flag`, `reserve`, `scid`, `vcid`, `frame_length`, `fsn` (int). Despite its name this is the block's regular output. | `pmt.cons({telecommand: {tc_header: {scid: 341, vcid: 18, …}}}, u8vector(c0 ‖ data))` |

## Parameters

None.

## Behavior / edge cases / current error handling

The data field is everything after the 5-byte header, so it starts with the
segment header, which [tc_reassembler](tc_reassembler.md) reads. `frame_length` is
published as transmitted, so with SDLS it counts bytes that are gone by
now; `ccsds_receiver` has used it to cut the frame, and nothing here
depends on it. The flags and the sequence number are published, not
checked.

**Error handling** ([ADR-0003](../adr/0003-message-handler-error-policy.md)):
a message that isn't a PDU with a dict and a u8vector, a frame shorter than
its header, and any failure while publishing are dropped and logged at
`error`.

## CCSDS reference

CCSDS 232.0-B-4 (TC Space Data Link Protocol), 4.1.2: the primary header.

## Known issues / TODOs

None currently.

## Test coverage

- `python/soarr/tc/qa_ccsds_reader.py` — 4 test methods: header and data
  field with other metadata kept (`test_001`), every header bit in its field
  (`test_002`), malformed input (`test_003`), a publish failure caught
  (`test_004`).
- `python/soarr/tests/qa_sdls_rx_chain.py`,
  `python/soarr/tc/qa_tc_frame_decoder.py::test_003` — in the RX chain.
