# sdls_header

## Purpose

Inserts the SDLS Security Header, SPI (2 bytes) and SDLS counter (4 bytes),
between a transfer frame's headers and its data field, the second step of
[sdls_apply](sdls_apply.md). With the service `none` it is the SPI alone.
GRC label **SDLS Header Adder**.

## Pipeline position

```
sdls_encryption.out → sdls_header.in
sdls_header.out → sdls_authentication.in
```

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . u8vector)`, a transfer frame without FECF; metadata with `sdls_service` (symbol), `sa_vcid` (int), `spi` (0–65535) and, unless the service is `none`, `sdls_counter` (0 to 2³²−1), integers at the top level or under `sdls.security_header`, where `inject_db` puts them. | `pmt.cons({sdls_service: authentication, spi: 1, sdls_counter: 7}, u8vector(header ‖ data))` |
| `out` | output | The frame with its security header; the metadata is unchanged. | `pmt.cons({sdls_service: authentication, spi: 1, sdls_counter: 7}, u8vector(header ‖ 00 01 00 00 00 07 ‖ data))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `frame_type` | str | `"tc"` | `"tc"` or `"tm"`: where the frame's own headers end (see [sdls_apply.md](sdls_apply.md)). Anything else raises `ValueError`. |

## Behavior / edge cases / current error handling

The frame's VCID must be the one of its security association (`sa_vcid`,
from the Key Database), the same check as on reception
([sdls_authentication_verify.md](sdls_authentication_verify.md)): a frame
that would be dropped there isn't sent.

A TC frame's length field is raised by the 6 (or 2) bytes; a frame that would
exceed 1024 bytes is dropped. Both fields are big-endian.

The counter sits in the Initialization Vector field. With authentication
only, the standard calls the same 4 bytes the Sequence Number field, since
CMAC has no initialization vector; the bytes on air are the same.

**Error handling** ([ADR-0003](../adr/0003-message-handler-error-policy.md)):
the handler's whole body is wrapped in catch-log-drop. Everything that
can be wrong with a message — its shape, the frame, the metadata — raises
inside it and is logged with the reason, at `error` (a TX block, not exposed to
raw RF data); a key never appears in
the log.

## CCSDS reference

CCSDS 355.0-B-2: 4.1.1 (security header); the note in 4.1.1.4.2 allows a
counter-mode initialization vector to serve as the sequence number. SPI 0
and 65535 are reserved by CCSDS; this block doesn't refuse them.

## Known issues / TODOs

None currently.

## Test coverage

`python/soarr/common/qa_sdls_blocks.py` covers the six single SDLS blocks
together, for TC and TM frames, against frames it builds by hand:
this block's output (`test_001`; the SPI alone in
`qa_sdls_apply_process.py`), fields read from the nested metadata
(`test_004`), a TC frame too long with SDLS (`test_005`), malformed
input (`test_011`, `test_013`–`test_015`), and a frame on another
channel than its SPI's (`test_019`).
