# sdls_authentication

## Purpose

Appends a 16-byte AES-256-CMAC to a transfer frame, the last step of
[sdls_apply](sdls_apply.md), which also says what the MAC covers. GRC label
**SDLS MAC Adder**.

## Pipeline position

```
sdls_header.out → sdls_authentication.in
sdls_authentication.out → digital.crc_append.in
```

RX counterpart: [sdls_authentication_verify](sdls_authentication_verify.md).

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . u8vector)`, a transfer frame with its security header, without FECF; metadata with `sdls_service` (symbol) and, unless it is `none`, `auth_key` (symbol of hex digits or u8vector, 32 bytes). | `pmt.cons({sdls_service: authentication, auth_key: "FFEE…"}, u8vector(frame))` |
| `out` | output | The frame with the MAC appended; `auth_key` is removed from the metadata. | `pmt.cons({sdls_service: authentication}, u8vector(frame ‖ MAC))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `frame_type` | str | `"tc"` | `"tc"` or `"tm"`: where the frame's own headers end (see [sdls_apply.md](sdls_apply.md)). Anything else raises `ValueError`. |

## Behavior / edge cases / current error handling

A TC frame's length field is raised by 16 before the MAC is computed, so
the MAC covers the final value. It covers the encrypted data, since the
receiver verifies before it decrypts. A frame with the service `none`
passes through without a MAC.

**Error handling** ([ADR-0003](../adr/0003-message-handler-error-policy.md)):
the handler's whole body is wrapped in catch-log-drop. Everything that
can be wrong with a message — its shape, the frame, the metadata — raises
inside it and is logged with the reason, at `error` (a TX block, not exposed to
raw RF data); a key never appears in
the log.

## CCSDS reference

CCSDS 355.0-B-2: 4.2.3.4 (authentication operations), 4.2.2.6.2
(authentication mask), annex E2 (CMAC with a 256-bit key and a 128-bit MAC
is the TC baseline).

## Known issues / TODOs

None currently.

## Test coverage

`python/soarr/common/qa_sdls_blocks.py` covers the six single SDLS blocks
together, for TC and TM frames, against frames it builds by hand:
this block's output (`test_001`), pass-through (`test_002`), a TC frame too
long with the MAC (`test_005`), and truncated or malformed input
(`test_011`–`test_015`).
