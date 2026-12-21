# tc_primary_header

## Purpose

Builds and prepends the CCSDS 232.0-B-4 TC Transfer Frame Primary Header
(TFPH, 5 bytes) to a PDU's payload. With SDLS the security fields are
added to the finished frame after it, then the FECF — see
[architecture.md](../architecture.md).

## Pipeline position

TX chain, between the Key Database and `sdls_apply`:

```
tc_segmenter.out → key_database (role "tx") → tc_primary_header.in
tc_primary_header.out → sdls_apply.in (without SDLS: digital.crc_append.in, stock block)
```

`sdls_apply` raises `frame_length` by what it adds. `crc_append` appends the
CCSDS FECF (2 bytes) *after* this block, based
on `frame_length` in the header this block builds — this block must
account for those 2 bytes in `frame_length` without adding them itself
(see `is_crc_used` below).

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . payload_u8vector)`. Every key is optional: `scid`/`vcid` (checked at the top level first, falling back to `telecommand.tc_header` only if absent) and `frame_length` (top level only). | `pmt.cons({scid: 0x155, vcid: 4}, u8vector(payload))` |
| `out` | output | PDU: `(metadata_dict . header‖payload_u8vector)`. `frame_length` removed from metadata; `scid`/`vcid` kept (used by later blocks) and written into the metadata if defaulted. | `pmt.cons({scid: 0x155, vcid: 0x12}, u8vector([...5-byte header, ...payload]))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `scid` | int | `0` | Used when metadata provides no `scid`. Validated in `__init__` against the field's 10-bit width (`0–0x3FF`), matching the GRC yaml's `asserts`. |
| `vcid` | int | `0` | Used when metadata provides no `vcid`. Validated in `__init__` against the field's 6-bit width (`0–0x3F`), matching the GRC yaml's `asserts`. |
| `is_crc_used` | bool | `True` | If `True`, `frame_length` accounts for a 2-byte FECF appended *downstream* by `digital.crc_append` — this block never appends it itself. |

## Behavior / edge cases / current error handling

**Type-B frames only** ([ADR-0009](../adr/0009-no-cop-1.md)) — every frame has Bypass Flag 1, Control Command
Flag 0 (Type-BD) and frame sequence number 0, whatever the metadata says.
SOARR uses no COP: nothing on board checks a frame sequence and nothing
sends a lost frame again, so the link gives no delivery guarantee, and
resending a command is up to the application. A frame sent twice is
therefore bit-identical.

**Field lookup** — `scid` and `vcid` each check
`dict_msg[key]` first (via a shared `_lookup_with_fallback` helper),
falling back to `telecommand.tc_header[key]` only if the top-level key is
absent, defaulting to the constructor's value if neither is present; the
default is written back into the outgoing metadata for downstream blocks
to use.

`frame_length`: if present in metadata, used directly (dropped, logged,
if present but not convertible to an integer); if absent, computed as
`payload_length + 5 (header) - 1 (frame_length counts from byte 6) + 2
(if is_crc_used)`.

Every one of `scid`/`vcid`/`frame_length` is then
explicitly validated against its field's bit width (dropped, logged, if
out of range) — **not** silently masked/truncated at pack time. This
matters for values that can come from caller-supplied metadata, not just
the (already constructor-validated) `scid`/`vcid` defaults: without this
check, a payload large enough to push the computed `frame_length` past
1023 (10 bits) would wrap silently via bitmasking into a different,
wrong, unlogged value instead of being rejected.

**Error handling** (compliant with
[coding-standards.md](../coding-standards.md),
[ADR-0003](../adr/0003-message-handler-error-policy.md)): every rejection
logs at `error` (this TX-side block isn't in the raw-RF `warn` list).
Field extraction (`_try_get_int`) logs at `error` when a value is
*present but not convertible*, for every field this block reads
(`scid`/`vcid`/`frame_length`).
The full body past the three input-shape checks — field extraction,
validation, header packing, and the publish call — is wrapped in
catch-log-drop.

**Docstrings** (compliant with
[ADR-0004](../adr/0004-docstring-and-pmt-shape-convention.md)): full
`Args`/`Returns` for the extraction helpers, `Args`/`Raises` for
`__init__`, `Args`/`Publishes`/`Drops when` for `build_header`. The class
docstring has real content, not `gr_modtool`'s unfilled placeholder.

## CCSDS reference

CCSDS 232.0-B-4 (TC Space Data Link Protocol) — this block builds the
TFPH: `tfvn (2 bits) ‖ bypass (1) ‖ control (1) ‖ reserved (2) ‖ scid (10)
‖ vcid (6) ‖ frame_length (10) ‖ frame_sequence_number (8)` = 40 bits / 5
bytes. 4.1.2.3 defines the Type-BD flags; 4.1.2.8 note 3 sets the sequence
number of Type-B frames to zero; 2.2.2.3 states that Type-B service has no
retransmission and expects a higher layer to provide it.

## Known issues / TODOs

None currently.

## Test coverage

- `python/soarr/tc/qa_tc_primary_header.py` — 10 test methods (`test_instance`
  + `test_001`–`test_009`): construction with CRC disabled,
  every frame Type-BD with sequence number 0 even if the metadata asks for
  something else (`test_002`), constructor defaults used when
  `scid`/`vcid` are absent from metadata, PDU-provided fields taking
  priority over defaults (checked against every header field, including
  `frame_length`'s CRC-inclusive computation), `frame_length` excluding
  the CRC bytes when `is_crc_used=False`, `scid`/`vcid` out-of-range
  values rejected at construction, an unconvertible `frame_length`
  dropped cleanly instead of crashing on `None & mask`, a mock-forced
  internal build failure proven to be caught and dropped rather than
  raised through the real handler, and an oversized computed
  `frame_length` (past the 10-bit field's range) proven to be dropped
  rather than silently wrapped via bitmasking into a wrong value.
- `python/soarr/tests/qa_tx_chain.py::test_004_tc_primary_header_real_handler`
  — same pattern as the other TX blocks' "real handler" tests: builds a
  **fresh, standalone** instance and calls `build_header` directly,
  proving real header-building logic but not the `msg_connect` wiring
  (covered separately by `test_002_end_to_end_message_routing`, with this
  block's handler shimmed out).
- `python/soarr/tests/qa_tx_chain.py::test_013_real_chain_reads_nested_metadata`
  — runs one `data_creator` PDU through the real, wired `inject_db`/
  `db_client` and SDLS/TC handlers, so this block receives metadata in
  the nested shape the pipeline actually produces, and checks that its
  nested `scid` and `vcid` reach the wire correctly.
- `python/soarr/tests/qa_tx_chain.py::test_014_frame_length_matches_real_crc_append_output`
  — on the same real-chain frame, checks that `frame_length` equals the
  frame's total length minus one, with the real `digital.crc_append`'s
  FECF included, and that those last 2 bytes are a valid CRC-16/CCITT.
