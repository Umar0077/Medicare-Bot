# Local implementation acceptance record

**Latest confirmed-environment update:** see `telephony-environment-update.md`
and `telephony-environment-results.json` for the newer regression/benchmark run,
exclusive agent allocation and target-specific contract checks. The original
foundation measurements below are retained as historical baseline evidence.

December 2, 2026. This is synthetic software validation, not production
telephony integration or physical browser acceptance.

## Regression and component evidence

The starting baseline passed all 177 existing Python tests in 58.115 seconds
and all five JavaScript suites. Those tests and their assertions were retained.
Final full regression: **236 Python tests passed in 68.851 seconds** (177 retained
and 59 new); **all five JavaScript suites passed**. The six existing browser
transport parity tests passed within that full Python run. No test was skipped.

| Area | Executed coverage |
|---|---|
| AudioSocket | Every-byte splits, coalesced frames, invalid/missing/duplicate UUID, malformed types/lengths, bounded payloads, truncated EOF, stream deadlines |
| Audio | PCM endianness/clamping/nonfinite values, FIR packet continuity, anti-alias attenuation, 512-sample framing, bounds, mu-law round trip, WAV decoding, corrupt/unsupported/chime failures |
| Playout | Frame pacing, late scheduler without catch-up bursts, generation cancellation during scheduled wait, bounded queue/drain, sink failure cleanup |
| Registry | Exclusive owner tokens, duplicate connections, wrong owner, ambiguous linked IDs, channel aliases, expiry, pending/provider/global budget rejection and release |
| AMI | Partial and concatenated messages, repeated fields, malformed/oversized/truncated input, categories, exact correlation, aliases, absence of action capabilities |
| Lifecycle | Ack remains pending; full completion evidence; duplicate, wrong, stale and conflicting evidence; refusal; delayed ack withdrawal; timeout unknown/no retry; observation gap/reconciliation |
| Outcomes | Verified history survives late failure/DNC; media EOF not success; caller hangup survives late EOF; hangup ack not observed disconnect; conflicting dispositions rejected |
| Safety | Ambiguous/failed/low-confidence transcripts rejected, announcement withdrawal flushes queues, fallback chime and empty synthesis cannot claim delivery, nonfinite event evidence rejected |
| Shared core | Bot-First optout/handoff, User-First, refusal, matching actual conversation identity, neutral media readiness, real engine/VAD/cache with fake providers |
| Cleanup | Independent success/failure/timeout; preserved call ownership after AI/media close; all budgets and registry entries empty after 1/5/10 sessions |
| Isolation | Synthetic-only identifiers/routes, all external flags rejected, production adapter always rejects, simulated concurrency under a patched socket connect that forbids network access |
| Browser | Existing six transport protocol parity tests and all prior API/session/audio/UI regression tests retained |

Evidence logs are in `scratch/telephony_foundation/`: `baseline_python.log`,
`targeted_final.log`, `regression_python.log`, and one log for each JS suite.
The initial integrated full run passed 233 tests in 69.794 seconds. Additional
outcome-ordering and validation tests were then added; the 236-test run supersedes it.
Existing browser tests can log provider DNS/fallback warnings in this restricted
environment; a passing mocked/fallback test does not verify cloud-provider
availability. No live provider acoustic acceptance is claimed by this cycle.

The five passing Node suites are `phase8_browser_unit.cjs`,
`phase9_microphone_ui.cjs`, `phase10_microphone_ui.cjs`,
`speaker_microphone_ui.cjs`, and `bot_first_ui.cjs`.
Their audio clocks and browser facilities are simulated. Visual `/test`, physical
microphone, real browser playback and caller audibility remain pending.

## Speech benchmark

Four existing authorized synthetic fixtures (Hello, No and two slower long
responses) were converted into 24 audio variants, including deterministic
ordinary noise and deliberately interrupted speech. Offline local Vosk recognized
them; all 8 kHz inputs were normalized to 16 kHz before recognition. Word error
rate is a mean of fixture-level word edit distance / reference word count.

