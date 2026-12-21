# sdls_authentication_verify

## Purpose

Verifies and removes the AES-256-CMAC of a received transfer frame, the
first step of [sdls_process](sdls_process.md). A frame whose MAC is wrong is
dropped. GRC label **SDLS MAC Verifier**.

## Pipeline position

```
key_database (role "rx").out → sdls_authentication_verify.in
sdls_authentication_verify.out → sdls_decryption.in
```

TX counterpart: [sdls_authentication](sdls_authentication.md).

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . u8vector)`, a received transfer frame without FECF; metadata with `sdls_service` (symbol), `sa_vcid` (int) and, unless the service is `none`, `auth_key` (symbol of hex digits or u8vector, 32 bytes). | `pmt.cons({sdls_service: authentication, sa_vcid: 2, auth_key: "FFEE…"}, u8vector(frame ‖ MAC))` |
| `out` | output | The verified frame without the MAC; `auth_key` is removed from the metadata, and the frame's counter is added as `sdls.security_header.sdls_counter` (uint64, since a PMT long is 32 bits signed on Windows). | `pmt.cons({sdls_service: authentication, sdls: {security_header: {sdls_counter: 7, …}}}, u8vector(frame))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `frame_type` | str | `"tc"` | `"tc"` or `"tm"`: where the frame's own headers end (see [sdls_apply.md](sdls_apply.md)). Anything else raises `ValueError`. |

## Behavior / edge cases / current error handling

The MAC is computed over the frame exactly as received, so any changed
byte — data, SPI, counter, SCID, VCID, length — makes it fail. The one
exception is the master channel frame count of a TM frame (see
[sdls_apply.md](sdls_apply.md)). The comparison is pycryptodome's
`CMAC.verify`, which takes the same time wherever the first difference is.

**Channel check** (4.2.4.3): first, the frame's VCID must be the one of its
security association, which the Key Database gives as `sa_vcid`; SOARR has
one SA per virtual channel (5.2 c). This applies to every service, so a
forged frame can't take the SPI of an entry without MAC (`none`) on another
channel.

**Replay check** (4.2.4.4 f–j): after the MAC, the frame's counter must be
higher than the last one accepted for its spacecraft and SPI, both read from
the frame itself, which the MAC covers. A recorded frame sent again, or one
that arrives after a later one, is dropped. The last counter is updated only
for a frame that passed both checks, so a forged frame can't move it. Gaps
are fine: frames get lost. The optional window of 4.2.4.4 h is not used, so
a frame far ahead is accepted too.

A frame with the service `none` has no MAC. It passes through unverified,
and without a counter in its metadata; `sdls_service` stays there to tell.

**Error handling** ([ADR-0003](../adr/0003-message-handler-error-policy.md)):
the handler's whole body is wrapped in catch-log-drop. Everything that
can be wrong with a message — its shape, the frame, the metadata — raises
inside it and is logged with the reason, at `error` (the frame passed
its FECF check before it got here); a key never appears in
the log.

## CCSDS reference

CCSDS 355.0-B-2: 4.2.4.3 (the SA must belong to the virtual channel),
4.2.4.4 a–e (authentication operations on reception) and f–j (sequence
number check).

## Known issues / TODOs

- **The last counters are lost on a restart.** They live in memory, so after
  a restart the first frame of each SPI is accepted whatever its counter,
  and a recorded older frame could get through then. Keeping them belongs
  to the station's database, as the TX counters do.
- **Frames collected elsewhere come late and twice.** Beacon frames that
  other stations received reach the station after its own, and in no order,
  so the replay check drops most of them. Checking them needs a verifier of
  its own, fed one frame per counter in rising order.
- **An entry with the service `none` lets anyone send on its channel.** Its
  frames have no MAC; whoever uses the output must check `sdls_service`.
  SOARR has no such entry.

## Test coverage

`python/soarr/common/qa_sdls_blocks.py` covers the six single SDLS blocks
together, for TC and TM frames, against frames it builds by hand:
the verified frame (`test_006`), every single byte changed in turn
(`test_008`), a wrong key (`test_009`), pass-through (`test_002`),
truncated or malformed input (`test_011`–`test_015`), replayed and old
frames per security association, a forged frame not moving the last
counter (`test_017`), frames without a counter not checked
(`test_018`), and a frame on another channel than its SPI's dropped, the
one with the service `none` included (`test_019`).
