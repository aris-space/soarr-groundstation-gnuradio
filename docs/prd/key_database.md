# key_database

## Purpose

The key injector and key store as one hierarchical block: `inject_db`
and `db_client`, with the `db_call`/`db_callback` query loop between them
wired inside. Each PDU on `in` comes out on `out` with its entry's SDLS
service, keys and counter merged into the metadata. GRC label **Key Database**,
category `[Soarr]/Common/Key Database` (TM will use the same keys). See
[ADR-0007](../adr/0007-grc-block-tree-and-labels.md) for the hierarchical
block rule.

## Pipeline position

One instance per chain, in place of the `inject_db` + `db_client` pair:

```
TX: tc_segmenter.out (TC) or tm_frame_encoder.out (TM) → key_database (role "tx").in
    key_database.out → tc_frame_encoder.in (TC) or sdls_apply.in (TM)
RX: sdls_header_parser.out (in tc_frame_decoder on TC) → key_database (role "rx").in
    key_database.out → sdls_process.in
```

The two blocks stay in the tree for setups the minimal parameter set
below doesn't cover (e.g. custom dummy keys, or a separately placed store).

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU as `inject_db` takes it: metadata with `scid`/`spi`, top level or nested (see [inject_db.md](inject_db.md)). | `pmt.cons({telecommand: {tc_header: {scid: 341, …}}, sdls: {security_header: {spi: 1}}}, u8vector(payload))` |
| `out` | output | The same PDU with the entry's `sdls_service`, `crypt_key`/`auth_key` (`PMT_NIL` if the service doesn't use them) and `vcid` merged in, the VCID also as `sa_vcid` for the SDLS blocks' channel check, and on TX the store's SDLS counter, unless the service is `none`. | `pmt.cons({…, sdls_service: authenticated_encryption, crypt_key: "0011…", auth_key: "FFEE…"}, u8vector(payload))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `role` | str | `"tx"` | `"tx"` or `"rx"`, passed to `inject_db` (who owns the SDLS counter; RX lookups don't count, see [db_client.md](db_client.md)). Anything else raises `ValueError`. |
| `db_type` | int | `0` | `0` = dummy entry with the built-in test keys, `1` = YAML file. The remote database (`db_client` type `2`) isn't implemented and isn't offered; any other value raises `ValueError`. |
| `yaml_path` | str | `""` | The YAML file for `db_type=1` (see `examples/db_client_example.yaml`). |
| `auto_reset_counters` | bool | `False` | Dummy entry only: restart the SDLS counter after its maximum, for long test runs. `db_client` refuses it with anything but the test keys. |
| `scid`, `spi`, `vcid` | int | `0x155`, `4`, `4` | The dummy entry's SCID, SPI and VCID: by default the TC session of the SOARR link, where SPI and VCID are equal. SPI 1 is the beacon's, on VCID 1. |
| `service` | str | `"authenticated_encryption"` | The dummy entry's SDLS service: that, `"authentication"` or `"none"` (see [sdls_apply.md](sdls_apply.md)). Anything else raises `ValueError`. In a YAML file every entry has its own. |

Everything else keeps `db_client`'s default: the test keys, the counter
starting at `0`, active key states, `forward_body`, and the unused remote
IP/port. Real keys come from a YAML file, not from block parameters.

## Behavior / edge cases / current error handling

The block adds no handler of its own, only the wiring; every lookup,
merge and drop rule is `inject_db`'s and `db_client`'s (see
[inject_db.md](inject_db.md), [db_client.md](db_client.md)). Because
`inject_db` tags each query with its role, an RX instance never uses up
the store's SDLS counter. The inner blocks are reachable as `injector`
and `store`.

## CCSDS reference

None directly — key and counter management supporting CCSDS 355.0-B-2
SDLS (the SPI selects the security association, the counter is the
transmitted IV).

## Known issues / TODOs

None currently.

## Test coverage

- `python/soarr/common/qa_key_database.py` — 5 test methods (`test_001`–`test_005`),
  each feeding the block's own `in` port in a running flowgraph: TX
  merging the dummy entry's test key with the store's counter advancing
  `0, 1` across two messages, so the loop works inside (`test_001`), RX
  keeping the frame's counter (`test_002`), the YAML database serving the
  example file's `SA_UL_BACKUP` entry with its starting counter
  (`test_003`), an unimplemented `db_type`, invalid role or service raising
  (`test_004`), and each entry's service, with no counter for `none` and the
  example beacon authenticated
  (`test_005`).
