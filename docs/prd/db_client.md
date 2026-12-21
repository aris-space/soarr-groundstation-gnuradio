# db_client

## Purpose

Looks up the SDLS service, the keys and the per-frame SDLS counter by SCID/SPI
and returns them via a `db_call`/`db_callback` request/response pair, in one
of three modes: an in-memory dummy entry (`type=0`), a local YAML file
(`type=1`), or a remote database (`type=2`, unimplemented stub that
falls back to the dummy entry). Ground-tooling sitting on `inject_db`'s
side-channel — never touches the wire directly. See
[architecture.md](../architecture.md).

## Pipeline position

Side-channel off `inject_db` (both the TX and RX instances):

```
inject_db.db_call → db_client.db_call
db_client.db_callback → inject_db.db_callback
```

Confirmed via `python/soarr/tests/qa_tx_chain.py`'s `msg_connect` wiring
(TX instance); the RX instance's wiring is documented in
[architecture.md](../architecture.md) only.

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `db_call` | input | PDU: `(metadata_dict . payload_u8vector_or_PMT_NIL)`. Metadata must include `scid`/`spi` (int), each checked at the top level first, falling back to `telecommand.tc_header.scid`/`sdls.security_header.spi` (see Behavior). Optional `db_role` (symbol): `"rx"` marks an RX lookup, which doesn't count (see Behavior); `inject_db` always sets it. | `pmt.cons({scid: 0x155, spi: 1}, u8vector(payload))` |
| `db_callback` | output | PDU: `(metadata_dict . payload_or_PMT_NIL)`. Metadata carries the looked-up `scid`/`spi` (echoed from the query), plus `vcid` (also as `sa_vcid`, which the SDLS blocks check the frame's VCID against), `sdls_service` (symbol), `crypt_key`/`auth_key` (`PMT_NIL` if not used or inactive) and, for a TX lookup with a counter, `sdls_counter` (looked up), plus the query's `db_request_id` if it has one — `inject_db` uses it to pair the response with its request. Payload is the query's own payload if `forward_body=True` and it's a u8vector; otherwise `PMT_NIL`. | `pmt.cons({vcid: 0x12, sdls_service: authenticated_encryption, crypt_key: "...", ...}, u8vector(payload))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `type` | int | `0` | `0`=dummy (in-memory, configurable via the parameters below), `1`=local YAML file, `2`=remote DB (unimplemented stub — falls back to dummy, logged at `error`). An unrecognized value also falls back to dummy, logged at `error`. |
| `ip`, `port` | str, int | `"127.0.0.1"`, `80` | Reserved for `type=2`'s remote DB mode; unused since that mode isn't implemented. |
| `yaml_path` | str | `""` | Path to the YAML file for `type=1`. Missing file, missing PyYAML, a parse failure, a non-mapping root, or zero valid entries all fall back to dummy (logged at `error`). |
| `forward_body` | bool | `True` | If `True` and the query's payload is a u8vector, echoes it back on `db_callback`; otherwise the response payload is `PMT_NIL`. Currently has no real effect on `inject_db`, the only consumer in this repo — it always uses its own independently-tracked pending payload instead (see Behavior). Kept for a future consumer that might not track its own pending payload. |
| `auto_reset_counters` | bool | `False` | `type=0` only: if `True`, `sdls_counter` resets to `0` after its max value is served instead of the entry being refused — reusing AES-CTR counters, for long test runs. Only allowed with the built-in test keys (`TEST_CRYPT_KEY`/`TEST_AUTH_KEY`, the `crypt_key`/`auth_key` defaults); with any other key the constructor raises `ValueError`. |
| `scid`, `spi`, `vcid`, `crypt_key`, `auth_key`, `sdls_counter` | — | see code | The dummy (`type=0`) entry's fields, each independently configurable. |
| `key_state_enc`, `key_state_auth` | str | `"active"` | The dummy entry's key states: `"active"` or `"inactive"`, in any case (see Behavior); anything else raises `ValueError`. GRC offers them as a dropdown. |
| `service` | str | `"authenticated_encryption"` | The dummy entry's SDLS service (see Behavior), in any case; anything else raises `ValueError`. GRC offers it as a dropdown. |

## Behavior / edge cases / current error handling

**Service**: every entry says what SDLS does to the frames of its SPI
(`service` in a YAML file): `authenticated_encryption`, `authentication`,
or `none`, the SPI alone without protection, which SOARR doesn't use
([sdls_apply.md](sdls_apply.md) has the table). The SDLS blocks on both
sides follow it. Only the keys the service uses are handed out, and an entry
with `none` has no counter. Left out of a YAML file it is
`authenticated_encryption`; any other value, an empty field included, makes
the entry invalid, so it is not loaded (logged at `error`) rather than sent
unprotected.

**Key states**: every entry has a state for its encryption key (`enc`)
and its authentication key (`auth`), `"active"` or `"inactive"`. Only an
active key is handed out; an inactive one is answered as `PMT_NIL`
(logged at `info`), which `inject_db` passes on and the SDLS step that
needs the key — encryption or MAC, on TX or RX — refuses, dropping the
frame. The other key of the entry, and the counter, are served as
usual. In a YAML file `key_state` holds `enc` and `auth`; either left out
is active, and any other value makes the entry invalid, so it is not
loaded (logged at `error`).

**Lookup key resolution** (`_resolve_scid_spi`):
`scid` and `spi` are each resolved *independently* — top
level first, falling back to `telecommand.tc_header.scid`/
`sdls.security_header.spi` only for that specific key if it's absent at
the top level, matching `inject_db._resolve_key`'s established per-key
independence. `scid`/`spi` are always present in the query's own
metadata by the time it reaches this block (`inject_db.send_db_call`
requires both before it will even query `db_client`), so this block
doesn't originate them — it looks up an entry using them, then echoes
them straight back on `db_callback`. Since `inject_db`'s merge only
fires for keys genuinely absent from its pending metadata, and pending
already has `scid`/`spi`, this block's echoed values are normally
*discarded* by that merge, not nested — a different relationship to
`inject_db`'s merge logic than `vcid`/`sdls_counter`
(which `db_client` genuinely does originate fresh, and which do end up
nested, per `inject_db.py`'s PRD). In `inject_db`'s TX role the
counter is always taken from this block, even when the query already
carried one; in its RX role the frame's counter wins.

**Counter model**: each dummy/YAML entry is a persistent, mutable dict
stored in `self._db` — `sdls_counter` is served, then
incremented in place (`entry["sdls_counter"] = ...`), so it
genuinely persists and monotonically increases across calls for the
lifetime of the block instance (not reset per-call). It is
modeled as **32-bit** (`SDLS_COUNTER_MAX = 0xFFFFFFFF`) — it is transmitted
as the 4-byte IV in `sdls_header`'s Security Header, and every SDLS block
accepts exactly 0 to 2³²−1. A stored counter outside its range is
rejected per request (logged at `error`, no publish).

**Counter overflow**: the counter is incremented *after* publishing the
current (pre-increment) value, so the query that reaches its max
still gets a valid response — only the *next* query at that SCID/SPI is
affected. `_checked_increment` raises `OverflowError` at the max; with
`type=0 and auto_reset_counters` the counter resets to `0` (test keys
only — see Parameters), otherwise the entry is marked exhausted.

**`sdls_counter` exhaustion**: without auto-reset, an `sdls_counter`
overflow marks the entry `sdls_counter_exhausted`, and every later query
for that SCID/SPI is refused (logged at `error`, no publish) instead of
re-serving the max value — re-serving it would reuse a (key, counter)
pair, which breaks AES-CTR confidentiality. Other entries are unaffected.
The entry stays refused until the block is restarted with a new key.

**RX lookups don't count**: a query with `db_role` `"rx"` (from
`inject_db(role="rx")`) is served without a counter, doesn't advance it and
is answered even for an exhausted entry. RX reads its counter from the
received frame and needs only the keys from the database; counting its
lookups would one day exhaust the RX database. Any
other (or missing) `db_role` counts as a TX lookup.

**`forward_body=False` (or a non-u8vector query payload)**: the
`db_callback` response's payload becomes `PMT_NIL`. This is harmless in
the real pipeline: `inject_db.send_msg_out` (see
[inject_db.md](inject_db.md)) always substitutes its own independently-
stored pending payload whenever a `send_db_call` preceded the callback —
the callback's own payload, echoed or not, is never actually used in
that case. `send_msg_out` only requires the callback's own payload to be
a u8vector when there's no pending request to fall back on.

**Error handling** (compliant with
[coding-standards.md](../coding-standards.md),
[ADR-0003](../adr/0003-message-handler-error-policy.md)): `make_db_call`'s
full body — the pair/dict shape checks, the counter-validation/increment
steps' own more specific inner `try`/`except` blocks (preserved as-is,
since they encode real business logic — whether to auto-reset a
maxed-out counter — not just generic error handling), and the final
`db_callback` publish — is wrapped in catch-log-drop (`except
Exception`). All logged at `error` (this block is not on the raw-RF
`warn` list),
including `_init_database`'s two construction-time fallback logs
(`type=2`/unrecognized `type`), now consistent with `_load_yaml_db`'s
own fallback logs, which already used `error` for the same category of
event.

**Docstrings** (compliant with
[ADR-0004](../adr/0004-docstring-and-pmt-shape-convention.md)): full
`Args`/`Raises` for `__init__`, `Args`/`Publishes`/`Drops when` for
`make_db_call`, `Args`/`Returns`/`Raises` for every PMT-touching private
helper.

**Naming**: file, class, GRC block-id, every constructor parameter, and
the handler method name are already snake_case.

## CCSDS reference

None — this block is pure key/counter lookup, not a CCSDS-defined layer.

## Test coverage

- `python/soarr/common/qa_db_client.py` — 29 test methods (`test_instance`
  and `test_001`–`test_030`, without 017 and 023): a dummy-mode lookup returning every expected
  field and incrementing the counter across two calls, a missing
  `scid`/`spi` and an unknown `scid`/`spi` each emitting nothing, YAML
  mode loading a flat-layout entry and using it (`test_004`), an
  `sdls_counter` already at max being served once, then refused
  (`auto_reset_counters` off, `test_005`), configurable dummy SCID/SPI/VCID,
  configurable dummy keys, configurable dummy initial counter,
  dummy key states accepted as `active`/`inactive` in any case and
  anything else raising (`test_009`), every dummy parameter combined in
  one test, `forward_body=True` preserving a u8vector payload,
  `forward_body=False` producing a `PMT_NIL` payload (this file only
  proves that behavior, not `inject_db`'s reaction to it — see
  [inject_db.md](inject_db.md) for that),
  `auto_reset_counters` on/off at the max counter value, a non-pair input
  dropped cleanly instead of crashing the handler (`test_015`), `scid`
  and `spi` resolved independently — a valid top-level `scid` surviving
  even when top-level `spi` is absent and a differing nested `scid`
  exists (`test_016`), the nested-by-SCID YAML layout — distinct from
  `test_004`'s flat layout, with no explicit `SCID`/`SPI` field on the
  inner entries (`test_018`), and a mock-forced publish failure proven to
  be caught and dropped rather than raised through the real handler
  (`test_019`), a stored `sdls_counter` above 32 bits refused
  (`test_020`), an exhausted entry refused while another entry keeps
  being served (`test_021`), `db_request_id` echoed back when the
  query carries one and absent otherwise (`test_022`),
  `auto_reset_counters` refused with a non-test `crypt_key` or
  `auth_key` (`test_024`), custom keys accepted with it off
  (`test_025`), and an RX lookup served without counting, even for an
  exhausted entry (`test_026`), an inactive encryption and/or
  authentication key answered as `PMT_NIL` while the other key is
  served (`test_027`), and YAML key states: left out meaning active, an
  inactive one not handed out, an unknown one keeping its entry from
  loading (`test_028`). The YAML lookup in `test_004` also checks its
  inactive authentication key comes back as `PMT_NIL`. Every service with
  its keys and counter (`test_029`), and YAML services: left out meaning
  full protection, an unknown or empty one keeping its entry from loading
  (`test_030`).
