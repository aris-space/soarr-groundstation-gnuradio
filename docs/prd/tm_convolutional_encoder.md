# tm_convolutional_encoder

## Purpose

Encodes CADUs with the CCSDS basic convolutional code (CCSDS 131.0-B-5
section 3), optionally after NRZ-M differential encoding. With the
Reed-Solomon code before it, this is CCSDS concatenated coding, which every
SOARR TM signal uses. GRC label **TM Convolutional Encoder**, category
`[Soarr]/TM (Telemetry)/Convolutional`.

## Pipeline position

```
TX: satellites.encode_rs → tm_randomizer → tm_cadu_framer → tm_convolutional_encoder
    → plop_modulator (PLOP-1, acquisition sequence = preamble) → SDR
    or → cltu_burst_builder (preamble) → (another modulator)
```

The ASM is inserted before the code (3.2.1), so the encoder covers ASM and
codeblock. The preamble comes after it, from
[cltu_burst_builder](cltu_burst_builder.md) or the modulator, so that it reaches the air as
alternating symbols: through the encoder, `0x55` would become `0110 0110 …`.
The beacon flowgraphs (`examples/tm_beacon_*.grc`) take it from
[plop_modulator](plop_modulator.md)'s acquisition sequence.
The receiving end is a Viterbi decoder, e.g. gr-satellites' CCSDS
concatenated deframer.

## Message ports

| Port | Direction | PMT shape | Example |
|---|---|---|---|
| `in` | input | PDU: `(metadata_dict . u8vector)`, one CADU as packed bytes. Optional metadata `burst_more` (bool): the next PDU belongs to the same burst. | `pmt.cons({burst_more: #f}, u8vector(1A CF FC 1D ‖ 255 bytes))` |
| `out` | output | PDU: the same metadata, the code symbols packed as bytes, most significant bit first: two symbols per input bit, so twice as many bytes. | `pmt.cons({burst_more: #f}, u8vector(518 bytes))` |

## Parameters

| Name | Type | Default | Notes |
|---|---|---|---|
| `nrzm` | bool | `False` | NRZ-M before the code: a 1 changes the level, a 0 keeps it. For BPSK it makes the receiver independent of the carrier phase; the decoder undoes it after the Viterbi decoder (3.3.3). The SOARR S-band beacons use it, the UHF beacons (FSK) don't. |

## Behavior / edge cases / current error handling

**The code** (3.3.1, 3.3.2): rate 1/2, constraint length 7, connection
vectors G1 = 1111001 (171 octal) and G2 = 1011011 (133 octal) over the
current input bit and the six before it, the G2 output inverted, symbols in
the order C1, C2. gr-satellites calls this code "CCSDS"; in GNU Radio's
`fec.cc_encoder` it is the polynomial pair `[79, -109]`.

**State across PDUs**: the code runs on a continuous stream, so the shift
register, and the NRZ-M level, carry over from one PDU to the next while
the previous PDU had `burst_more` = True, as `tm_frame_encoder` sets it on
every frame of a burst but the last. Each burst starts from all zeros, which
is where the SOARR beacon specification starts the encoder: at the ASM.

**No tail bits**: the register isn't flushed at the end of a burst. The
last bits of a burst are decoded less reliably; the Reed-Solomon code
corrects them. The SOARR beacon specification sends no tail either.

**Error handling** (catch-log-drop,
[ADR-0003](../adr/0003-message-handler-error-policy.md)): a non-PDU, a
non-dict metadata, a non-u8vector or empty payload, and any failure while
encoding or publishing are dropped and logged at `error` (a TX block, not
exposed to raw RF data).

## CCSDS reference

CCSDS 131.0-B-5 (TM Synchronization and Channel Coding, September 2023):
3.2.1 (ASM before the code), 3.3 and figure 3-1 (basic convolutional code,
NRZ-M before the encoder), section 5 (concatenated coding).

## Known issues / TODOs

- Only the basic code: punctured rates (3.4) are not supported.

## Test coverage

- `python/soarr/tm/qa_tm_convolutional_encoder.py` — 6 test methods: the
  impulse response equal to the connection vectors of the standard
  (`test_001`); a CADU equal to GNU Radio's own `fec.cc_encoder` with
  `[79, -109]`, with and without NRZ-M through `digital.diff_encoder_bb`
  (`test_002`); the state carried over within a burst and reset for the
  next (`test_003`); malformed input dropped (`test_004`); a publish failure
  caught (`test_005`); and a Reed-Solomon coded, randomized frame decoded by
  gr-satellites' CCSDS concatenated deframer with the parameters of
  soarr-beacon's `SOARR.yml`, without NRZ-M and with NRZ-M in both
  polarities (`test_006`, skipped without gr-satellites).
