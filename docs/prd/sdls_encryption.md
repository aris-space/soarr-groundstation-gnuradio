# sdls_encryption

## Purpose

Encrypts a PDU's payload with AES-256-CTR, using a key and per-message
counter supplied in the PDU's metadata. The first of the two SDLS
protection steps applied on TX (encrypt-then-authenticate — see
[architecture.md](../architecture.md)).

## Pipeline position

TX chain, between `encapsulation_header` and `sdls_authentication`:

```
encapsulation_header.out → sdls_encryption.in
sdls_encryption.out → sdls_authentication.in
```

RX counterpart: [sdls_decryption](sdls_decryption.md).

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . payload_u8vector)`. Metadata must include `crypt_key` (symbol hex string or u8vector, 32 bytes) and `sdls_counter` (integer, 0 to 2³²−1) — see Behavior for the exact lookup rules. | `pmt.cons({crypt_key: "00112233...", sdls_counter: 0x1234}, u8vector(plaintext))` |
| `out` | output | PDU: `(metadata_dict . ciphertext_u8vector)`. `crypt_key` is removed from the metadata; `sdls_counter` and everything else pass through unchanged (`sdls_header`, downstream, needs `sdls_counter` to embed it as the wire-level IV). | `pmt.cons({sdls_counter: 0x1234}, u8vector(ciphertext))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `encryption_state` | bool | `True` | `False` makes the block a passthrough after its shape checks — the payload republished on `out` unchanged, no key/counter validation; only `crypt_key` is removed from the metadata (nothing downstream needs it, and it would otherwise reach every later block and sink). Named to mirror `sdls_decryption`'s `decryption_state`. |
| `nonce` | bytes | `b"\x00" * 8` (all-zero) | Fixed for the block's lifetime; the first 8 bytes of the 16-byte AES-CTR counter block, followed by the per-message `sdls_counter` and a block counter. Never transmitted — RX's `sdls_decryption` must be configured with the identical value out-of-band. Validated in `__init__` (`TypeError`/`ValueError` if not exactly 8 bytes). |

## Behavior / edge cases / current error handling

**Shape validation runs first, unconditionally**: `add_encryption`
rejects a non-PDU input, non-dict metadata, or non-u8vector payload
without publishing, regardless of `encryption_state`. Only past those
checks does it look at `encryption_state`.

**`encryption_state=False`**: republishes the already-shape-validated
input payload on `out` unchanged — no key/counter extraction — with
only `crypt_key` removed from the metadata.
**Same order as the RX sibling**: `sdls_decryption.decrypt_message`
also checks shape first, `decryption_state` second.

**`crypt_key` lookup** (`_extract_secret`) — accepts either form:
- a PMT symbol holding a hex string (decoded via `bytes.fromhex`), or
- a u8vector.

Detects an absent key via `pmt.dict_has_key`, checked before the value
is ever fetched — the same pattern `_extract_counter` uses below, and
`sdls_decryption.py`'s own `_validate_and_extract_key` uses too.
Rejected (no publish) if absent, an invalid hex string, an unsupported
PMT type, or not exactly 32 bytes (AES-256 key size).

**`sdls_counter` lookup** — checked in two places, in order:
1. `dict_msg["sdls_counter"]` directly (checked for presence via
   `pmt.dict_has_key`, not by comparing the looked-up value to
   `pmt.PMT_NIL` — the latter would be unable to distinguish "key
   present with a nil value" from "key absent"), or
2. if the top-level key is genuinely absent, the nested path
   `dict_msg["sdls"]["security_header"]["sdls_counter"]`.

Rejected (no publish) if neither is present, the value isn't an integer
PMT, or it's outside 0 to 2³²−1 (the counter is 4 bytes — see
Known Issues for a real inconsistency with how `db_client` produces this
value).

