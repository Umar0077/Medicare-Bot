# Quiet speech and inactive Asterisk review — 2026-12-03

## Decision

**Keep Phase 9 Stable unchanged.** Model-input gain improves several synthetic
detection cases, but no evaluated change satisfies all acceptance conditions.
In particular, initial audio is still lost in very quiet slow speech. A gate
opening is not proof of transcript completeness or correct response timing.
Candidates exist only in the offline benchmark, not in application settings.
The reported physical microphone issue remains unresolved; this is not a claim
that a browser fix has shipped.

The complete current working-source snapshot is
`scratch/quiet_review/baseline-source.zip`, with per-file hashes in
`baseline-hashes.json` in that directory. All 104 snapshotted files, including
the existing uncommitted browser changes and tests, were unchanged in this cycle.

## Measured failure and remaining uncertainty

At 1% source amplitude the synthetic “Hello” fixture fails to reach the Stable
0.70 Silero onset threshold (peak approximately 0.63); no PCM reaches STT.
Quiet slow speech at the same attenuation opens late and loses the first
248 ms of its fixture span despite pre-roll. This reproduces loss **before STT**.
Amplitude factors are relative to existing synthetic fixtures, not calibrated
sound-pressure levels. They do not identify the physical user's device issue.

Inspection of the requested seven modules and browser path found:

- Browser capture requests echo cancellation/noise suppression; optional AGC
  and browser/device processing may change quiet speech. No physical capture
  was measured. The browser's RMS meter does not itself suppress transmitted PCM.
- Stable uses raw PCM for Silero, without GTCRN, foreground rejection or an
  adaptive hard RMS gate. The existing certain-noise estimator is observational
  in this configuration; making it a new gate could reject the very speech at issue.
- Four consecutive 32 ms frames at onset threshold are required. The 300 ms
  pre-roll occupies ten frames (320 ms); speech lost before that cannot be recovered.
- Legacy trailing handling can zero low-probability frames before the 416 ms
  end event. Lowering the closing threshold alone cannot rescue a missed onset.
- Deepgram's send path updates a voice timestamp using RMS, but still sends
  supplied PCM. Its silence/finalization timing is a separate risk requiring a
  provider trace; this benchmark does not attribute the measured lost onset to it.
- Adaptive turn completion already holds incomplete fragments such as “I have”
  and merges subsequent segments. Local acoustic gate endings are not final
  conversation outcomes. Existing delayed-continuation tests remain applicable.
- Provider scheduling, physical microphone capture, actual Deepgram transcript
  completeness and end-to-end response latency remain unmeasured in this cycle.

## Paired experiment

Run `python scripts/benchmark_quiet_speech.py` from the repository root using
the existing environment. There are 69 identical-input cases per variant,
including attenuated short/slow speech, office mixtures, silence/fan/keyboard/
white noise, pauses, other speakers, overlap and guarded/unguarded echo.
SHA-256 identifies each generated input. Six pre-existing synthetic samples
were copied into `tests/fixtures/quiet_speech/` with provenance; no new provider
call, recording or package installation was used.

Each candidate changes one setting: onset 128→96 ms; onset probability
0.70→0.65; closing probability 0.35→0.25; pre-roll 300→448 ms; tail 416→640 ms;
or VAD-input normalization bounded at 2×, 4× or 8× to RMS 0.02. Gain candidates
still use Silero and leave forwarded PCM untouched. No combined tuning.

| Variant | Completely missed annotated spans | Non-speech gate openings |
|---|---:|---:|
| Stable | 23 | 0 |
| Gain 2× | 9 | 0 |
| Gain 4× | 6 | 0 |
| Gain 8× | 2 | 0 |
| Onset 96 ms | 21 | 0 |
| Threshold 0.65 | 19 | 0 |
| Closing threshold 0.25 | 23 | 0 |
| Pre-roll 448 ms | 23 | 0 |
| Tail 640 ms | 23 | 0 |

Counts concern annotated spans (paused cases have two), not missed calls.
All variants detect the six normal-amplitude speech cases with zero initial-span
loss. All reject the 15 synthetic non-speech cases and blocked echo. This is
limited fixture evidence, not a general noise guarantee. Background and overlapping
speech are evaluated separately; VAD cannot identify the intended speaker.
The quiet background fixture changes from one to two openings under gain 4×/8×.

At 0.3% amplitude, very slow speech is completely missed by Stable. Gain 2×,
4× and 8× leave approximately 952, 440 and 88 ms of initial-span loss respectively.
Thus even the strongest candidate fails initial-word preservation acceptance.
For quiet slow speech at 1%, loss drops from 248 ms to 56/0/0 ms respectively.
These are sample-boundary proxies including fixture padding, not forced-aligned
word measurements. The 640 ms tail adds nominally 224 ms endpoint delay and
does not solve missed onset, so it is not selected.

Adaptive noise-floor gating and nonconsecutive candidate accumulation were
considered but not enabled: the former lacks a validated quiet/noise separation
criterion; the latter would accumulate sparse noise candidates without evidence
it preserves rejection. Quiet recovery via gain and longer pre-roll was measured.
Existing semantic slow-speaker holds were regression-tested, not weakened or
extended globally. The benchmark records each acoustic end event so intermediate
pause closures can be distinguished from a conversation finalization.

Offline transcript comparison uses the installed Vosk fallback on exactly the
gated PCM (`--recognize --variants baseline gain2 gain4 gain8`). It is explicitly
not a Deepgram benchmark. Raw measurements, transcript strings and timing proxies
are retained in `docs/quiet-speech-results.json`. CPU measurements are diagnostic
and may reflect concurrent local test load. First-forward timestamps are relative
to fixture start (speech starts at 1000 ms), not voice-to-voice latency.

