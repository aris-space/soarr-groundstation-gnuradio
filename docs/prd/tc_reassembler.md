# tc_reassembler

## Purpose

Removes the Segment Header of TC frames and joins the portions of a packet
that [tc_segmenter](tc_segmenter.md) split over several frames (CCSDS
232.0-B-4). Only complete packets come out. GRC label **TC Reassembler**,
category `[Soarr]/TC (Telecommand)/Frame`.

## Pipeline position

```
ccsds_reader.debug → tc_reassembler.in
tc_reassembler.out → encapsulation_parser.in
```

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: the data field of one TC frame, Segment Header included. Metadata: `telecommand.tc_header` with `scid`, `vcid` (int); with SDLS `sdls_service` (symbol) and, unless it is `none`, `sdls.security_header.sdls_counter`. | `pmt.cons({telecommand: {tc_header: {scid: 341, vcid: 4, …}}, sdls_service: authenticated_encryption, sdls: {security_header: {sdls_counter: 7, …}}}, u8vector(40 ‖ 226 bytes))` |
| `out` | output | One PDU per complete packet, with the metadata of its first frame. | `pmt.cons({…}, u8vector(1028 bytes))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `map_id` | int | `0` | MAP ID of the packets, 6 bits (0–63), otherwise `ValueError`. Frames with another one are dropped (4.4.3.3). |

## Behavior / edge cases / current error handling

One packet can be in progress per SCID and VCID.

**Lost frames**: the link doesn't repeat a lost frame, so a packet that
misses one is dropped as a whole. The sequence flags alone don't show a lost
continuing portion, or the end of one packet and the start of the next lost
together. So the frames of a packet must also have **consecutive SDLS
counters**: the TX Key Database counts up by one per frame, and
`tc_segmenter` sends the frames of a packet back to back. A frame without a
counter (service `none`) can't join a packet whose frames have one, so an
unauthenticated frame can't get into an authenticated packet.

Frames without any counter are joined by their flags alone. What is missing
then shows in the encapsulation packet's length, which
[encapsulation_parser](encapsulation_parser.md) checks; SOARR's
telecommands always have a counter.

A packet in progress is discarded when a counter doesn't follow, when
another packet starts, or when it grows beyond 65535 bytes. Its remaining
portions are then dropped too, as their start is gone. Nothing times out: an
unfinished packet stays until the next frame of its channel.

**Use with the System Tester**: a second instance behind the TX Key Database
turns the segments back into the packet, with the counter of its first
frame, as the RX side does. Through an `encapsulation_parser` this is the
reference for `system_tester`'s `original` port (see
[system_tester.md](system_tester.md)).

**Error handling** (catch-log-drop,
[ADR-0003](../adr/0003-message-handler-error-policy.md)): everything
dropped is logged at `warn`, since frames lost on the link end up here.

## CCSDS reference

CCSDS 232.0-B-4 (TC Space Data Link Protocol): 4.1.3.2.2 (Segment Header),
4.4.1 (packet extraction; incomplete packets need not be delivered,
4.4.1.5), 4.4.3 (MAP ID).

## Known issues / TODOs

None currently.

## Test coverage

- `python/soarr/tc/qa_tc_reassembler.py` — 13 test methods: a packet in one
  frame (`test_001`) and over four with the first frame's metadata
  (`test_002`); every frame lost in turn (`test_003`), two packets not
  joined (`test_004`), a repeated frame (`test_005`), a portion without a MAC
  rejected (`test_006`); virtual channels kept apart (`test_007`), no SDLS
  (`test_008`), MAP ID (`test_009`), the length limit (`test_010`), malformed
  input (`test_011`), a publish failure caught (`test_012`), an invalid MAP
  ID (`test_013`).
- `python/soarr/tests/qa_tc_segmentation_chain.py` — TX to RX, with lost
  frames and the System Tester.
