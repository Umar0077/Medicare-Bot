# Browser Quiet Speech Mode — physical A/B testing

Quiet Speech is an **optional experimental browser profile**, not the new default.
The `/test` page defaults to **Stable (Recommended)** on every page load. Choose
**Quiet Speech (Experimental)** deliberately before starting a session. The existing
Browser Native and Phase 10 experimental options remain available for compatibility;
they are not part of this comparison. No experimental selection is stored or restored.

## Configuration and isolation

| Setting | Stable | Quiet Speech |
|---|---|---|
| Silero onset / closing probability | 0.70 / 0.35 | unchanged |
| Onset confirmation / trailing end | 128 / 416 ms | unchanged |
| Pre-roll | 300 ms, rounded to 320 | 448 ms |
| VAD-input gain | none | target RMS 0.02, bounded 1–8×, input clipped ±0.99 |
| Forwarded PCM gain | none | target RMS 0.02, bounded 1–8×, PCM16 saturation |
| Low-probability audio during open gate | zeroed after first 64 ms | original continuous PCM with bounded gain |
| Browser echo cancellation / noise suppression | requested on | requested on |
| Server GTCRN / extra denoising / foreground filtering | off | off |

Gain is frame-local, with no cross-session gain accumulator. Silero still decides
speech; louder noise alone does not open the gate. Browser suppression and echo
cancellation occur before server processing and remain requested. Check actual
device settings because the browser/device may not honor every constraint.

The selector is disabled while starting/running a session. **End Session** unlocks
it immediately; choose Stable and start a new session. Reset Conversation is not
a profile switch. Server-side checks reject transitions into or out of Quiet Speech
after session configuration and reject Quiet Speech on non-browser transports.
Each session receives fresh settings and microphone buffers. Stable ignores stale
experimental options; thresholds, gain caps and continuity cannot leak back into it.
Mute, playback/echo blocking, reset and push-to-talk behavior remain in the existing
ordered microphone path. Existing voice, rate, providers, scripts and consent
safeguards are unchanged. No telephony configuration or architecture was modified.

## Diagnostics on the page

- Active pipeline and gate state; Silero probability, onset/end thresholds, gain cap
  and pre-roll for Quiet Speech.
- Raw / processed RMS, noise floor and forwarded / blocked / provider byte counts.
  These are levels and counters, not speech accuracy scores.
- Latest final transcript plus existing Incomplete Detected and continuation
  diagnostics. Compare the **actual first words** against what you said. Incomplete
  Detected is a linguistic turn-completion heuristic, not proof of completeness.
- Speech end → browser playback start, labeled as a browser output timeline
  estimate, and existing endpoint/response latency fields. A missing value is not
  zero latency. Profile-specific diagnostic text clears when starting a new session.

## Physical A/B protocol

1. Use the existing local `/test` interface. Keep the same browser, input device,
   microphone distance, room, voice/rate, provider, conversation mode and AGC
   setting for both profiles. Confirm actual echo cancellation/noise suppression
   settings. Record the selected device and whether a headset is used.
2. Begin with **Stable (Recommended)**. Use synthetic answers only. Say “Hello”,
   “Yes”, “No”, “B”, and “I have Medicare Part A and Part B and I am seventy four
   years old.” Repeat at normal and comfortable quiet volume, then speak the long
   answer slowly. Include pauses after “I have” at roughly 250, 700 and 1200 ms.
3. Record each final transcript verbatim, whether initial words were preserved,
   whether the bot responded before you finished, and displayed response latency.
   Also record VAD/gate behavior and raw/processed levels for a missed utterance.
4. End Session. Select **Quiet Speech (Experimental)** and start a new session.
   Repeat the same phrases and conditions. Do not change capture AGC or other
   experimental controls at the same time. Repeat the A/B pair several times,
   alternating order to reduce learning and device-position effects.
