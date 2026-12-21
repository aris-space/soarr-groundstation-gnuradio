# sdls_apply

## Purpose

SDLS ApplySecurity (CCSDS 355.0-B-2), the sending end of SDLS, on a whole
transfer frame, as one hierarchical block: `sdls_encryption`, then
`sdls_header`, then `sdls_authentication`. GRC label **SDLS Apply**,
category `[Soarr]/Common/SDLS`. See
[ADR-0007](../adr/0007-grc-block-tree-and-labels.md) for the hierarchical
block rule.

## The secured frame

SDLS works on the finished transfer frame ([ADR-0010](../adr/0010-sdls-on-whole-frames.md)), not on its data alone, because
the MAC covers the frame's headers too. Only the FECF is added later and
removed earlier. `sdls_frame.py` holds this layout for all SDLS blocks:

```
TC  primary header (5) ‖ segment header (1) ‖ SPI (2) ‖ counter (4) ‖ data ‖ MAC (16) ‖ FECF (2)
TM  primary header (6) ‖ secondary header (0–64) ‖ SPI (2) ‖ counter (4) ‖ data ‖ MAC (16) ‖ FECF (2)
```

What a frame gets is decided by its **service**, which belongs to the
security association (the SPI) and is set in the Key Database. The beacon is
authenticated too, so beacon frames that other stations receive can be
checked before they are trusted.

| Service | SPI | Counter, MAC | Data | SOARR uses it for |
|---|---|---|---|---|
| `none` | yes | no | plain | nothing |
| `authentication` | yes | yes | plain | the beacon and session telemetry |
| `authenticated_encryption` | yes | yes | encrypted | telecommands |

Every TC frame has a segment header, as [tc_segmenter](tc_segmenter.md) adds
it; without one the first data byte would be taken for it.

- **Encrypted:** the data, with AES-256-CTR. The headers stay readable.
- **Authenticated:** everything before the MAC, with AES-256-CMAC. Of a TM
  frame the master channel frame count is left out, as 355.0-B-2 4.2.2.6.2
  requires.
- A **TC** frame grows by the added bytes, and its length field is raised
  before the MAC is computed. A **TM** frame has a fixed length, so
  `tm_frame_encoder` leaves room (its `sdls_service`).
- A TM frame with an Operational Control Field is dropped: the OCF would
  follow the MAC, which no block here supports.

## Pipeline position

```
TC: key_database (role "tx") → tc_frame_encoder, inside it tc_primary_header → sdls_apply → digital.crc_append
TM: tm_frame_encoder → key_database (role "tx") → sdls_apply → digital.crc_append
```

The Key Database follows the block that splits packets into frames
(`tc_segmenter`, `tm_frame_encoder`), so that every frame gets a counter of
its own. The three blocks stay in the tree for debugging.

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . u8vector)`, a transfer frame without FECF; metadata from the Key Database: `sdls_service`, `crypt_key`/`auth_key` (the ones the service uses), and `spi` and `sdls_counter` (not with `none`), top level or under `sdls.security_header`. | `pmt.cons({sdls_service: authenticated_encryption, crypt_key: "0011…", auth_key: "FFEE…", spi: 4, sdls_counter: 7}, u8vector(frame))` |
| `out` | output | The secured frame. Both keys are removed from the metadata. | `pmt.cons({sdls_service: authenticated_encryption, spi: 4, sdls_counter: 7}, u8vector(secured frame))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `nonce` | bytes | 8 zero bytes | The fixed start of the AES counter block. Never transmitted: the other end needs the same value. Wrong type or length raises `TypeError`/`ValueError`. GRC takes it as the integer `nonce_hex`. |
| `frame_type` | str | `"tc"` | `"tc"` or `"tm"`: where the frame's own headers end (see [sdls_apply.md](sdls_apply.md)). Anything else raises `ValueError`. |

## Behavior / edge cases / current error handling

Only wiring; every drop rule is the inner blocks' own. They are reachable
as `encryption`, `header` and `authentication`. A step the service leaves
out passes the frame through and still removes its key from the metadata. A
frame without `sdls_service` is dropped: no Key Database comes before this
block. `sdls_frame.added_bytes(service)` gives the frame's growth (2 or 22
bytes) to `tm_frame_encoder`.

## CCSDS reference

CCSDS 355.0-B-2 (Space Data Link Security Protocol, July 2022): 4.1
(security header and trailer), 4.2.2.6.2 (authentication mask), 4.2.3
(sending procedures), figures 5-1 and 5-2 (TM and TC frames). The MAC
covers the whole primary header, which 4.2.2.6.2 j leaves to the mission.
Encryption without authentication, which the standard allows, is not
offered: it can't tell a changed frame from a good one.

## Known issues / TODOs

None currently.

## Test coverage

- `python/soarr/common/qa_sdls_apply_process.py` — 4 test methods: every
  service for TC and TM frames in a running flowgraph, equal to a frame built
  by hand with pycryptodome (`test_001`); the same for `sdls_process`
  (`test_002`, `test_003`); invalid settings (`test_004`).
- `python/soarr/common/qa_sdls_frame.py` — 12 test methods of the shared
  layout and metadata functions.
- `python/soarr/tests/qa_tm_sdls_chain.py`, `python/soarr/tests/qa_sdls_rx_chain.py`,
  `python/soarr/tests/qa_tc_segmentation_chain.py`,
  `python/soarr/tc/qa_tc_frame_decoder.py::test_003` — TM and TC from
  payload to payload.
