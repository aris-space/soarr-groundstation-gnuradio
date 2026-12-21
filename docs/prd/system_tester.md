# system_tester

## Purpose

Round-trip verification for a loopback test: tracks a packet's original,
transmitted, and received payloads by a common tracking key, computes
bit error rate, message error rate, and lost-packet rate once a packet
completes, and can drive the test by emitting `trigger` messages on
request. See [architecture.md](../architecture.md).

## Pipeline position

Ground-tooling, not signal chain
([architecture.md](../architecture.md)'s own framing): "compares
original vs. received payloads out-of-band, at the end of the pipeline;
it does not sit inline in either chain and has no per-block error-signal
port to depend on." No example flowgraph uses it.

Packets are matched by the SDLS counter, which a payload only gets once it is
split into frames. The reference therefore comes from behind the TX Key
Database, joined again; both sides then carry the counter of the packet's
first frame:

```
key_database (role "tx").out → tc_reassembler → encapsulation_parser → system_tester.original
encapsulation_parser (RX).out → system_tester.received
```

`python/soarr/tests/qa_tc_segmentation_chain.py` wires it this way.
`python/soarr/tests/qa_tx_chain.py`'s `layout` fixture instantiates it
alongside the real TX chain, but not `msg_connect`-wired into that
chain's topology — `test_012_system_tester_tracks_real_tx_chain_output`
feeds it directly: `handle_original` with the raw pre-chain payload,
then `handle_received` with `cltu_framer`'s real captured output
(concatenated across every CLTU chunk `bch_encoder`'s 7-byte block
splitting produces, since `system_tester` tracks one payload per
packet). That test has no RX chain, so it doesn't establish a real
receiving wiring for `original`/`transmitted`/`received`/`trigger` —
only that the tracking machinery itself integrates with the real TX
chain's output shape.

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `start` | input | Any PMT — content is ignored; receipt alone triggers a new tracked packet (subject to `repetitions`/`mode` gating). | `pmt.PMT_NIL` |
| `original` | input | PDU: `(metadata_dict . payload_u8vector)`. Stored as a packet's reference payload if a `sdls_counter` can be extracted (see Behavior); dropped otherwise. | `pmt.cons({sdls: {security_header: {sdls_counter: 3}}}, u8vector(payload))` |
| `transmitted` | input | Same PDU shape as `original`; stored as an alternate reference payload (used only if `original` was never recorded for that packet — see Behavior). | same shape as `original` |
| `received` | input | Same PDU shape as `original`; on receipt, finalizes and scores that packet's tracking entry against whichever reference payload is available. | same shape as `original` |
| `trigger` | output | PDU: `(metadata_dict . PMT_NIL)`, metadata `{packet_id: int, mode: int}`, no payload; `packet_id` is the start's sequential id (0, 1, 2, …), not a `sdls_counter`. | `pmt.cons({packet_id: 0, mode: 0}, pmt.PMT_NIL)` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `repetitions` | int | `100` | Caps how many packets `handle_start` will begin tracking; `<= 0` means no cap. Not validated for type (`int(repetitions)` coerces silently). |
| `mode` | int | `0` | `0`=`WAITING_TRIGGER_MODE` (a new `start` is ignored, incrementing `ignored_starts`, while any tracked packet is still incomplete), `1`=`AUTOMATIC_MODE` (no such gating — `start` always begins a new tracked packet, allowing overlap). Validated in `__init__` (raises `ValueError` if not `0` or `1`). |
| `timeout_s` | float | `1.0` | How long a tracked packet waits for `received` before `_timeout_entry` marks it lost. `<= 0` disables the timer entirely (`_start_timeout_timer` returns `None` without starting one — a packet that never gets a `received` message then simply never completes or counts as lost). |
| `stats_path` | str \| `None` | `"system_tester_stats.json"` | Where `_save_stats` writes a JSON stats snapshot after every packet completes or times out — a relative path by default, resolved against the process's current working directory, not this file's location. `None` (or empty) disables writing entirely (every test in this repo passes `stats_path=None` to avoid the side effect). |

## Behavior / edge cases / current error handling

**Tracking key**: every packet is tracked in `self._entries` keyed by
its `sdls_counter`, which `_extract_sdls_counter` reads from
`meta["sdls"]["security_header"]["sdls_counter"]` (returning `None` if
any level of that path is missing or the final value isn't an integer
PMT, long or uint64). A message without one is dropped; there is no other tracking key.

A `start` message carries no `sdls_counter`, so `handle_start` creates
an *unclaimed* entry, keyed by a sequential start id, in
`self._unclaimed_starts`. `_get_or_create_entry` pairs the two: the
first message of a new packet claims the oldest unclaimed start
(skipping any that already timed out) and re-keys it by its
`sdls_counter`; with no unclaimed start, it creates a new entry. A
packet is new when its `sdls_counter` has no entry yet, or when that
entry is completed and the message is an `original`/`transmitted` —
a Key Database that restarts its counter (`auto_reset_counters`, or a
restarted flowgraph) uses a completed entry's key again for a later packet. A `received` for a completed entry is a
duplicate or late message instead (see below). Timeout timers are bound
to the entry, not its key, so they survive the re-keying.

**`handle_original` and `handle_transmitted` are near-identical**:
extract the payload and `sdls_counter`; if either extraction fails,
log and drop the message entirely (no entry created or updated); on
success, `_get_or_create_entry(sdls_counter, source)` and store the
payload under `entry["original"]`/`entry["transmitted"]` respectively.
`handle_received` follows the same extraction pattern, then additionally
calls `_finalize_entry`, which picks `entry["original"]` if present,
else `entry["transmitted"]`, as the reference payload; if **neither** is
set, the packet counts as lost and is completed (its timer cancelled, so
the timeout doesn't count it lost again). Every packet completes exactly
once — scored, lost without a reference, or timed out — and a `received`
message for an already-completed packet is dropped (logged at `error`)
instead of being counted again.

**`handle_start`'s repetition/mode gating**: a new `start` is ignored
outright (no trigger emitted, no entry created) if `repetitions > 0` and
the cap is already reached, or if `mode == WAITING_TRIGGER_MODE` and any
tracked entry, claimed or not, is still incomplete (counted in
`ignored_starts`). Both checks happen before the start's entry is
created, so ignored starts use up no start id.

**Scoring** (`_finalize_entry`): if the reference and received payloads
differ in length or content, `message_errors` increments once for the
whole packet; `_bit_errors` separately counts every differing bit
across the shared length, plus every set bit in whichever payload is
longer past that point (treating a length mismatch as if the extra
bytes were compared against all-zero). `compared_bits` accumulates
`max(len(reference), len(received)) * 8` per packet, the denominator
`bit_error_rate` is later computed against.

**Concurrency**: `self._lock` (`threading.RLock`) guards every read/write
of `_entries`/`_stats`, since GNU Radio can invoke this block's four
message handlers from different scheduler threads concurrently — a
real, deliberate safety measure, not incidental.

**Error handling**: all four message handlers (`handle_start`,
`handle_original`, `handle_transmitted`, `handle_received`) wrap their
full body in catch-log-drop, matching
[ADR-0003](../adr/0003-message-handler-error-policy.md)'s policy — this
block is not on [coding-standards.md](../coding-standards.md)'s raw-RF
`warn` list, so every log call at a handler's failure point is at
`error`, matching `data_creator`'s own equivalent log calls.

**Docstrings**: the class docstring, `__init__`, all four message
handlers, and every private helper that directly touches a PMT/PDU
(`_extract_payload`, `_extract_sdls_counter`, `_payload_to_pmt`,
`_make_trigger_msg`) have full `Args`/`Returns`/`Raises` or
`Args`/`Publishes`/`Drops when` docstrings per
[ADR-0004](../adr/0004-docstring-and-pmt-shape-convention.md).
`_get_or_create_entry` keeps a one-line summary (it doesn't touch PMT
directly). `_get_stats_snapshot`, `get_stats`, `_save_stats`,
`_print_stats`, `_update_stats`, `_start_timeout_timer`, `_new_entry`,
`_bit_errors`, `_complete_entry`, `_finalize_entry`, and
`_timeout_entry` have no docstring — none of
them touch PMT directly, so ADR-0004 doesn't require one.

**Naming**: file, class, every constructor parameter, every method
name, and the GRC yaml's `label:` field ("System Tester") are all
snake_case/Title Case, matching every other block's convention.
`category: '[Soarr]/Utilities'`, next to `data_creator`: ground tooling
rather than a protocol-layer block.

## CCSDS reference

None — this block is test/ground tooling, not a CCSDS-defined layer.
`sdls_counter` is a metadata field other blocks populate (`db_client` on
TX, the verified frame's counter on RX, per
[sdls_authentication_verify.md](sdls_authentication_verify.md)), used here only as an opaque
tracking key. The TC frame sequence number can't serve as one: it is 0 in
every Type-B frame ([ADR-0009](../adr/0009-no-cop-1.md)).

## Known issues / TODOs

None currently.

## Test coverage

- `python/soarr/utilities/qa_system_tester.py` — 18 test methods: construction and
  default parameter values (`test_instance`); a `start`→`original`→
  `received` flow with matching payloads, each PDU carrying a
  `sdls.security_header.sdls_counter` metadata path, expected to
  report zero errors (`test_001_waiting_mode_triggers_and_matches_payload`);
  the same flow with a deliberately different payload, expected to
  report one message error and a nonzero bit-error count
  (`test_002_payload_difference_counts_as_message_and_bit_error`); a
  `start` followed by a direct `_timeout_entry` call (bypassing
  `received` entirely) confirmed to mark the packet lost
  (`test_003_timeout_marks_packet_lost`); `_save_stats` raising
  `OSError` during `handle_received` confirmed not to propagate past
  the handler (`test_004_save_stats_failure_does_not_crash_handle_received`);
  `message_port_pub` raising `RuntimeError` during `handle_start`
  confirmed not to propagate past the handler
  (`test_005_trigger_publish_failure_does_not_crash_handle_start`); a
  repeated `received` not scored twice (`test_006`); a `received` after
  a timeout not also counted as received (`test_007`); an
  unreferenced `received` counted lost once, not again at its timeout
  (`test_008`); `transmitted` used as the reference only without an
  `original`, and `original` winning when both are present
  (`test_009`); `WAITING_TRIGGER_MODE` ignoring a `start` while a packet
  is in flight (`test_010`); `AUTOMATIC_MODE` accepting overlapping
  `start`s with sequential `packet_id`s (`test_011`); the `repetitions`
  cap stopping further `start`s (`test_012`); `stats_path` writing
  a JSON snapshot, creating its missing parent directory (`test_013`);
  a start paired with its packet whatever `sdls_counter` it starts from
  (`test_014`); packets whose counter starts again each tracked as
  their own packet (`test_015`); a real timeout timer still firing after
  its start was claimed and re-keyed (`test_016`); and a timed-out
  unclaimed start skipped by the next packet (`test_017`).
- `python/soarr/tests/qa_tx_chain.py::test_012_system_tester_tracks_real_tx_chain_output`
  — `handle_original`/`handle_received` called directly against the real
  TX chain's own output (not passthrough shims), confirming a packet
  reaches `received_packets` with `lost_packets` staying `0` (see
  Pipeline position above). The test computes the exact number of
  `cltu_framer` chunks the fixed payload/config should produce and
  asserts the capture matches it exactly, so an async wait that
  returned early fails loudly instead of silently scoring a partial
  capture as a complete packet.
