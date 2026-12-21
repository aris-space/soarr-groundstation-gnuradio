# docs/ — documentation index

This folder holds gr-soarr's process/reference documentation: architecture,
development setup, and the decision records and PRDs that back them.

## Docs, in onboarding order

1. [architecture.md](architecture.md) — pipeline diagrams, block roles, open questions
2. [development.md](development.md) — build/install/test setup, dev tooling
3. [coding-standards.md](coding-standards.md) — naming, error handling,
   docstring/PMT-shape, and commit message rules for writing code here
4. `adr/` — accepted decision records:
   - [0001 — Block naming convention](adr/0001-block-naming-convention.md)
   - [0002 — Flatten repo structure](adr/0002-flatten-repo-structure.md)
   - [0003 — Message-handler error policy](adr/0003-message-handler-error-policy.md)
   - [0004 — Docstring and PMT shape convention](adr/0004-docstring-and-pmt-shape-convention.md)
   - [0005 — RX path canonical block](adr/0005-rx-path-canonical-block.md)
   - [0006 — Rename gr-sage to gr-soarr](adr/0006-rename-sage-to-soarr.md)
   - [0007 — GRC block tree, labels, and hierarchical blocks](adr/0007-grc-block-tree-and-labels.md)
   - [0008 — Python folders follow the GRC tree](adr/0008-python-folders-follow-the-grc-tree.md)
   - [0009 — No COP-1 on the TC link](adr/0009-no-cop-1.md)
   - [0010 — SDLS on whole frames, service per SPI](adr/0010-sdls-on-whole-frames.md)
5. `prd/` — one requirements doc per block (36 total, written in
   signal-flow order):
   - [encapsulation_header](prd/encapsulation_header.md)
   - [sdls_encryption](prd/sdls_encryption.md)
   - [sdls_authentication](prd/sdls_authentication.md)
   - [sdls_header](prd/sdls_header.md)
   - [sdls_apply](prd/sdls_apply.md) (hierarchical: the three SDLS steps above)
   - [tc_segmenter](prd/tc_segmenter.md)
   - [tc_primary_header](prd/tc_primary_header.md)
   - [lfsr_scrambler](prd/lfsr_scrambler.md)
   - [bch_encoder](prd/bch_encoder.md)
   - [cltu_framer](prd/cltu_framer.md)
   - [tc_frame_encoder](prd/tc_frame_encoder.md) (hierarchical: tc_primary_header through cltu_framer, SDLS included)
   - [plop_modulator](prd/plop_modulator.md)
   - [cltu_burst_builder](prd/cltu_burst_builder.md)
   - [acquisition_idle_sequencer](prd/acquisition_idle_sequencer.md)
   - [inject_db](prd/inject_db.md)
   - [db_client](prd/db_client.md)
   - [key_database](prd/key_database.md) (hierarchical: inject_db + db_client)
   - [data_creator](prd/data_creator.md)
   - [cltu_deframer](prd/cltu_deframer.md)
   - [bch_decoder](prd/bch_decoder.md)
   - [lfsr_descrambler](prd/lfsr_descrambler.md)
   - [ccsds_receiver](prd/ccsds_receiver.md)
   - [ccsds_reader](prd/ccsds_reader.md)
   - [tc_reassembler](prd/tc_reassembler.md)
   - [tc_frame_decoder](prd/tc_frame_decoder.md) (hierarchical: correlator through sdls_header_parser)
   - [sdls_header_parser](prd/sdls_header_parser.md)
   - [sdls_authentication_verify](prd/sdls_authentication_verify.md)
   - [sdls_decryption](prd/sdls_decryption.md)
   - [sdls_process](prd/sdls_process.md) (hierarchical: the two SDLS steps above)
   - [encapsulation_parser](prd/encapsulation_parser.md)
   - [system_tester](prd/system_tester.md)
   - [tm_frame_encoder](prd/tm_frame_encoder.md) (TM)
   - [tm_randomizer](prd/tm_randomizer.md) (TM)
   - [tm_cadu_framer](prd/tm_cadu_framer.md) (TM)
   - [tm_convolutional_encoder](prd/tm_convolutional_encoder.md) (TM)
   - [tm_frame_decoder](prd/tm_frame_decoder.md) (TM)

Open bugs, design questions, and test-coverage gaps are tracked as
[GitHub issues](https://github.com/aris-space/soarr-groundstation-gnuradio/issues).

## Folder map

```
docs/
├── README.md            this file
├── architecture.md
├── development.md
├── coding-standards.md
├── adr/                 ten accepted ADRs
├── prd/                 one per block, 36 total
├── doxygen/             gr_modtool Doxygen setup (C++ API docs)
├── CMakeLists.txt       builds doxygen/ when ENABLE_DOXYGEN is on
└── README.soarr         gr_modtool-generated module readme
```

## Doc conventions

- ADRs are short: a title plus 1-3 sentences on the decision and why —
  the *why*, not the current rule. No template file; the format itself is
  small enough not to need one.
- The actual, current rules (naming, error handling, docstrings) live in
  [coding-standards.md](coding-standards.md), not in the ADRs — ADRs link
  to it rather than duplicating it, so there's one place to update when a
  rule changes.
- Block naming (in coding-standards.md, decided by
  [ADR-0001](adr/0001-block-naming-convention.md)) is snake_case: every
  block's file, class, and GRC block-id match. The docstring/PMT-shape
  convention (ADR-0004) and message-handler error handling (ADR-0003)
  apply to every block as well.
- PRDs carry no status marker (no "Draft"/"Reviewed" field): a PRD is
  reviewed before it is committed, so the committed version is the
  reviewed one.
- A PRD describes the block it documents **only from its current
  state** — not the editorial process that produced the doc, and not a
  prior, superseded version of anything it documents. Git history already
  preserves how and why a change happened; a PRD's job is to be an
  accurate snapshot of what exists now, not a diary of how it got there.
  A historical mapping (e.g. old-to-new naming) belongs in a doc whose
  purpose is to be that record — see
  [coding-standards.md](coding-standards.md)'s block-level rename table
  for the one place that applies here — not repeated ad hoc in PRD prose.
