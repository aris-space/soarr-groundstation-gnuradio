# sdls_authentication_verify

## Purpose

Verifies and removes the AES-256-CMAC of a received transfer frame, the
first step of [sdls_process](sdls_process.md). A frame whose MAC is wrong is
dropped. GRC label **SDLS MAC Verifier**.

## Pipeline position

```
key_database (role "rx").out → sdls_authentication_verify.in
sdls_authentication_verify.out → sdls_decryption.in
```

TX counterpart: [sdls_authentication](sdls_authentication.md).

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . u8vector)`, a received transfer frame without FECF; metadata with `auth_key` (symbol of hex digits or u8vector, 32 bytes). | `pmt.cons({auth_key: "FFEE…"}, u8vector(frame ‖ MAC))` |
| `out` | output | The verified frame without the MAC; `auth_key` is removed from the metadata. | `pmt.cons({}, u8vector(frame))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `authentication_state` | bool | `True` | `False` passes frames through unverified; only `auth_key` is removed. |
| `frame_type` | str | `"tc"` | `"tc"` or `"tm"`: where the frame's own headers end (see [sdls_apply.md](sdls_apply.md)). Anything else raises `ValueError`. |

## Behavior / edge cases / current error handling

The MAC is computed over the frame exactly as received, so any changed
byte — data, SPI, counter, SCID, VCID, length — makes it fail. The one
exception is the master channel frame count of a TM frame (see
[sdls_apply.md](sdls_apply.md)). The comparison is pycryptodome's
`CMAC.verify`, which takes the same time wherever the first difference is.

**Error handling** ([ADR-0003](../adr/0003-message-handler-error-policy.md)):
the handler's whole body is wrapped in catch-log-drop. Everything that
can be wrong with a message — its shape, the frame, the metadata — raises
inside it and is logged with the reason, at `error` (the frame passed
its FECF check before it got here); a key never appears in
the log.

## CCSDS reference

CCSDS 355.0-B-2: 4.2.4.4 a–e (authentication operations on reception).

## Known issues / TODOs

- **No replay protection.** A recorded frame sent again has a valid MAC and
  is accepted; 355.0-B-2 4.2.4.4 f–j, comparing the counter with the last
  accepted one, is not implemented.

## Test coverage

`python/soarr/common/qa_sdls_blocks.py` covers the six single SDLS blocks
together, for TC and TM frames, against frames it builds by hand:
the verified frame (`test_006`), every single byte changed in turn
(`test_008`), a wrong key (`test_009`), pass-through (`test_002`), and
truncated or malformed input (`test_011`–`test_015`).
