# sdls_encryption

## Purpose

Encrypts a transfer frame's data field with AES-256-CTR, the first step of
[sdls_apply](sdls_apply.md), which also describes the secured frame. GRC
label **SDLS Encryption**.

## Pipeline position

```
tc_primary_header.out (TC) or key_database.out (TM) → sdls_encryption.in
sdls_encryption.out → sdls_header.in
```

RX counterpart: [sdls_decryption](sdls_decryption.md).

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . u8vector)`, a transfer frame without FECF; metadata with `sdls_service` (symbol) and, to encrypt, `crypt_key` (symbol of hex digits or u8vector, 32 bytes) and `sdls_counter` (long or uint64, 0 to 2³²−1), the counter at the top level or under `sdls.security_header`. | `pmt.cons({sdls_service: authenticated_encryption, crypt_key: "0011…", sdls_counter: 7}, u8vector(header ‖ data))` |
| `out` | output | The frame with its data encrypted; `crypt_key` is removed from the metadata. | `pmt.cons({sdls_service: authenticated_encryption, sdls_counter: 7}, u8vector(header ‖ ciphertext))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `nonce` | bytes | 8 zero bytes | The fixed start of the AES counter block. Never transmitted: the other end needs the same value. Wrong type or length raises `TypeError`/`ValueError`. GRC takes it as the integer `nonce_hex`. |
| `frame_type` | str | `"tc"` | `"tc"` or `"tm"`: where the frame's own headers end (see [sdls_apply.md](sdls_apply.md)). Anything else raises `ValueError`. |

## Behavior / edge cases / current error handling

Only a frame with the service `authenticated_encryption` is encrypted. The
others pass through unchanged but for `crypt_key` in the metadata.

**Counter block**: `nonce (8) ‖ sdls_counter (4) ‖ block counter (4)`,
defined in `sdls_constants`. The block counter starts at 0 in every message
and counts its 16-byte blocks, so no two messages under one key share
keystream.

**Error handling** ([ADR-0003](../adr/0003-message-handler-error-policy.md)):
the handler's whole body is wrapped in catch-log-drop. Everything that
can be wrong with a message — its shape, the frame, the metadata — raises
inside it and is logged with the reason, at `error` (a TX block, not exposed to
raw RF data); a key never appears in
the log.

## CCSDS reference

CCSDS 355.0-B-2: 4.2.3.3 (encryption operations). The standard leaves the
counter block's layout to the mission.

## Known issues / TODOs

- **No protection against a repeated counter.** The block trusts that
  `sdls_counter` never repeats under one key: a repeated one reuses the
  keystream and breaks confidentiality. `db_client` refuses to repeat one
  while it runs, but doesn't keep counters across restarts; that is the
  mission control database's job.
- **The default nonce is all zeros** in both directions. With one key per
  security association this is safe.

## Test coverage

`python/soarr/common/qa_sdls_blocks.py` covers the six single SDLS blocks
together, for TC and TM frames, against frames it builds by hand:
this block's output (`test_001`), no shared keystream between messages
(`test_003`), pass-through (`test_002`), and malformed frames, keys,
counters and settings (`test_011`, `test_013`–`test_015`).
