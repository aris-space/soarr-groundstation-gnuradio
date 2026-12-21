# tc_segmenter

## Purpose

Splits a packet into the data fields of TC transfer frames, each starting
with a Segment Header (CCSDS 232.0-B-4), so that no frame exceeds the
link's maximum length. GRC label **TC Segmenter**, category `[Soarr]/TC
(Telecommand)/Frame`.

## Pipeline position

```
encapsulation_header.out → tc_segmenter.in
tc_segmenter.out → key_database (role "tx") → tc_frame_encoder
```

It comes before the Key Database because every frame needs an SDLS counter
of its own. RX counterpart: [tc_reassembler](tc_reassembler.md).

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . u8vector)`, one packet. | `pmt.cons({sdls: {security_header: {spi: 4}}, …}, u8vector(1028 bytes))` |
| `out` | output | One PDU per frame, in order: the Segment Header (1 byte) and the next portion of the packet, with the input metadata. | `pmt.cons({…}, u8vector(40 ‖ 226 bytes))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `map_id` | int | `0` | Multiplexer Access Point Identifier, 6 bits (0–63), the same in every frame of the virtual channel; otherwise `ValueError`. |
| `max_frame_length` | int | `256` | The longest complete TC frame, headers, SDLS fields and FECF included. At most 1024, and enough for one byte of data; otherwise `ValueError`. |
| `sdls_service` | str | `"authenticated_encryption"` | How much room SDLS needs: that or `"authentication"` 22 bytes, `"none"` 2, `""` (no SDLS) 0. Must be the service of the SPI the frames are sent with, since the Key Database comes after this block. Anything else raises `ValueError`. |

## Behavior / edge cases / current error handling

**Segment Header**: sequence flags (2 bits) and MAP ID (6 bits).

| Flags | Meaning | First byte with MAP ID 0 |
|---|---|---|
| `01` | first portion | `40` |
| `00` | continuing portion | `00` |
| `10` | last portion | `80` |
| `11` | the whole packet | `C0` |

A packet that fits into one frame gets a Segment Header too: if a virtual
channel uses it, all its frames must (4.1.3.2.1.4), and the SDLS blocks
expect one in every TC frame.

**Portions**: every frame but the last is filled up to `max_frame_length`.
With the defaults a frame carries 256 − 5 (primary header) − 1 (Segment
Header) − 22 (SDLS) − 2 (FECF) = 226 bytes, so a 1024-byte payload with its
4-byte encapsulation header takes five frames.

The segments of a packet come out back to back. They must stay consecutive
on the virtual channel (4.3.1.6), so one segmenter feeds one channel.

**Error handling** (catch-log-drop,
[ADR-0003](../adr/0003-message-handler-error-policy.md)): a non-PDU, an
empty payload, and any failure while building or publishing are dropped and
logged at `error` (a TX block, not exposed to raw RF data).

## CCSDS reference

CCSDS 232.0-B-4 (TC Space Data Link Protocol): 4.1.3.2 (Frame Data Unit,
Segment Header), 4.3.1 (packet processing: splitting). Several packets in
one frame, which 4.3.1.8 allows, are not supported: one PDU is one packet.

## Known issues / TODOs

None currently.

## Test coverage

- `python/soarr/tc/qa_tc_segmenter.py` — 6 test methods: flags and portions
  for packets of one to five frames (`test_001`), MAP ID and metadata in
  every segment (`test_002`), the room left for each service (`test_003`),
  malformed input (`test_004`), a publish failure caught (`test_005`),
  invalid settings (`test_006`).
- `python/soarr/tests/qa_tc_segmentation_chain.py` — TX to RX: a 1024-byte
  payload in five frames of at most 256 bytes with consecutive counters
  (`test_001`), a 10-byte command with its CSP header (version 1, 4 bytes) and CRC-32 in a
  50-byte frame (`test_002`), and each
  frame of a packet lost in turn (`test_003`).