| Variant | Mean WER | Clipped samples |
|---|---:|---:|
| Original 16 kHz | 10.00% | 0 |
| Narrowband 8 kHz | 6.67% | 0 |
| Resampled 16 kHz | 8.33% | 0 |
| Mu-law round trip at 8 kHz | 6.67% | 0 |
| Ordinary background noise at 16 kHz | 10.00% | 0 |
| Interrupted response at 16 kHz | 33.33% | 0 |

Packetized versus single-buffer resampling was byte-identical. The maximum
measured fixture/variant conversion p95 was 0.2542 ms per 20 ms input chunk.
Benchmark wall time: 19.805 s; process CPU: 19.266 s; traced Python peak:
8,537,819 bytes. RSS before/after: 167,415,808 / 202,989,568 bytes; process-lifetime
peak RSS: 217,845,760 bytes. Models were already loaded before that measurement.

These four fixtures are too small to rank codecs or claim narrowband improves
recognition. Vosk segmentation/decoding can vary. Interrupted WER deliberately
uses the full reference. No real PSTN noise, packet loss, jitter, mixed speakers,
Deepgram recognition comparison or human listening score was measured. Existing
speaker-interference limitations remain. Audio files are local ignored artifacts;
the versionable detailed record is `docs/telephony-benchmarks.json`.

## Concurrent session measurements

Actual shared-core tasks ran concurrently with real Silero and cache code,
scripted STT and tone TTS. Each completed an opt-out conversation. Virtual
playout schedules make this a software resource test, not calls per second.
Runs were sequential in the same process; the first included cold model setup.

| Sessions | Wall ms | Process CPU ms | RSS after, MiB | Python peak, MiB | Peak global frames | Max per-call depth | Max queue age, virtual ms | Max call processing p95, ms |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 861.49 | 328.13 | 122.05 | 2.99 | 5 | 5 | 100 | 0.1452 |
| 5 | 588.10 | 109.38 | 122.88 | 0.94 | 53 | 11 | 220 | 0.1378 |
| 10 | 742.06 | 312.50 | 125.21 | 1.74 | 103 | 11 | 220 | 0.2203 |

Peak active counts reached 1/5/10 respectively. Every result reported completed
cleanup; final active, pending, provider and queued counts were zero. RSS is
process-level and includes retained model/native allocations; it is not a per-call
allocation measurement. No production capacity inference is justified.

## Preservation and readiness

The complete prior backup is present, and an incremental snapshot preserved the
latest uncommitted baseline. SHA-256 comparison of the 69-file source/test/doc
inventory confirms 65 unchanged files and exactly four authorized edits:
`voicebot/session.py`, `voicebot/session_ports.py`, `.gitignore`, and `README.md`.
Original tests, main.py, browser transport/UI, engine, STT/TTS,
Stable smart microphone and audio assets remain unchanged in this cycle.

The exact Stable settings remain in `docs/baselines/phase012-baseline.json`:
neural enabled, threshold 0.7, end threshold 0.35, minimum speech 128 ms,
pre-roll 300 ms, trailing 416 ms, existing legacy profile and denoise setting.
No model, Emma voice, speaking rate, Deepgram, fallback or noise setting was
changed. Existing Bot-First and User-First safeguards remain covered.

Implemented and tested: local parsing, conversion, shared transport, isolation,
simulation lifecycle, admission, cleanup, journaling primitives and CLI.
Simulated: speech provider responses, dispatch timing, AMI source, control,
hangup/disposition acknowledgments and handoff completion evidence.
Pending: real network adapters, authenticated media ingress, version-specific
native operations/evidence, durable DNC, real acoustic/browser acceptance,
provider licensing and organizational authorization.

Ready for local code review and synthetic development. Not yet ready to connect
to a telephony lab: confirm the environment and approvals listed in
`telephony-compatibility.md`, then authorize and review that separate integration.

Final CLI smoke check: `python -m telephony --sessions 1 --scenario handoff`
exited successfully; its local JSON output is
`scratch/telephony_foundation/cli_handoff.json`. `git diff --check` passed.
The incremental ZIP integrity check passed, and all 17 telephony modules compiled.
