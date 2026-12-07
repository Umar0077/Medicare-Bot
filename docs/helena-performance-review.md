# Helena playback and stability correction — December 7, 2026

Historical iteration. The disclosure failures and hanging regression described
below are resolved in [the final acceptance report](helena-final-acceptance.md).
That report contains the latest clean suite and matched noise measurements.

Scope: current uncommitted internal browser demo. No production deployment,
telephony/routing changes, new dependencies or voice/speed change.

## Findings and corrections

- Short demo responses previously streamed sentence one but batch-synthesized
  the remaining sentences. Their audio was unavailable to the browser until each
  batch finished, even when the provider had already produced its first PCM.
  Responses up to the provider's 2,000-character request limit now use one
  continuous stream. No entire-response buffer or sentence-tail tasks are used
  for these demo responses. Longer inputs retain the existing split path.
- The demo was warming 22 legacy phrases (expanded into more sentences), many
  absent from its current script. Demo warmup now sends zero requests. Generic
  response caching fills on demand; no personal-response caching was added.
- The existing scheduler had only 8 ms initial lookahead. A deterministic test
  using actual UI scheduler code and identical 200 ms chunks arriving at
  0/245/405 ms produces 45 ms of gap. The demo's bounded 80 ms initial lookahead
  produces zero gap on this fixture, adding 72 ms initial delay. Later chunks
  remain contiguous, with no per-chunk padding. This is a modest jitter cushion,
  not an adaptive cure for long network stalls. Cancellation invalidates all
  scheduled sources as before; stale-generation rejection is tested.
- Current local demo templates had lost their AI disclosure since the earlier
  verified version. Restored the requested "your AI assistant" in demo greeting,
  identity, purpose and fallback normalization. No question order, screening,
  consent, opt-out or transfer decision changes were made.

The physical stutter/stall cause is not uniquely established by HTTP success.
These are reproducible code-path defects/exposures, not a claim that every reported
physical issue has the same cause. The separately edited legacy default greeting
remains unchanged; regression failures caused by that edit are reported below.

## Noise and interruptions

No VAD threshold, endpoint timeout, Quiet Speech gain, GTCRN option, AEC/NS/AGC
default or barge-in rule changed. Existing Stable/Quiet tests cover silence, noise,
onset, pre-roll, echo blocking and quiet speech. Full-duplex Nova callbacks cancel
playback on recognized text, not an amplitude spike alone. Silero gates media;
it cannot identify which person intended an answer. Background conversation is
therefore an unresolved physical acceptance condition, not guaranteed rejection.
Do not enable stacked suppression or lower thresholds without recorded evidence.
Use existing push-to-talk/review for competing talkers. No fresh physical fan,
keyboard, office or speaker-echo recordings were available for this correction.

The prior demo fix preserving unfinished STT buffers at playback completion is
retained. No automatic conversation restart or introduction replay was introduced.

## Measurements

Actual Deepgram Helena, speed 1.15, ten fixed fictional introduction requests,
cache disabled, one reused HTTP client: 10/10 succeeded. First playable WAV:
median **490.20 ms**, nearest-rank p95 **2116.41 ms**, including the cold request.
These are provider measurements, not speech-end-to-speaker latency. Cold and warm
requests differ; a ten-sample p95 is effectively the maximum. There is no matched
historical end-to-end distribution, so no end-to-end improvement is claimed.
The jitter fixture's before/after gaps are **45 / 0 ms**, not acoustic recordings.
Physical false-interruption counts and missed-utterance rates remain unmeasured.
Raw provider first-byte timing is not separately instrumented; first-playable is
the first complete 200 ms PCM segment. Browser decode/playback and server endpoint,
STT finalization and engine timings are separate estimates, not a synchronized
physical end-to-end trace. The physical stage-by-stage comparison remains pending.

Provider samples: ignored `scratch/helena-speed/performance.json`. The benchmark
overwrites preview WAVs and saves numerical samples; it never captures a microphone.
Full voice quality, complete streamed-sentence listening and a one-second response
target remain physical acceptance requirements, not asserted passes.

## Extended optional diagnostics

The existing panel now adds RMS/peak, clipped-frame count, VAD transition count,
scheduled audio depth, decode-ready delay, interruption reason, endpoint/finalization
and engine timing. Existing first-playable/provider/response/close metrics remain.
When enabled, it retains at most 100 numerical speech-to-playback samples per
session and displays median and nearest-rank p95. No text is retained by this
panel. Values reset on a new session. Do not sum browser/server clock timestamps:
the browser speech-end estimate and server VAD/STT stages have different bases.
Decode-ready includes serialized decode queue wait. Physical speaker output is
not measured. Existing session pipeline trace supplies event ordering.

