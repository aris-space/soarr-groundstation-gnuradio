# sdls_process

## Purpose

SDLS ProcessSecurity (CCSDS 355.0-B-2), the receiving end of SDLS, on a
whole transfer frame, as one hierarchical block:
`sdls_authentication_verify`, then `sdls_decryption`, which also removes the
security header. The RX counterpart of [sdls_apply](sdls_apply.md), which
describes the secured frame. GRC label **SDLS Process**, category
`[Soarr]/Common/SDLS`. See [ADR-0007](../adr/0007-grc-block-tree-and-labels.md)
for the hierarchical block rule.

## Pipeline position

```
TC: tc_frame_decoder → key_database (role "rx") → sdls_process → ccsds_reader → encapsulation_parser
TM: sdls_header_parser → key_database (role "rx") → sdls_process → tm_frame_decoder → encapsulation_parser
```

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . u8vector)`, a received transfer frame without FECF; metadata with `crypt_key`/`auth_key` (the ones the mode uses) and `sdls_counter`. | `pmt.cons({crypt_key: "0011…", auth_key: "FFEE…", sdls: {security_header: {sdls_counter: 7, …}}}, u8vector(secured frame))` |
| `out` | output | The frame as it was before SDLS Apply (a TC length field as transmitted). Both keys are removed from the metadata. | `pmt.cons({…}, u8vector(header ‖ data))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `mode` | int | `3` | `1` = encryption only, `2` = authentication only, `3` = both, as on TX; anything else raises `ValueError`. |
| `nonce` | bytes | 8 zero bytes | The fixed start of the AES counter block. Never transmitted: the other end needs the same value. Wrong type or length raises `TypeError`/`ValueError`. GRC takes it as the integer `nonce_hex`. |
| `frame_type` | str | `"tc"` | `"tc"` or `"tm"`: where the frame's own headers end (see [sdls_apply.md](sdls_apply.md)). Anything else raises `ValueError`. |

## Behavior / edge cases / current error handling

Only wiring; every drop rule is the inner blocks' own. They are reachable
as `verification` and `decryption`. A frame whose MAC fails never reaches
decryption.

## CCSDS reference

CCSDS 355.0-B-2: 4.2.4 (receiving procedures).

## Known issues / TODOs

- No replay protection yet, see
  [sdls_authentication_verify.md](sdls_authentication_verify.md).

## Test coverage

- `python/soarr/common/qa_sdls_apply_process.py` — every mode for TC and TM
  frames in a running flowgraph (`test_002`), a wrong MAC dropped
  (`test_003`), invalid settings (`test_004`).
- The chain tests listed in [sdls_apply.md](sdls_apply.md).
