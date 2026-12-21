# plop_modulator

## Purpose

BPSK- or FSK-modulates CLTUs into the SDR's sample stream in either CCSDS
231.0-B physical layer operations procedure, switchable while the
flowgraph runs: PLOP-1 (one burst per CLTU, transmitter off in between)
or PLOP-2 (continuous carrier with the idle sequence). The low-latency
end of the TX chain. In PLOP-1 it is a burst modulator for any byte PDU,
which the SOARR TM beacons use too (FSK on UHF, BPSK on S-band). See [architecture.md](../architecture.md).

## Pipeline position

TX chain, the last block before the SDR:

```
cltu_framer.out → plop_modulator.in
plop_modulator.out → USRP sink (Length Tag Name empty; bursts from tx_sob/tx_eob)
                   or PlutoSDR sink (zero_gaps on: zeros between PLOP-1 bursts)
(mode control, optional) → plop_modulator.mode
```

Wired this way, with `zero_gaps` on, in `examples/tc_tx_pluto.grc` and
`tc_loopback_pluto.grc`, and in `tc_loopback_plop_sim.grc`, where a
throttle standing in for the SDR clock and a channel model feed the
receiver's DSP chain instead.

## Message ports / stream port

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input (message) | PDU: `(metadata_dict . cltu_u8vector)`, one CLTU. Metadata is ignored. | `pmt.cons({}, u8vector(eb 90 ‖ codewords ‖ tail))` |
| `mode` | input (message, optional) | integer `1` (PLOP-1) or `2` (PLOP-2). | `pmt.from_long(1)` |
| `out` | output (stream) | `complex64` baseband at `samples_per_symbol` × symbol rate, with `tx_sob` on each carrier start and `tx_eob` on each carrier end. | — |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `mode` | int | `2` | `1` = PLOP-1, `2` = PLOP-2. Runtime-settable via `set_mode()` (GRC callback, e.g. a QT chooser) or the `mode` port. Raises `ValueError` otherwise. |
| `samples_per_symbol` | int | `40` | Samples per symbol (sample rate / symbol rate). Raises `ValueError` below `2`. |
| `excess_bw` | float | `0.35` | BPSK only: root-raised-cosine roll-off. Raises `ValueError` outside `(0, 1]`. |
| `differential` | bool | `True` | Differential encoding (NRZ-M), matching a differential receiver. Off where NRZ-M happens earlier, as before the convolutional code of the TM beacons. |
| `acquisition_length` | int | `64` | Acquisition sequence bytes at every carrier start — size it to the on-board receiver's lock time. |
| `tail_length` | int | `4` | Idle bytes before the carrier ends. |
| `fill_byte` | int | `0xAA` | Acquisition/idle/tail byte; with `differential` it is `0xFF`, which becomes alternating symbols on the channel. |
| `amplitude` | float | `1.0` | Output amplitude of a full-scale symbol. |
| `zero_gaps` | bool | `False` | In PLOP-1, output zeros between bursts instead of nothing — for an SDR that transmits continuously and needs a steady sample stream (PlutoSDR). The bursts and their tags are the same either way. GRC: **PLOP-1 Gaps**, "Nothing (burst SDR, e.g. USRP)" or "Zeros (continuous SDR, e.g. PlutoSDR)". |
| `modulation` | str | `"bpsk"` | `"bpsk"` or `"fsk"`; anything else raises `ValueError`. Appended after `zero_gaps`, so positional calls of the BPSK block stay valid. |
| `modulation_index` | float | `1.0` | FSK only: h, the frequency shift between a 0 and a 1 relative to the symbol rate; the deviation is h × symbol rate / 2 (UHF beacon: 1.5 at 1200 Bd, 1 at 9600 Bd). Raises `ValueError` outside `(0, 4]`. |
| `gaussian_bt` | float | `0.0` | FSK only: `0` for plain FSK, otherwise the bandwidth-time product of a Gaussian filter (GFSK, e.g. `0.5` for COM's uplink). Raises `ValueError` if negative. |

## Behavior / edge cases / current error handling

**Modulation** (`_modulate`/`_filter`): bytes → bits (MSB first) →
optional differential encoding → BPSK symbols (bit `0` → −1, `1` → +1,
as GNU Radio's `constellation_bpsk`) → zero-stuffed by
`samples_per_symbol` → root-raised-cosine FIR (`11 × sps + 1` taps,
normalised to unit gain). The filter is computed in polyphase form, on the
symbols rather than the zero-stuffed samples: about 12 multiplications per
output sample whatever `samples_per_symbol` is, so even 960 samples per
symbol (the 600 Bd S-band beacon at 576 kS/s) stays far above real time. The differential state and the filter history
carry over from call to call, so the acquisition sequence, idle chunks,
and CLTUs form one continuous waveform: inserting a CLTU or switching
mode is phase-continuous.

**PLOP-2**: the carrier starts with `tx_sob` and the acquisition
sequence, then idles in 8-byte chunks; a queued CLTU is modulated at the
next chunk boundary (a byte boundary), and an idle chunk follows every
CLTU: CLTUs queued together, such as the frames of a segmented packet,
never touch. CCSDS 231.0-B-4 7.5.2 recommends at least one idle octet
between CLTUs, so that a receiver that missed a start sequence can't lock
onto a false one at the end of a CLTU and lose the next. Idle is only generated for as
many samples as `work()` is asked for, so the CLTU waits behind at most
the current sample buffer.

**PLOP-1**: with no CLTU queued the block produces nothing (it waits up
to 10 ms for a CLTU or mode change, then returns 0) — or, with
`zero_gaps`, zeros, in pieces as long as an idle chunk and only as many
as `work()` is asked for, so a CLTU waits behind at most the current
sample buffer, as in PLOP-2. Each CLTU becomes
one burst: `tx_sob`, acquisition sequence, CLTU, idle tail, the filter's
ring-out (`flush_length` samples), `tx_eob`; the modulator state is
reset for the next burst.

**Switching** (`set_mode`/`handle_mode`): PLOP-2 → 1 ends the running
carrier after its current chunk with the idle tail, ring-out, and
`tx_eob`; PLOP-1 → 2 starts a carrier with `tx_sob` and the acquisition
sequence. A PLOP-1 burst in progress is always finished first.

**Error handling** (compliant with
[coding-standards.md](../coding-standards.md),
[ADR-0003](../adr/0003-message-handler-error-policy.md)): both message
handlers are wrapped in catch-log-drop, logged at `error` (TX side). A
non-PDU, a non-u8vector payload, or an empty CLTU on `in` is dropped; a
non-integer or out-of-range `mode` message is dropped and the mode is
unchanged.

**Docstrings** (compliant with
[ADR-0004](../adr/0004-docstring-and-pmt-shape-convention.md)):
`Args`/`Raises` for `__init__` and `set_mode`, `Args`/`Publishes`/`Drops
when` for both handlers, `Args`/`Returns` for `work`.

**Naming**: file, class, GRC block-id, every parameter, and the handler
methods are snake_case.

**FSK** (`modulation="fsk"`): the bits (after optional NRZ-M) become ±1
held for one symbol, a 1 the higher frequency; with `gaussian_bt` a
Gaussian filter spanning 4 symbols smooths them (GFSK), normalised so a long
run of one symbol reaches the full deviation. A phase accumulator turns
them into a constant-envelope signal: one symbol at ±1 turns the phase by
±π·h. The accumulator carries over between CLTUs and idle chunks, like the
BPSK filter state, so the carrier stays phase-continuous; it restarts at 0
with every carrier start. Plain FSK has no filter to ring out at the end of
a burst.

## CCSDS reference

CCSDS 231.0-B (TC Synchronization and Channel Coding), physical layer
operations procedures: PLOP-1 switches the carrier off between
transmissions, each starting with an acquisition sequence of alternating
ones and zeros; PLOP-2 keeps the carrier on, with idle sequences between
CLTUs.

## Known issues / TODOs

None currently. Transmission over a real USRP, and the acquisition
length the SOARR on-board receiver needs, are verified in the lab, not by
the test suite.

## Test coverage

- `python/soarr/tc/qa_plop_modulator.py` — 14 test methods (`test_instance`
  + `test_001`–`test_013`): PLOP-1 bursts with `tx_sob`/`tx_eob` and
  nothing between them (`test_001`), a PLOP-1 burst demodulating to
  acquisition + CLTU + tail with an ideal matched-filter receiver
  (`test_002`), a PLOP-2 carrier starting with the acquisition sequence
  and carrying an inserted CLTU framed by idle (`test_003`), PLOP-2 → 1
  ending the carrier with `tx_eob` as the last sample (`test_004`),
  PLOP-1 → 2 starting it (`test_005`), `set_mode` matching the message
  port (`test_006`), invalid parameters raising (`test_007`), and invalid
  messages dropped with the mode unchanged (`test_008`), and `zero_gaps`
  filling PLOP-1 gaps with zeros — before and after a burst, and after a
  PLOP-2 → 1 switch — with the burst and its tags unchanged
  (`test_009`), and idle between two PLOP-2 CLTUs queued together
  (`test_010`), FSK turning the phase by exactly ±π·h per symbol with a
  constant envelope for h = 0.5, 1 and 1.5 (`test_011`), and GFSK reaching
  the full deviation, never exceeding it, and keeping the bits readable at
  the symbol centres (`test_012`), and the BPSK output equal to the plain
  convolution of the zero-stuffed symbols, ring-out included (`test_013`).
- `examples/tc_loopback_plop_sim.grc` — through the receiver's real DSP
  chain (FIR, AGC, FLL, RRC, symbol sync, Costas, differential decoding)
  with noise and a frequency offset, switched PLOP-2 → PLOP-1 → PLOP-2
  while running: every frame intact, no BCH or authentication failures.