**Encryption**: AES-256-CTR with the counter block
`nonce ‖ sdls_counter ‖ block counter` (8 + 4 + 4 bytes,
`sdls_constants`). The block counter starts at 0 in every message and
counts its 16-byte blocks, so no two messages under one key share
keystream. `crypt_key` is deleted from the outgoing metadata (key
material isn't forwarded downstream); `sdls_counter` and every other
metadata key pass through unmodified.

**Error handling** (compliant with
[coding-standards.md](../coding-standards.md),
[ADR-0003](../adr/0003-message-handler-error-policy.md)): every rejection
above logs at `error` (this TX-side block isn't in the raw-RF `warn`
list). `add_encryption`'s full body — the shape checks, the
`encryption_state=False` passthrough, key/counter extraction,
encryption, and the final publish — is wrapped in one catch-log-drop
(`except Exception`), so an internal failure anywhere in either path
(e.g. a future encryption-library incompatibility, or a publish
failure) is logged and dropped rather than escaping the handler.

**Docstrings** (compliant with
[ADR-0004](../adr/0004-docstring-and-pmt-shape-convention.md)): full
`Args`/`Raises` for `__init__`, `Args`/`Publishes`/`Drops when` for
`add_encryption`, and `Args`/`Returns`/`Raises` for the three PMT-touching
helpers.

## CCSDS reference

CCSDS 355.0-B-1 (Space Data Link Security Protocol) — this block
implements the encryption half of SDLS's Security Header/Trailer
construction. `sdls_counter` is the spec's IV — transmitted in the
Security Header, distinct per frame. `nonce` is a fixed 8-byte value set
once per block instance and never transmitted; RX must share it
out-of-band. Together with a 4-byte block counter they form the
16-byte AES-CTR counter block.

**Simplified:** only AES-256-CTR is supported — no algorithm agility, no
support for SDLS's other permitted cipher suites.

## Known issues / TODOs

- **No (nonce, counter) reuse protection.** This block trusts that
  `sdls_counter` is unique per message for a given key — it has no
  internal state to detect or prevent reuse. Within one run,
  `db_client` never re-serves a counter under a real key: its only
  reset path, `auto_reset_counters`, is refused unless the keys are the
  built-in test keys. Across restarts, `db_client`'s dummy and YAML
  modes don't persist counters; keeping them unique over time is the
  job of the external key database that `db_client` will connect to.
  Reusing a (nonce, counter) pair under AES-CTR with the same key breaks
  confidentiality for both messages involved.
- **Default `nonce` is all-zero** (`b"\x00" * 8`) unless explicitly
  overridden by the caller/GRC flowgraph.

## Test coverage

- `python/soarr/common/qa_sdls_encryption.py` — 16 test methods (`test_instance`
  + `test_001`–`test_015`): `encryption_state=False` passthrough, AES-CTR
  encryption correctness with `crypt_key` removal verified against an
  independently computed expected ciphertext, invalid key length /
  counter overflow / missing key / missing counter / non-dict metadata /
  non-u8vector payload all rejected with no publish, constructor `nonce`
  type/length validation, counter value changing ciphertext between two
  messages with the same key, a full
  encrypt-then-decrypt-with-PyCryptodome-directly round trip, two
  mock-forced internal-failure tests proving both publish paths are
  caught and dropped rather than raised through the real handler
  (`test_013` for the encrypted path, mirroring `encapsulation_header`'s
  `test_020`; `test_014` for the `encryption_state=False` passthrough
  path specifically), and a non-PDU input rejected even with
  `encryption_state=False`, proving shape validation runs regardless of
  the flag (`test_015`).
- `python/soarr/common/qa_sdls_encryption_round_trip.py` — 8 test methods pairing this block
  with its RX counterpart `sdls_decryption`: round trip, wrong key, wrong
  counter, and nonce-mismatch all changing the recovered plaintext as
  expected; missing key preventing decryption; multiple sequential
  messages; both blocks disabled as a combined passthrough.
- `python/soarr/tests/qa_tx_chain.py::test_006_sdls_encryption_real_handler` —
  same pattern as `encapsulation_header`'s `test_008`: builds a **fresh,
  standalone** instance and calls `add_encryption` directly, proving real
  encryption logic and metadata handling (`crypt_key` removed,
  `sdls_counter`/`frame_id` preserved) but not the `msg_connect` wiring.
  `test_002_end_to_end_message_routing` covers the wiring separately, with
  this block's handler shimmed out — same split as documented in
  `encapsulation_header`'s PRD.
- `python/soarr/tests/qa_tx_chain.py::test_013_real_chain_reads_nested_metadata`
  — runs one `data_creator` PDU through the real, wired `inject_db`/
  `db_client` and SDLS/TC handlers, so this block receives metadata in
  the nested shape the pipeline actually produces, and checks that its
  nested `sdls_counter` reaches the wire correctly (the frame decrypts with it).