## One browser acceptance procedure

```powershell
.\.venv\Scripts\python.exe -m scripts.run_helena_demo
# Optional separate terminal: authorized fixed fictional provider samples
.\.venv\Scripts\python.exe -m scripts.benchmark_helena_speed --performance-samples 10
```

Open http://127.0.0.1:8381/test and enable the existing diagnostics. Use fictional
dialogue, a consenting internal tester and one active session. Fix device, speaker
volume and distance. Start with Stable / Bot-First / Full Duplex.

1. Test quiet room, fan/AC, keyboard and office-noise conditions independently.
   In each, use normal and quiet speech, short yes/no answers, long sentences
   and pauses mid-sentence. Compare Stable and Quiet in separate sessions with
   identical dialogue. Keep AGC and suppression settings constant; report actual
   track settings. Do not turn on GTCRN automatically.
2. Leave the participant silent during noise and unrelated background speech.
   No answer/consent progression is acceptable. If a background speaker advances
   the conversation, stop that open-mic condition and use PTT/review; record failure.
3. Interrupt ordinary speech, then test refusal, withdrawal and opt-out separately.
   Genuine stops must prevail and old speech must never resume. Check complete
   terminal acknowledgments and cleanup. Check User-First separately without a
   second introduction. Turn-taking intentionally blocks audio during playback.
4. Collect at least 20 voiced turns per condition for useful latency comparisons.
   Before ending, copy numeric metrics: median/p95/sample count, gate/noise,
   peak/clipping, captured/provider frames, STT events, scheduling depth, gap count,
   decode/TTS delays and interruption reason. Record heard gaps, missed words and
   false cancellations separately; numeric energy does not prove semantics.
5. For a stall, capture diagnostics before End and then after End for close code
   and termination category. Frame age distinguishes stopped capture from active
   capture behind a closed gate. Resume Audio only if the context is suspended;
   do not Reset to conceal a stall. Keep only fictional test evidence.

Pass: no stale/overlapping speech, no repeated intro or skipped question, no
noise-driven consent, all genuine stop requests respected, continued frame delivery,
clear final sentences and cleanup. Compare latency and gaps against the same
physical setup; no claim of a physical before/after pass is made here.

Rollback: stop only the demo terminal with Ctrl+C. Preserve all uncommitted edits;
revert reviewed correction hunks only if needed. Do not reset the repository or
restart other services. Production services and recovered gateway are untouched.

## Regression result — not a clean suite

Eight JavaScript suites pass, including deterministic scheduler jitter and stale
generation checks. Focused Helena discovery: 21 tests, 20 pass, one fails solely
at its legacy-default greeting assertion; its demo stop checks precede that
assertion. Demo full-response streaming, no legacy warmup, disclosure, progression,
repeat, interruption and unfinished-transcript checks pass.

Full discovery was attempted twice. Both stalled in
`test_stress_and_bargein.TestStressAndBargeIn.test_repeated_resets_and_interruptions_over_websocket`:
its unbounded receive waits for "automated assistant", absent from the current
locally edited non-demo identity response. Runs were interrupted, not marked passed.
With only that observed hang excluded at runtime (no test file/expectation changed),
the remaining **497 tests ran in 150.772 s: 16 failure entries, one skip**.
Failure entries include subtests, so they are not 16 distinct test methods.

All reported failures are existing non-demo disclosure/wording mismatches:
Bot-First introduction; two conversation identity/greeting checks; the Helena
test's legacy-default assertion; the 105-case and phase-6 matrices; two real-time
identity tests; both browser/memory protocol-baseline tests (four subtests); and
two SIP greeting semantic methods (four failure entries). These reference local
wording changes already present before this correction in config, response
generator and state machine. Their non-demo branches were preserved, as requested.
Consequently, the six-test browser parity module is not wholly passing: its
framing checks pass but its two protocol snapshots differ in legacy wording.
No acceptance criteria were relaxed or snapshots rewritten to hide this.

Final evidence: `scratch/helena-performance-regression-bounded.txt`,
`scratch/helena-performance-focused-final.txt`, and the interrupted verbose log
`scratch/helena-performance-regression-final.txt`. No clean full-suite or native
telephony/physical microphone acceptance is claimed. Resolving the non-demo
wording discrepancy remains a separately scoped working-tree decision.

## Changed-file inventory

`main.py`; `voicebot/session.py`; `voicebot/web_ui.py`; `voicebot/demo_tts.py`;
`voicebot/response_generator.py`; `voicebot/state_machine.py`;
`scripts/benchmark_helena_speed.py`; `tests/test_helena_listening.py`;
new `tests/helena_jitter_ui.cjs`; `docs/helena-performance-review.md`;
`docs/helena-listening-review.md` (link to this review).
