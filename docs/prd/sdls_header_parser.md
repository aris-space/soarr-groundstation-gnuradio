# sdls_header_parser

## Purpose

Reads a received transfer frame's SCID, VCID and Security Parameter Index
(SPI), the first field of the SDLS Security Header, into the metadata, so
the RX Key Database can look up the frame's security association. Only that
tells whether a counter and a MAC follow, so SDLS Process reads those. The
frame passes through unchanged. GRC label **SDLS Header Parser**.

## Pipeline position

```
TC: inside tc_frame_decoder, digital.crc_check.ok → sdls_header_parser → out
TM: digital.crc_check.ok → sdls_header_parser → key_database (role "rx") → sdls_process → tm_frame_decoder
```

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . u8vector)`, a received transfer frame, FECF checked and removed. | `pmt.cons({}, u8vector(21 55 10 4f 00 c0 ‖ 00 01 00 00 00 2a ‖ …))` |
| `out` | output | The same frame; metadata plus `scid`, `vcid` (int) and `sdls.security_header` with `spi`, `security_param_index` (int, the same value). | `pmt.cons({scid: 341, vcid: 4, sdls: {security_header: {spi: 1, …}}}, u8vector(same frame))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `frame_type` | str | `"tc"` | `"tc"` or `"tm"`: where the frame's own headers end (see [sdls_apply.md](sdls_apply.md)). Anything else raises `ValueError`. |

## Behavior / edge cases / current error handling

The fields are read before anything is verified, so they only select the
security association: a forged SPI makes the MAC fail, unless it is the SPI
of an entry without one (see the known issues of
[sdls_authentication_verify.md](sdls_authentication_verify.md)). Other keys
under `sdls` are kept.

**Error handling** ([ADR-0003](../adr/0003-message-handler-error-policy.md)):
the handler's whole body is wrapped in catch-log-drop. Everything that
can be wrong with a message — its shape, the frame, the metadata — raises
inside it and is logged with the reason, at `error`
(the frame passed its FECF check); a key never appears in
the log.

## CCSDS reference

CCSDS 355.0-B-2: 4.1.1 (security header), figures 5-1 and 5-2 (its place in
a frame). CCSDS 232.0-B-4 4.1.2 and 132.0-B-3 4.1.2 for SCID and VCID.

## Known issues / TODOs

None currently.

## Test coverage

`python/soarr/common/qa_sdls_blocks.py` covers the six single SDLS blocks
together, for TC and TM frames, against frames it builds by hand:
the fields, SCID and VCID read and the frame unchanged (`test_006`), other
`sdls` keys kept (`test_010`), and truncated or malformed input
(`test_011`, `test_012`, `test_014`, `test_015`).
