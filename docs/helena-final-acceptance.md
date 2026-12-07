# Helena final local verification — December 7, 2026

## Status

Full Python discovery: **500 tests in 144.250 seconds; 499 passed, one skipped**.
The skip is the existing Linux-only private UNIX control-socket test on Windows.
No exclusions, rewritten snapshots or removed assertions. All eight JavaScript
suites pass. The formerly hanging stress module passes all five tests in 2.185 s;
all 21 Helena-focused tests and both new WebSocket deadline tests pass.

This closes the regression cleanup. It does **not** establish physical microphone
acceptance or reliable hands-free rejection of unrelated background speakers.
Quiet-room/noisy-room physical tests remain pending. All work is local and
uncommitted; no services, routing, telephony adapters or production systems changed.

## Confirmed fixes

All 16 prior failure entries (including subtests) traced to removed identity
disclosure in default greetings, identity answers, purpose answers and recovery
templates. A repeat template also joined words into `assistantwith`. Restored the
established non-demo "an automated assistant" wording; the internal Helena demo
retains "your AI assistant", short acknowledgments and its existing question/state
corrections. Thus both modes disclose artificial identity, with intentional wording
differences. No campaign sequence or consent/transfer decision was changed.

The stress test waited indefinitely for disclosure text that no longer existed.
Synchronous WebSocket tests now use a test-only client with 5-second send/receive
deadlines and a 30-second total ASGI session deadline. Missing expected frames
raise a diagnostic TimeoutError and release the session. Async endpoint harnesses
already have bounded predicate waits and cancellation cleanup. Tests verify a
missing frame fails promptly, cleanup occurs, and normal echo/close still works.
The helper deliberately wraps the installed Starlette test-session portal; its
small regression tests must accompany future Starlette upgrades. Application
timeouts, admission and production behavior are unchanged.

Helena 1.15x, continuous short-response streaming, the 80 ms initial cushion,
connection reuse, cache behavior, unfinished-STT retention and cancellation remain.
Added per-request first-byte latency to demo results, separate from first complete
200 ms WAV latency; cached/fallback audio does not invent a provider first-byte
measurement. The optional browser panel displays this field without transcripts.

## Matched audio evidence

Extended the existing quiet-speech benchmark, not a new framework. Ran the actual
Stable, Quiet and existing experimental GTCRN profiles against the same 17
fictional fixtures, with input SHA256 recorded per row. Silero and GTCRN executed
locally; GTCRN loads lazily on the first processed frame. Offline recognition uses
Vosk and is **not Nova-3 recognition evidence**. Experimental comparison includes
its existing profile/filter settings, not an isolated GTCRN-only effect.

| Measure | Stable | Quiet | Experimental GTCRN |
|---|---:|---:|---:|
| Missed speech spans / 11 | 5 | 1 | 4 |
| Initial-loss spans, including missed spans | 7 | 2 | 7 |
| Openings on 4 non-speech fixtures | 0 | 0 | 0 |
| Background-speaker openings | 2 | 2 | 2 |
| Guarded echo openings | 0 | 0 | 0 |
| Unguarded full-duplex echo openings | 2 | 2 | 2 |
| Endpoint delay median / p95, ms | 456.5 / 497.81 | 429.16 / 456.5 | 446.41 / 529.81 |

Endpoint populations differ (5/8/6 detected cases), so these are diagnostic
distributions, not a fair latency improvement claim. Start/end span labels are
synthetic proxies. Gating success alone is not complete-word semantic acceptance.

Stable quiet `hello_0.01` peaks at Silero probability .630, below the .70 onset
threshold, and is missed. Quiet raises it to .979 and local ASR returns "hello".
Quiet `yes_0.01` returns "yes"; Stable does not open long enough to forward it.
At 0 dB office noise, the hello fixture is missed in all profiles: peak probability
.107 Stable, .575 Quiet, .086 experimental. Lowering all thresholds would weaken
noise rejection and would not identify participant intent. GTCRN did not improve
this matched result, so it was **not** enabled by default or stacked with browser
suppression. Stable/Quiet configurations and all VAD thresholds remain unchanged.

These explain specific offline misses; they do not identify the precise cause of
the user's historical physical stall. Browser AEC, NS and AGC are device/browser
dependent and not simulated by adding digital noise. Effective track settings,
frame age, levels, gate state and STT counters must be captured physically.

Unrelated speech and unguarded echo can open all profiles. Open-microphone VAD
cannot prove participant identity or intention. For competing voices, enable the
existing **push-to-talk and Review every voice answer** controls. Review holds
the complete unverified answer without advancing state; only the participant's
explicit confirmation may accept it. Mixed answers must be retried, never edited
into consent. Existing regression tests verify held answers, stale-review rejection,
exactly-once acceptance, silence/noise rejection and stop-request precedence.
Hands-free background-speaker consent prevention is **not** claimed or accepted.

## Matched performance measurements

Same fictional introduction, Helena 1.15x, 10 uncached requests, one reused HTTP
client in each run, with a cold request included:

| Provider metric | Before cleanup median / p95 | After cleanup median / p95 |
|---|---:|---:|
| First playable WAV, ms | 490.20 / 2116.41 | 470.58 / 1538.30 |
| First raw byte, ms | Not captured | 413.27 / 1398.79 |
| Full synthesis, ms | See preserved samples | 2989.71 / 3898.68 |

10/10 requests succeeded after cleanup. Samples are small; nearest-rank p95 is
the maximum. Network conditions/time differ: do not attribute these differences
causally to the code changes. No actual microphone-to-speaker median/p95 is yet
available. Provider generation, physical endpointing, STT finalization, engine
processing, browser decoding and output are separate measurements.