5. Compare silence, fan and keyboard noise at the same level. Count unintended
   gate openings and unintended responses separately. Test background speech and
   overlap separately from non-speech noise; the bot cannot identify the intended
   speaker from VAD alone.
6. Check playback echo protection, mute/unmute and the configured interruption
   mode. Repeat a short set in Bot-First and User-First modes. Keep the same mode
   within each A/B pair. Do not interpret deliberately blocked turn-taking audio
   during bot speech as a missed utterance.
7. Keep Quiet Speech only for controlled testing. Switch back to Stable if normal
   speech worsens, initial words disappear, noise triggers responses, the bot
   interrupts continuing speech, or response delay becomes unacceptable. Reloading
   the page also restores Stable. No source rollback is needed.

Suggested observation table:

| Profile / mode | Device / distance / environment | Phrase / volume / pause | Final transcript | Initial words intact? | Premature reply? | Latency ms | Unintended openings / replies |
|---|---|---|---|---|---|---|---|
| Stable | | | | | | | |
| Quiet Speech | | | | | | | |

Do not infer accuracy from raw loudness or a green speech indicator. End-to-end
provider tests occur only when the operator starts the existing configured browser
session. Existing regression cases attempted provider fallback connections that
failed locally. The final regression run explicitly blocks external DNS and socket
connections; no successful external provider connection or physical recording was
used as development evidence.

## Known limitations and evidence boundary

The prior identical-fixture experiment reduced misses from 23 to 2 and eliminated
initial nonzero-sample loss in 53 detected spans. Its offline Vosk WER improved
from 53.49% to 30.56%, with no extra gate-confirmation or endpoint wait. Those are
**historical offline results**, not new physical microphone or Deepgram results.
Two short words mixed with 0 dB office noise remained undetected, and a normal-volume
transcript lost an additional word. Background speakers can still be recognized.
Complete PCM does not guarantee a complete transcript. Continuous forwarding and
gain may change provider recognition and throughput even when gate timing is equal.

This release intentionally enables controlled opt-in testing despite those known
limitations, as authorized; it does not promote the profile to Stable. See
`initial-word-review.md` and `initial-word-results.json` for the prior measurements.

## Exact files in this change

Final verification: **267 Python tests passed in 104.494 seconds**, including all
260 existing tests, seven new profile tests and all six browser transport parity
tests. All five existing JavaScript suites plus the new Quiet Speech UI suite
passed. The final Python run blocks external DNS/socket connections. The new
runtime was checked against the already-tested candidate on representative quiet,
slow, paused, noise and blocked-echo fixtures, without a new optimization cycle.
Physical/device performance remains pending. Structured results are in
`quiet-speech-browser-results.json`; raw logs are in `scratch/quiet_mode/`.

- Modified `voicebot/smart_mic.py`: isolated Quiet settings, bounded VAD/output gain,
  continuous PCM option and profile telemetry; Stable defaults unchanged.
- Modified `voicebot/browser_transport.py`: browser-only capability marker.
- Modified `voicebot/session.py`: enforce browser-only selection and between-session
  Quiet transitions; prevent calibration from entering the fixed Quiet profile.
- Modified `voicebot/web_ui.py`: labeled opt-in selector, session lock/unlock,
  limitations, diagnostic settings and fresh-session diagnostic reset.
- Added `tests/test_quiet_speech_profile.py`: seven profile, gate, isolation,
  runtime-parity and endpoint tests.
- Added `tests/quiet_speech_ui.cjs`: actual page logic with mocked devices, testing
  selection, AEC/NS, diagnostics, session lock, return to Stable and reload default.
- Added this document and `quiet-speech-browser-results.json` for validation results.

Backup and original hashes are in `scratch/quiet_mode/baseline.zip` and
`scratch/quiet_mode/hashes.json`. Do not reset the repository or discard pre-existing
uncommitted work. Source-level rollback should restore only these four runtime
files from this cycle's backup, after comparing any subsequent user edits.
