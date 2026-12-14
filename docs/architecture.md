# Architecture

Pipeline diagrams and block roles for gr-soarr. Domain terms (TC, CLTU, BCH,
SDLS, SPI, IV, etc.) follow their CCSDS definitions. Per-block detail
(message ports, PDU shapes, parameters, edge cases) lives in
[prd/](prd/), one file per block.

**Naming note:** every block below uses its current snake_case name, per
[coding-standards.md](coding-standards.md) ([ADR-0001](adr/0001-block-naming-convention.md)).

## Legend

| Style | Meaning |
|---|---|
| Plain box | Message-passing block (`gr.basic_block`, PDU in/out) — the default shape for this module |
| Box tagged "(stream block)" | The one block with a real `out_sig` (`gr.sync_block`) |
| Box tagged "(stock block)" | Stock GNU Radio block, not part of gr-soarr |
| Dashed connector | Internal primitive path — GRC-exposed for testing, not part of the public pipeline ([ADR-0005](adr/0005-rx-path-canonical-block.md)) |

## TX chain

Confirmed via `python/soarr/tests/qa_tx_chain.py`'s `msg_connect` wiring,
and end to end by the example flowgraphs in
[`examples/`](../examples/) (`tc_loopback_sim.grc` runs TX → RX in
software):

```mermaid
flowchart LR
    dataCreator["data_creator"]
    dbClient["db_client"]
    Injectdb["inject_db"]
    encapsulationHeader["encapsulation_header"]
    sdlsEncryption["sdls_encryption"]
    sdlsAuthentication["sdls_authentication"]
    sdlsHeader["sdls_header"]
    tcPrimaryHeader["tc_primary_header"]
    crcAppend["digital.crc_append (stock block)"]
    lfsrScrambler["lfsr_scrambler"]
    bchEncoder["bch_encoder"]
    cltuFramer["cltu_framer"]
    plopModulator["plop_modulator (stream block)"]
    burstBuilder["cltu_burst_builder"]
    pduToStream["pdu_to_tagged_stream (stock block)"]
    aqusitionIdleSequencer["acquisition_idle_sequencer (stream block)"]

    dataCreator -- "test payload" --> Injectdb
    Injectdb -. "db_call / db_callback (key/SPI lookup)" .-> dbClient
    Injectdb -- out --> encapsulationHeader
    encapsulationHeader --> sdlsEncryption
    sdlsEncryption --> sdlsAuthentication
    sdlsAuthentication --> sdlsHeader
    sdlsHeader --> tcPrimaryHeader
    tcPrimaryHeader --> crcAppend
    crcAppend --> lfsrScrambler
    lfsrScrambler --> bchEncoder
    bchEncoder --> cltuFramer
    cltuFramer -- "PLOP-1 / PLOP-2, switchable" --> plopModulator
    cltuFramer -. "PLOP-1 with a stock modulator" .-> burstBuilder
    burstBuilder --> pduToStream
    cltuFramer -. "continuous carrier (PLOP-2)" .-> aqusitionIdleSequencer
```

`db_client` is a query/response side-channel off `inject_db` (`db_call`/
`db_callback` ports) — not a parallel input into the main chain. Only
`inject_db`'s `out` port feeds `encapsulation_header`. This instance runs
with `role="tx"`: the database assigns the SDLS counter and frame sequence
number, replacing any the payload source set.

Order is encrypt-then-authenticate (`sdls_encryption` before
`sdls_authentication`) — confirmed, not open.

`plop_modulator` is the TX chain's end: it BPSK-modulates the CLTUs
(differential encoding, root-raised-cosine pulse shaping) straight into
the SDR's sample stream, in either CCSDS 231.0-B physical layer
operations procedure, switchable while running:

- **PLOP-1**: each CLTU becomes one burst — acquisition sequence, CLTU,
  idle tail — between `tx_sob`/`tx_eob` tags; nothing is output between
  bursts, so the USRP switches the transmitter off and the TX/RX port is
  free for receiving.
- **PLOP-2**: the carrier stays on with the idle sequence, and a CLTU is
  inserted at the next byte boundary.

Acquisition, idle, and CLTU bits pass through one continuous differential
encoder and pulse filter, so inserting a CLTU or switching mode keeps the
carrier phase-continuous. Idle symbols are generated only as the SDR
consumes samples, so a CLTU waits behind at most one sample buffer
(about 20 ms at 400 kS/s). Verified in `examples/tc_loopback_plop_sim.grc`
through the receiver's DSP chain with noise and a frequency offset:
every frame intact across PLOP-2 → PLOP-1 → PLOP-2 switches, about
30–40 ms of delay beyond the frame's airtime.

Two byte-level alternatives remain for use with GNU Radio's own
modulators:

- **Burst mode (PLOP-1)**: `cltu_burst_builder` prepends the acquisition
  sequence and appends a short idle tail to each CLTU; GNU Radio's
  `pdu_to_tagged_stream` turns each burst into stream items with a
  `packet_len` length tag, which the USRP sink uses to switch the
  transmitter on for exactly that burst. The stream carries nothing
  between bursts, so no buffer fills up ahead of a CLTU: the delay is
  processing time (~12 ms in `tc_loopback_sim.grc`) plus airtime. This
  also allows fast TX/RX switching on one USRP.
- **Continuous carrier (PLOP-2)**: `acquisition_idle_sequencer` is the
  module's only stream block (`gr.sync_block`, `out_sig=[np.uint8]`); it
  streams idle bytes whenever no CLTU is queued. Every stream buffer
  downstream is then full of idle bytes, and a new CLTU waits behind all
  of them — seconds at 10 kbit/s, more on Windows, where GNU Radio rounds
  buffers up to 64 KiB.