| Offline Vosk result, 49 referenced cases / 301 reference words | Stable | Gain 2× | Gain 4× | Gain 8× |
|---|---:|---:|---:|---:|
| Exact normalized transcripts | 8 | 13 | 15 | 16 |
| Word error rate | 53.5% | 41.2% | 35.5% | 36.2% |

Normalization lowercases and removes punctuation; no number/letter rewriting.
Errors use word-level Levenshtein distance. This deliberately difficult corpus
includes extreme attenuation, office mixtures and overlap; results are not general
provider accuracy. Quiet “Hello” changes from empty to “hello” with gain, but very
quiet slow speech still begins “medicare part a…” under gain 8×, losing “I have”.
This corroborates the rejection independently of approximate sample boundaries.

| Timing proxy | Stable | Gain 2× | Gain 4× | Gain 8× |
|---|---:|---:|---:|---:|
| Normal hello first forward, ms | 1152 | 1152 | 1152 | 1152 |
| Quiet hello first forward, ms | none | 1184 | 1184 | 1152 |
| Quiet slow first forward, ms | 1568 | 1376 | 1184 | 1152 |
| Quiet slow acoustic end delay, ms | 468.5 | 468.5 | 468.5 | 436.5 |
| Maximum per-case frame compute p95, ms | 4.460 | 4.813 | 8.381 | 9.751 |

These measurements are the final paired run under concurrent local regression/
recognition load, not a dedicated performance certification. Each inference frame
represents 32 ms, and the test does not include browser batching/network/provider
delays. No end-to-end latency improvement is claimed.

## Final regression checkpoint

- Python: **256 passed in 109.443 seconds**, preserving all original 253 and
  adding three inactive-template safety tests, including injected unsafe mutations.
- All five JavaScript suites passed: phase8 browser, phase9 microphone, phase10
  microphone, speaker/microphone and Bot-First. Six browser transport parity tests
  passed within the Python suite. These are automated checks, not physical UI proof.
- All **51 synthetic telephony sessions** passed with network connection methods
  forbidden by the verification harness; no external telephony integration ran.
- Five template files passed offline structural/policy checks. Native parser and
  installation interactions remain unverified.
- Raw logs are in `scratch/quiet_review/`; the machine-readable report preserves
  test counts, input hashes, all candidate results and offline transcripts.

Files added this cycle: the five `.lab.conf.example` files and README under
`deploy/asterisk/`; `scripts/lint_asterisk_examples.py`;
`scripts/benchmark_quiet_speech.py`; `tests/test_asterisk_examples.py`; six `.npy`
files and `PROVENANCE.md` under `tests/fixtures/quiet_speech/`; this document and
`docs/quiet-speech-results.json`. Scratch contains backup, logs and measurements.
No pre-existing application source, tests, requirements or provider configuration
was modified by this cycle; pre-existing Git modifications belong to earlier work.

## Retained configuration and rollback

Previous and resulting application settings are identical: onset 0.70,
closing 0.35, minimum speech 128 ms, pre-roll 300 ms, trailing 416 ms,
Silero enabled, enhancement none, denoise off, foreground/adaptive filters off.
Deepgram Nova-3, Emma Neural/rate, scripts, WebSocket protocol, both conversation
modes, caching, interruption and consent safeguards were not changed.
No runtime rollback is necessary: no candidate was installed. Select Phase 9
Stable for physical testing. If later work changes runtime files, compare against
the snapshot before restoring individual files; do not reset the working tree
and discard the user's earlier uncommitted changes.

## Physical browser verification still required

1. Open the existing local `/test` page, select Phase 9 Stable and the intended
   microphone. Record browser/device, distance, capture settings and mode.
2. In a quiet room, test normal and quiet “Hello”, “Yes”, “No”, and a slowly
   spoken Medicare answer. Include pauses of 250, 700 and 1200 ms after “I have”.
   Compare raw level, VAD probability/start/end, forwarded bytes, transcript and
   response timing. Repeat in Bot-First and User-First modes.
3. Repeat with fan/keyboard noise; test background speech separately. Check mute,
   playback protection and the configured interruption mode. Do not infer speaker
   isolation from VAD. Use synthetic text only for any authorized provider trace.
4. If level is low already at capture, compare the correct input device and an
   explicitly recorded AGC setting one at a time. Do not silently change the
   Stable preset. If level arrives but VAD never opens, compare the offline trace.
5. Acceptance requires complete initial words, no premature response during a
   continuing answer, no material noise/normal-speech regression and acceptable
   measured response time. Current evidence does not establish all these gates.

## Configuration review and external prerequisites

See `deploy/asterisk/README.md` and its five wholly commented templates. Local
search of 119 text/configuration files found SIP directives only in the new
fictional template. Production host relationships, ports, transports, authentication,
NAT and six peer definitions remain unavailable. No real credentials were printed.
Target metadata remains Asterisk 18 / VICIdial 2.14-934a build 250103-0843,
agents 15051–15099, bot 79791 and closer 25003; examples use separate placeholders.

Offline linter validation is not native Asterisk parsing. Administrator evidence
must establish loaded chan_sip/codec/AudioSocket modules, generated-file/includes
conflicts, SIP matching/auth/ACLs, media anchoring/topology, AMI event permissions,
native `value`/`status` versus undocumented `val`, destination ownership and
handoff/disposition completion. Lab authorization, production voice licensing,
durable DNC, privacy and calling approvals remain outstanding. Existing evidence
checklist and isolated lab acceptance plan remain applicable. No live operation
was enabled, connection made, configuration installed or repository pushed.