The actual UI scheduler's matched jitter fixture still yields zero gaps with the
preserved 80 ms cushion and rejects stale generations. The earlier pre-cushion
baseline was 45 ms gap / 8 ms initial lead; this cleanup keeps **0 -> 0 ms gaps**
and **80 -> 80 ms initial lead**. No buffering or timeout increase was used.
Synthetic checks cover decode delay, cancellation during decode, stop/reset,
completion acknowledgments and stale source rejection. Physical unexpected
interruptions and clipping are not yet ruled out.

## One physical browser acceptance procedure

From the repository PowerShell terminal:

```powershell
.\.venv\Scripts\python.exe -m scripts.run_helena_demo
```

Open http://127.0.0.1:8381/test. Use consenting internal testers and fictional
answers. Enable optional diagnostics before Start; keep device, distance, speaker
volume, AEC/NS and AGC settings fixed. Start with Stable/Bot-First/Full Duplex.

1. Run identical dialogue in quiet, fan/AC, keyboard and office-noise conditions.
   Repeat each with Quiet in a new session. Include normal and quiet speech,
   short yes/no, long sentences and pauses within sentences. Do not enable GTCRN
   automatically. Keep at least 20 voiced turns per condition and retain sample
   counts with median/p95; separate cached from uncached turns.
2. Capture actual AEC/NS/AGC settings (null means unreported), RMS/peak/clipping,
   noise estimate, VAD transitions, frame count/age, provider bytes and STT counts.
   Requested settings or HTTP 200 do not establish capture quality.
3. Compare stage timings separately: local gate end; Nova finalization/endpoint
   fields; engine processing; TTS first-byte and first-playable; decode-ready delay;
   first scheduled output and browser speech-to-playback median/p95. Do not sum
   timestamps from different clocks. Raw provider byte and VAD timings are not
   physical acoustic measurements. Record missing fields as unknown.
4. Test silence and non-speech noise with no participant answer. Any state advance
   is failure. For unrelated background speech, enable push-to-talk and review
   every answer before proceeding. Never accept a transcript belonging to someone
   else. Stop hands-free testing if unrelated speech advances a question or consent.
5. Interrupt Lisa with clarification, refusal, withdrawal and opt-out in separate
   sessions. Old playback must stop without returning. Stops must bypass review;
   ambiguous speech cannot grant consent. Confirm one state advance per accepted
   answer, no repeated introduction and no skipped question. Test User-First too.
6. After every response, check continued frame delivery and the listening state.
   Record heard gaps separately from queue-underrun counters. On a stall, copy
   diagnostics before End and again afterward for closure code/reason. Resume a
   suspended AudioContext only; do not Reset to conceal a stall.

Pass only if initial/final words are heard, speech remains clear at 1.15x, no stale
or unexpected playback occurs, all stop requests prevail, no unintended answer or
consent advances, and capture/cleanup remain healthy. Record failures rather than
claiming a pass from energy or gate metrics. Review/PTT testing does not certify
hands-free speaker discrimination. The approximately one-second response target
remains a measured objective, not a guarantee.

## Reproduce automated checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v -s tests
Get-ChildItem tests/*.cjs | ForEach-Object { node $_.FullName }
.\.venv\Scripts\python.exe -m scripts.benchmark_helena_speed --performance-samples 10
.\.venv\Scripts\python.exe -m scripts.benchmark_quiet_speech --runtime-profiles phase9 quiet_speech experimental --case-names hello_1 no_1 yes_1 hello_0.01 yes_0.01 very_slow_0.003 slow_quiet_office_10dB hello_quiet_office_0dB pause_1.2_0.01 silence_0.03 fan_0.03 keyboard_0.03 office_0.03 background_0.1 overlapping_speech echo_blocked echo_duplex --recognize
```

Evidence is in ignored `scratch/helena-final-regression.txt`,
`scratch/helena-final-focused.txt`, `scratch/helena-final-stress.txt`,
`scratch/quiet_review/runtime_profiles.json`, and
`scratch/helena-speed/performance{,-before-cleanup}.json`.
The provider command sends only the fixed fictional introduction with the
existing server-side key. No personal conversations are captured by these tools.

## Files changed in this cleanup

- `voicebot/config.py`, `voicebot/response_generator.py`, `voicebot/state_machine.py`: restore disclosure while preserving demo wording/flow.
- `voicebot/demo_tts.py`, `voicebot/session.py`, `voicebot/web_ui.py`: per-request first-byte diagnostic, demo scoped.
- `scripts/benchmark_helena_speed.py`: first-byte measurement.
- `scripts/benchmark_quiet_speech.py`: matched runtime-profile/fixture selection.
- `tests/test_helena_demo.py`: first-byte/cache assertions.
- `tests/ws_test_support.py`, `tests/test_ws_deadlines.py`: new bounded test client and cleanup regressions.
- `tests/test_stress_and_bargein.py`, `tests/test_voice_and_api.py`, `tests/test_phase7_fragmentation_and_turns.py`: adopt bounded WebSocket test client.
- `docs/helena-final-acceptance.md`, `docs/helena-performance-review.md`: consolidated results and supersession link.

Rollback activation: Ctrl+C in the demo terminal only. Preserve the uncommitted
working tree; revert reviewed hunks only, not entire files. No production service
needs restart or rollback. Recovered gateway SHA256 remains
`03072d29c16c3cacd4e199066c0953bf3baddca5208dfa967b5a84d3c4fbc0a5`.