Every other block above is `gr.basic_block`, message-passing only.

## RX chain

```mermaid
flowchart LR
    cltuDeframer["cltu_deframer"]
    ccsdsReceiver["ccsds_receiver (internal: BCH-decode, descramble,<br/>TFPH search, frame reassembly, dispatch)"]
    crcCheck["digital.crc_check (stock block)"]
    ccsdsReader["ccsds_reader"]
    InjectdbRx["inject_db (RX instance)"]
    dbClientRx["db_client (RX instance)"]
    sdlsAuthenticationVerify["sdls_authentication_verify"]
    sdlsDecryption["sdls_decryption"]
    encapsulationParser["encapsulation_parser"]

    bchDecoder["bch_decoder"]
    lfsrDescrambler["lfsr_descrambler"]

    cltuDeframer -- stream in --> ccsdsReceiver
    ccsdsReceiver --> crcCheck
    crcCheck --> ccsdsReader
    ccsdsReader -- "debug (its real output port)" --> InjectdbRx
    InjectdbRx -. "db_call / db_callback (key/SPI lookup)" .-> dbClientRx
    InjectdbRx --> sdlsAuthenticationVerify
    sdlsAuthenticationVerify --> sdlsDecryption
    sdlsDecryption --> encapsulationParser

    cltuDeframer -.-> bchDecoder
    bchDecoder -.-> lfsrDescrambler
```

`ccsds_receiver` is the one canonical, documented RX path
([ADR-0005](adr/0005-rx-path-canonical-block.md)) — it imports
`bch_decoder` and `lfsr_descrambler` directly as Python helpers and calls
them internally, alongside frame reassembly and TFPH search logic that
exists nowhere else.

`digital.crc_check` sits between `ccsds_receiver` and `ccsds_reader`,
checking the FECF — the RX-side counterpart to TX's `digital.crc_append`.
It has two output ports, `fail` and `ok`; `tc_frame_decoder` wires only
`ok` to `ccsds_reader`, so a frame that fails the FECF check is dropped
there.

`ccsds_reader`'s output port is named `debug`, but it's actually its real,
only output — not a diagnostic-only tap: it is `tc_frame_decoder`'s
output, which goes on to the RX key lookup.

A second `inject_db`/`db_client` pair sits between `ccsds_reader` and
`sdls_authentication_verify`, mirroring the TX-side key lookup and
fetching the SDLS key material needed for verification and decryption.
It runs with `role="rx"`: the counters read from the received frame are
kept, not replaced by the RX database's.

The dashed `cltu_deframer → bch_decoder → lfsr_descrambler` path (bottom)
is a separate, standalone GRC-wireable chain, exercised only by
`qa_lfsr_receive_chain.py`. It is **not** a substitute RX path — it stops
at the physical/FEC layer and never reaches frame reassembly or TFPH
search. It stays GRC-exposed as an internal primitive, useful for isolating
bugs at exactly that layer.

### SDLS verify-then-decrypt order — confirmed

The order shown above (`sdls_authentication_verify` before
`sdls_decryption`) is required by the crypto construction:
`sdls_authentication_verify`'s CMAC tag is computed over the
still-encrypted bytes; `sdls_decryption`'s AES-CTR transforms those same
bytes. Decrypting first would break tag verification for any real payload.

`sdls_process` wires it this way
(`sdls_authentication_verify.out → sdls_decryption.in`), and
`tc_loopback_sim.grc` delivers every payload byte-identical with
SDLS encryption and authentication on.

### Encapsulation header removed after decryption

TX adds the encapsulation header before `sdls_encryption`, so with
encryption on the header is ciphertext until `sdls_decryption` has run.
`ccsds_reader` therefore parses and strips it only when encryption is
off (`sdls_type` 0 or 2); with encryption (`sdls_type` 1 or 3) it leaves
the header in the data, and `encapsulation_parser` strips it after
decryption. Both paths are covered end to end by
`python/soarr/tests/qa_sdls_rx_chain.py`.

## Hierarchical blocks

The chains above are also available as hierarchical blocks, each a fixed
run of the individual blocks with CCSDS-fixed values built in
([ADR-0007](adr/0007-grc-block-tree-and-labels.md)); the example
flowgraphs are built from them:

| Hierarchical block | Replaces |
|---|---|
| `key_database` | `inject_db` + `db_client` (TX and RX, by role) |
| `sdls_apply` | `sdls_encryption` → `sdls_authentication` → `sdls_header` |
| `tc_frame_encoder` | `tc_primary_header` → `digital.crc_append` → `lfsr_scrambler` → `bch_encoder` → `cltu_framer` |
| `tc_frame_decoder` | `digital.correlate_access_code_tag_bb` → `cltu_deframer` → `ccsds_receiver` → `digital.crc_check` → `ccsds_reader` |
| `sdls_process` | `sdls_authentication_verify` → `sdls_decryption` |

So the TX chain reads `data_creator → key_database → encapsulation_header
→ sdls_apply → tc_frame_encoder → plop_modulator`, and the RX chain
`tc_frame_decoder → key_database → sdls_process → encapsulation_parser`.

## Ground-tooling (not signal chain)

- **`system_tester`** — round-trip verification. Compares original vs.
  received payloads out-of-band, at the end of the pipeline; it does not
  sit inline in either chain and has no per-block error-signal port to
  depend on.
- **`data_creator`** — synthetic payload generator at the start of the
  TX chain: it feeds `inject_db`, which adds the keys and counters from
  `db_client`.

## Known gaps

None currently; open items are tracked as [GitHub issues](https://github.com/aris-space/soarr-groundstation-gnuradio/issues).
