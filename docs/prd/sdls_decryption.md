# sdls_decryption

## Purpose

Decrypts a verified transfer frame's data field with AES-256-CTR and
removes the security header, the last step of
[sdls_process](sdls_process.md). Out comes the frame as it was before SDLS.
GRC label **SDLS Decryption**.

## Pipeline position

```
sdls_authentication_verify.out → sdls_decryption.in
sdls_decryption.out → ccsds_reader.ccsds (TC) or tm_frame_decoder.in (TM)
```

TX counterpart: [sdls_encryption](sdls_encryption.md).

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . u8vector)`, a transfer frame with its security header, without MAC and FECF; metadata with `sdls_service` and, to decrypt, `crypt_key`, as `sdls_encryption` takes them. | `pmt.cons({sdls_service: authenticated_encryption, crypt_key: "0011…"}, u8vector(header ‖ SPI ‖ counter ‖ ciphertext))` |
| `out` | output | The frame's own headers as received, and the plaintext; `crypt_key` is removed from the metadata. | `pmt.cons({…}, u8vector(header ‖ data))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `nonce` | bytes | 8 zero bytes | The fixed start of the AES counter block. Never transmitted: the other end needs the same value. Wrong type or length raises `TypeError`/`ValueError`. GRC takes it as the integer `nonce_hex`. |
| `frame_type` | str | `"tc"` | `"tc"` or `"tm"`: where the frame's own headers end (see [sdls_apply.md](sdls_apply.md)). Anything else raises `ValueError`. |

## Behavior / edge cases / current error handling

Only a frame with the service `authenticated_encryption` is decrypted. The
security header of every frame is removed: 2 bytes with `none`, otherwise 6.

The counter block is `sdls_encryption`'s, with the counter from the frame
itself, whose MAC covers it. A TC frame's length field is not
lowered again: it stays what was transmitted, and `ccsds_reader` doesn't
use it. Must come after the MAC check, since the MAC covers the encrypted
bytes; decryption alone can't tell a changed frame from a good one.

**Error handling** ([ADR-0003](../adr/0003-message-handler-error-policy.md)):
the handler's whole body is wrapped in catch-log-drop. Everything that
can be wrong with a message — its shape, the frame, the metadata — raises
inside it and is logged with the reason, at `error` (the frame passed
its FECF check before it got here); a key never appears in
the log.

## CCSDS reference

CCSDS 355.0-B-2: 4.2.4.5 (encryption operations on reception).

## Known issues / TODOs

None currently.

## Test coverage

`python/soarr/common/qa_sdls_blocks.py` covers the six single SDLS blocks
together, for TC and TM frames, against frames it builds by hand:
the recovered frame (`test_006`), the other services (`test_007`), the
frame's own counter used (`test_016`), and
truncated or malformed input (`test_011`–`test_015`).
