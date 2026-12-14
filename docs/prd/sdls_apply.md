# sdls_apply

## Purpose

SDLS ApplySecurity (CCSDS 355.0-B-2), the sending end of SDLS, on a whole
transfer frame, as one hierarchical block: `sdls_encryption`, then
`sdls_header`, then `sdls_authentication`. GRC label **SDLS Apply**,
category `[Soarr]/Common/SDLS`. See
[ADR-0007](../adr/0007-grc-block-tree-and-labels.md) for the hierarchical
block rule.

## The secured frame

SDLS works on the finished transfer frame, not on its data alone, because
the MAC covers the frame's headers too. Only the FECF is added later and
removed earlier. `sdls_frame.py` holds this layout for all SDLS blocks:

```
TC  primary header (5) ‖ SPI (2) ‖ counter (4) ‖ data ‖ MAC (16) ‖ FECF (2)
TM  primary header (6) ‖ secondary header (0–64) ‖ SPI (2) ‖ counter (4) ‖ data ‖ MAC (16) ‖ FECF (2)
```

- **Encrypted:** the data, with AES-256-CTR. The headers stay readable.
- **Authenticated:** everything before the MAC, with AES-256-CMAC. Of a TM
  frame the master channel frame count is left out, as 355.0-B-2 4.2.2.6.2
  requires.
- A **TC** frame grows by the added bytes, and its length field is raised
  before the MAC is computed. A **TM** frame has a fixed length, so
  `tm_frame_encoder` leaves room (its `sdls_mode`).
- A TM frame with an Operational Control Field is dropped: the OCF would
  follow the MAC, which no block here supports.

## Pipeline position

```
TC: inside tc_frame_encoder, tc_primary_header → sdls_apply → digital.crc_append
TM: tm_frame_encoder → key_database (role "tx") → sdls_apply → digital.crc_append
```

On TM the Key Database follows the frame encoder, so that every frame gets
a counter of its own. The three blocks stay in the tree for debugging.

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . u8vector)`, a transfer frame without FECF; metadata with `crypt_key`/`auth_key` (the ones the mode uses), `spi` and `sdls_counter`, top level or under `sdls.security_header`. | `pmt.cons({crypt_key: "0011…", auth_key: "FFEE…", spi: 1, sdls_counter: 7}, u8vector(frame))` |
| `out` | output | The secured frame. Both keys are removed from the metadata. | `pmt.cons({spi: 1, sdls_counter: 7}, u8vector(secured frame))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `mode` | int | `3` | `1` = encryption only, `2` = authentication only, `3` = both; anything else raises `ValueError`. A step left out passes the frame through but still removes its key. |
| `nonce` | bytes | 8 zero bytes | The fixed start of the AES counter block. Never transmitted: the other end needs the same value. Wrong type or length raises `TypeError`/`ValueError`. GRC takes it as the integer `nonce_hex`. |
| `frame_type` | str | `"tc"` | `"tc"` or `"tm"`: where the frame's own headers end (see [sdls_apply.md](sdls_apply.md)). Anything else raises `ValueError`. |

## Behavior / edge cases / current error handling

Only wiring; every drop rule is the inner blocks' own. They are reachable
as `encryption`, `header` and `authentication`. `added_bytes(mode)` in the
same module gives the frame's growth (6 or 22 bytes) to `tm_frame_encoder`.

## CCSDS reference

CCSDS 355.0-B-2 (Space Data Link Security Protocol, July 2022): 4.1
(security header and trailer), 4.2.2.6.2 (authentication mask), 4.2.3
(sending procedures), figures 5-1 and 5-2 (TM and TC frames). The MAC
covers the whole primary header, which 4.2.2.6.2 j leaves to the mission.

## Known issues / TODOs

None currently.

## Test coverage

- `python/soarr/common/qa_sdls_apply_process.py` — 4 test methods: every
  mode for TC and TM frames in a running flowgraph, equal to a frame built
  by hand with pycryptodome (`test_001`); the same for `sdls_process`
  (`test_002`, `test_003`); invalid settings (`test_004`).
- `python/soarr/common/qa_sdls_frame.py` — 9 test methods of the shared
  layout and metadata functions.
- `python/soarr/tests/qa_tm_sdls_chain.py`, `python/soarr/tests/qa_sdls_rx_chain.py`,
  `python/soarr/tc/qa_tc_frame_decoder.py::test_003` — TM and TC from
  payload to payload.
