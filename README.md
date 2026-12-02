# Lisa — Medicare AI Voice Bot Prototype

**Shared session extraction (local Phases 0–2):** the browser endpoint now delegates
to `ConversationSession` through `BrowserTransport`; the browser protocol and audio
defaults are unchanged. See [the implementation and verification report](docs/shared-session-phases-0-2.md).
An isolated local telephony simulation foundation is now implemented. Production
telephony and call control remain unimplemented and disabled. See the
[implemented architecture](docs/telephony-architecture.md),
[test and benchmark results](docs/telephony-acceptance.md),
[local startup instructions](docs/telephony-operations.md), and
[unresolved compatibility requirements](docs/telephony-compatibility.md).

Run a synthetic scenario with
`.\.venv\Scripts\python.exe -m telephony --sessions 1 --scenario optout`.
This uses fake providers and in-memory media; it cannot initiate a telephone call.

The confirmed target is Asterisk 18 with VICIdial 2.14-934a / build 250103-0843,
bot ingress 79791 and closer 25003. The 49 supplied remote-agent identifiers are
inventory, not verified capacity. See the [environment update and validation
report](docs/telephony-environment-update.md). Actual activation remains disabled.

Latest verification: [consolidated local readiness review](docs/telephony-integration-readiness.md),
[read-only administrator evidence checklist](docs/telephony-admin-evidence.md), and
[isolated synthetic lab acceptance plan](docs/telephony-isolated-lab-acceptance.md).
These documents do not authorize external integration or real calling.

A low-latency, deterministic, state-driven Medicare conversation prototype built with **FastAPI**, **WebSockets**, **Deepgram Streaming STT (Nova-3 & Flux)** with optional **Vosk** offline fallback, **OpenRouter LLM**, and a modular **Dynamic TTS** architecture.

**Current microphone default: Phase 9 Stable.** The [Phase 10 hotfix report](#phase-10-hotfix--restore-phase-9-stable) supersedes the earlier experimental defaults. Physical microphone acceptance is pending; synthetic test success is not hardware acceptance.

The user subsequently reported that Stable works significantly better on the physical microphone. The [background-speaker hotfix](#targeted-hotfix--background-speaker-interference) preserves that baseline and adds device selection, optional platform isolation, stronger Push-to-Talk, and optional transcript review. Physical acceptance of these new controls remains pending.

**Current local conversation default: Bot-First.** The [December 2 refinement report](#minor-refinements-and-bot-first-local-startup) describes the readiness checks and exactly-once introduction. User-First remains selectable and persisted. The microphone settings remain unchanged after candidate refinements failed to establish an end-to-end latency benefit.

> **Compliance & Prototype Notice:** This repository is restricted to **authorized browser-based testing and isolated local simulation with synthetic participant data**. Live outbound telephony, dialing, and lead forwarding are disabled. Screening rules remain disabled for real-world use until reviewed and approved by the responsible compliance team.

---

## Architecture Overview

1. **Deterministic Conversation Engine (`voicebot/state_machine.py`)**
   - Three primary stages: **Greeting & Purpose**, **Medicare Part A/B Confirmation**, and **Age Confirmation**, followed by **Internal Screening** and separate **Transfer Consent**.
   - 17 explicit conversation states (`SESSION_INITIALIZED` through `CALL_COMPLETED` / `ERROR_RECOVERY`), including silent user-first startup.
   - Global intent handling (`DO_NOT_CALL`, `END_CONVERSATION`, `NOT_INTERESTED`, `REPEAT_REQUEST`, `IDENTITY_QUESTION`, `PURPOSE_QUESTION`, `CORRECTION`, `HOLD_REQUEST`, `HUMAN_AGENT_REQUEST`).
   - `[TRANSFER]` is emitted only after explicit affirmative consent and validated screening, and is never spoken aloud.

2. **Configurable Campaign Screening Engine (`voicebot/screening.py`)**
   - Separate Python module evaluating age (65–85 inclusive), confirmed Part A/B/Both, optional voluntary disability-related Medicare under 65, and approved low-income pathways.
   - Uncertain or incomplete cases route to `MANUAL_REVIEW`.

3. **Speech Recognition (`voicebot/stt.py`)**
   - **Primary (`DeepgramStreamingClient` — Nova-3)**: `wss://api.deepgram.com/v1/listen` (`16000 Hz` `linear16` mono, `endpointing=350`, `utterance_end_ms=1000` minimum step size, Medicare keyterms, multi-segment `is_final` + `speech_final` / `UtteranceEnd` accumulation, and `KeepAlive` frames).
   - **Turn-Detect (`DeepgramFluxClient` — Flux)**: Separate `wss://api.deepgram.com/v2/listen` client (`model=flux-general-en&encoding=linear16&sample_rate=16000`) with native `TurnInfo` (`EndOfTurn`) deduplication, `ForceEndTurn`, and silent PCM16 keepalive.
   - **Strict Diagnostics & Fallback**: Optional offline `VoskModelManager` fallback (`vosk-model-small-en-us-0.15`), plus **Strict Deepgram Mode** (`STT_STRICT_DEEPGRAM=true` or UI toggle) that surfaces HTTP handshake errors and Deepgram request IDs without falling back to Vosk.

4. **Dynamic Custom & Synthetic TTS (`voicebot/tts.py`)**
   - Modular `TTSProvider` interface (`EdgeTTSProvider` default licensed synthetic voice + `CustomHTTPTTSProvider` for authorized custom voices).
   - Separate `voice_a` and `voice_b` profiles, strictly gated by `CUSTOM_VOICE_AUTHORIZED=true` and an approved `voice_id`.
   - Dynamic text-to-speech synthesis only — **no prerecorded call playback**.
   - Automatic fallback to the configured synthetic voice (default `en-US-EmmaNeural`) and local WAV chime on failure.

5. **Browser Testing Console (`/test`) & Monitoring**
   - Live state, transcript, latency, screening, transfer consent, and error telemetry.
   - Controls for Start, End, Reset, Mute Mic, Stop Playback, Text Testing, Audio-File Streaming, and Voice Settings preview.
   - `/health`, `/ready`, `/metrics`, `/voices`, `/voices/preview`, and token-protected `/campaign`.

---

## Local Startup

```powershell
# 1. Copy environment template and configure values
copy .env.example .env

# 2. Activate virtual environment & install dependencies
.\.venv\Scripts\activate
pip install -r requirements.txt

# 3. Start the server
python main.py
```

Open `http://localhost:8080/test` in your browser.

---

## Ubuntu 24.04.4 LTS Deployment (2 vCPU, 6 GB RAM, No GPU)

```bash
sudo apt-get update && sudo apt-get install -y python3-venv python3-pip
python3 -m venv .venv
source .venv/bin/activate
pip install --no-cache-dir -r requirements.txt
cp .env.example .env
# Edit .env with COMPANY_NAME, CAMPAIGN_ADMIN_TOKEN, and optional OPENROUTER_API_KEY
uvicorn main:app --host 0.0.0.0 --port 8080 --workers 1
```

> Use `--workers 1` so the shared Vosk model is loaded once in memory (~40–150 MB RSS for the small model) while asyncio handles concurrent WebSocket sessions.

---

## Running Automated Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Phase 8 local repair and verification — 2026-11-30

### What this project is

Lisa is a Python/FastAPI Medicare conversation **prototype**. The single-page browser console captures mono audio, resamples it to 16 kHz PCM16, and exchanges audio and control messages over `/ws/{client_id}`. Deepgram Nova-3 or Flux transcribes audio; optional Vosk provides offline STT. A deterministic state machine collects coverage/age, applies synthetic campaign screening, and separately asks for transfer consent. OpenRouter is optional assistance for ambiguous language. Edge TTS generates Lisa's speech, with an optional authorized custom HTTP voice provider.

`[TRANSFER]` and `[DROP]` are control signals. They do not place telephone calls, connect an insurance agent, or forward leads. Session history, campaign changes, metrics, and DNC flags are in memory; there is no persistent CRM, call routing integration, or durable suppression database. The old in-house deployment plan, Piper ONNX files, and `mock_dialer.py` describe an earlier architecture; they are not the active browser audio path. The old mock dialer expects raw Piper audio, whereas this server sends encoded speech audio.

### Reproduced causes

The original live synthetic probe reproduced a **4,281 ms speech-end-to-client-audio wait while the UI showed 891.2 ms**. Another case took 3,954 ms while displaying 861 ms. Five of six baseline sessions produced audio within the probe's five-second trailing-silence window; one did not.

The principal startup defect was **two serial Deepgram connections**: the endpoint started one using environment defaults, then the browser configuration frame waited for it and could immediately replace it with a second connection using the UI settings. The first readiness notification was therefore premature. The receiver stopped consuming microphone frames during these waits. During provider replacement, the old provider label could also remain active briefly while the client was already closed. Server logs showed two Deepgram connection IDs per session in the affected runs. The revised startup lets the initial browser configuration select the first connection, retains a short fallback initialization for legacy clients, and keeps reconfiguration off the receive loop.

Other verified defects:

- The old total latency started after STT completion, then added an RMS-derived endpointing estimate. Room noise above the hard-coded RMS 140 threshold could continually advance that estimate, hiding the earlier queue/connection wait.
- Utterance duration was time since `SpeechStarted` until finalization. A stale onset reproduced **7,500 ms** for a short greeting. Nova-3 duration now uses recognized word start/end offsets; missing timing is not inferred from old VAD events.
- Browser `playback_started` was sent when audio was scheduled, before the scheduled audio-clock time was reached. Completion acknowledgments were not generation-validated, and a gap between streamed chunks could prematurely signal playback completion.
- A continuation timer could expire while the next phrase's PCM was arriving but its interim transcript had not yet arrived. Live paused speech reproduced responses before speech ended. The timer now respects recent incoming speech as well as provider events.
- Startup, session creation, and configuration could request duplicate prewarm batches. They now share one prewarm task per voice/rate combination.

The exact identity phrase `Hello. Who's this? What?` and `I can't hear you` already worked in direct text tests at the start of this repair. Those existing handlers were retained; curly-apostrophe identity recognition, explicit unrecognized-audio handling, technical-counter recovery, and terminal-outcome consistency were corrected. The observed stale-turn path could still cause the wrong question to be answered despite valid text handlers.

### Timestamped evidence

Times below are elapsed milliseconds within each probe's own monotonic client clock; timestamps from different runs are not subtracted.

| Event | Before, 400 ms endpointing | After startup repair, 400 ms endpointing |
|---|---:|---:|
| First provider-ready notification | 2,375 | 1,657 |
| Synthetic input speech ended | 3,156 | 2,469 |
| Final user transcript reached client | 7,437 | 3,532 |
| First response audio reached client | 7,437 | 3,532 |
| Measured speech-end-to-audio-arrival | 4,281 | 1,063 |
| Old displayed total | 891.2 | Not reported without playback evidence |

Evidence files:

- [Original live baseline](scratch/phase8_before_live.json)
- [Startup-repair trace, including server pipeline events](scratch/phase8_after_v2_live.json)
- [Latest six greeting measurements](scratch/phase8_verified_live.json)
- [Long-sentence failure before the continuation repair](scratch/phase8_long_live.json)
- [Same long-sentence cases after repair](scratch/phase8_long_fixed_live.json)
- [Ten cold/warm TTS cache comparisons](scratch/phase8_tts_comparison.json)

Intermediate `after` and `final` probe files are retained as development evidence, not substituted for the latest `verified` results.

### Latest measured performance

These are **synthetic real-provider WebSocket measurements**, not browser audibility or physical microphone measurements. The probe streams at real time, records the known synthetic speech end and first received audio, and uses transport acknowledgments rather than playing audio.

| Endpointing setting | First session | Second session |
|---|---:|---:|
| 300 ms | 906 ms | 1,578 ms |
| 400 ms | 1,000 ms | 1,890 ms |
| 500 ms | 1,172 ms | 1,063 ms |

Median arrival latency fell from **3,954 ms** among the five responding baseline sessions to **1,117.5 ms** across all six latest sessions. Four of six latest cases exceeded 1,000 ms. These small samples do not establish an SLA or justify changing the user's endpointing selection automatically.

The paused long-sentence cases used 700 ms between `I have` and `Medicare Part A and Part B`, and between `I am` and `seventy four years old`. Before the timer repair, responses arrived 172/94 ms **before** synthetic speech ended. After repair, each produced one combined user transcript and one response, arriving **985/953 ms after** speech ended.

Ten consecutive fresh-TTS-manager cold/warm cache comparisons measured first valid cold audio at **1,453–1,797 ms**, median **1,531 ms**. Warm retrieval was below the measured timer resolution in eight cases and 16 ms in two. These are TTS component timings only. They are not complete response latency or ten application/browser cold-start comparisons. An uncached full voice turn may exceed the 1–2 second target once STT and transport are included.

### Pipeline changes

- Bounded microphone send queue and bounded startup buffer, queue-age/drop telemetry, separate STT sender, background provider initialization, and no turn lock held across LLM/TTS/playback waits.
- Session/connection epochs, monotonic generation IDs, cancellation of pending LLM/TTS work, generation-tagged playback, and rejection of callbacks from expired connections.
- Pre-playback continuation merges preserve collected facts. Identity/hearing questions do not erase an already confirmed coverage/age answer. Reset invalidates pending work and clears queued audio/utterances.
- Stable final short answers can use a bounded silence-confirmed fallback without waiting for the entire UtteranceEnd window. `speech_final` completes immediately; trailing empty/end events cannot replay the same buffer. New interims or speech activity cancel a pending short fallback. `Neither` is treated as a complete standalone answer.
- Longer incomplete clauses retain contextual continuation time. Recent meaningful PCM prevents the timer from firing before delayed STT events. Sustained new speech can cancel a pending reply before playback begins.
- At most two automatic recovery attempts per session; Strict Deepgram mode never silently falls back to Vosk. Normal stream closure now reports disconnection as well as exceptional closure.
- Coalesced prewarm batches prioritize greeting sentences. Existing Emma voice, selected rate, pronunciation transformations, optional Flux, disclosure, consent, opt-out handling, and user-first mode remain.

### Latency meaning and limitations

Backend traces use `time.monotonic()` and carry session, turn, generation, and listening-epoch context. STT audio offsets are mapped to timestamps of the actual chunks, including chunks buffered before connection. Browser audio-frame metadata carries its own capture timestamp; Nova-3 word-end offsets map back into that browser clock. The browser subtracts that browser speech-end timestamp from its playback-start estimate using `performance.now()`. It never subtracts an absolute server clock value from an absolute browser clock value.

The browser waits for its audio clock to reach the scheduled start plus reported output latency before sending `playback_started`. This is an **output-timeline estimate**, not physical speaker loopback. Where provider word timing is unavailable, the browser uses a labeled local speech-activity estimate. Backend `server_eos_to_audio_ms` remains separate from the browser total. Without playback evidence, total latency stays null rather than displaying cache time as a total. Startup connection time remains visible separately in the trace.

Playback completion requires both the matching generation's `audio_end` marker and drained browser sources/decodes. Cancellation invalidates delayed decodes and scheduled start callbacks. The file-streaming console now sends 250 ms audio chunks at 250 ms pacing rather than its previous 120 ms pacing.

### Validation and remaining acceptance work

- **94 Python tests passed**, including all 41 existing tests and 53 new Phase 8 tests. [Full output](scratch/phase8_suite_final.txt).
- The existing WebSocket integration test now waits for actual bot transcript events rather than treating an arbitrary telemetry frame containing the bot's name as a greeting. Its intended conversation assertion remains intact.
- New tests exercise real asynchronous endpoint scheduling with controlled providers: delayed TTS, PCM while processing, late interims, cancellation before playback, final-without-interim cancellation, reset, old playback acknowledgments, bounded backlog, idle timeout, bounded reconnect, expired-connection events, retained facts, and opt-out.
- Repeated greetings separated by **500, 1,000, 2,000, 3,000 and 4,000 ms** were tested with controlled pending synthesis. Each produced one relevant response rather than queued introductions. These are async provider simulations, not real-browser stress runs.
- [JavaScript playback tests](tests/phase8_browser_unit.cjs) execute the page's actual playback functions with a simulated audio clock: delayed decode/output, same-clock elapsed time, stream-end gating, stale generation rejection, decode cancellation and reset isolation all pass.
- **Real browser playback timing, ten browser/application cold-warm startup comparisons, real-browser repeated-greeting stress, and physical microphone verification are NOT completed.** The in-app browser timed out connecting to the Windows loopback app. Windows Computer Use then stopped because it could not determine the current browser URL confidently enough to enforce policy. No browser-policy bypass was attempted.
- The previously reported specific Deepgram 1011 incident was not reproduced. Keepalive behavior and bounded recovery are covered, but there is no evidence attributing that historical incident to one exact cause.
- Short-answer latency targets are not consistently met; browser audible latency and uncached full-turn targets remain unverified. Long live cases are encouraging but cover only two synthetic phrases. Full-duplex echo behavior still needs physical testing.

### Files and local commands

Modified runtime sources: `main.py`, `voicebot/stt.py`, `voicebot/tts.py`, `voicebot/nlu.py`, `voicebot/state_machine.py`, `voicebot/turn_completion.py`, `voicebot/web_ui.py`. Added `voicebot/timing.py`. Added `tests/test_phase8_realtime.py` and `tests/phase8_browser_unit.cjs`; updated `tests/test_voice_and_api.py`. Added local probe scripts and JSON evidence under `scratch/`. Test execution also regenerates the existing matrix-result JSON files. No `.env`, production configuration, deployment, dialer integration, or selected voice was changed.

From the project directory, use the existing virtual environment and existing `.env`:

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8080
# Open http://127.0.0.1:8080/test; Start Session remains silent until you speak.
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node tests/phase8_browser_unit.cjs

# Optional authorized synthetic network probes (uses existing Deepgram/Edge TTS):
.\.venv\Scripts\python.exe -m scratch.phase8_live_probe 8080 verification
.\.venv\Scripts\python.exe -m scratch.phase8_live_probe 8080 long_verification
.\.venv\Scripts\python.exe -m scratch.phase8_tts_comparison
```

Use synthetic participant data only. Do not overwrite your existing `.env` with the template to run these commands.

## Phase 9 — Smart Microphone implementation and measured results

This is a **local conversational prototype**, with the existing Lisa identity, company configuration, Emma voice, speaking rate, Nova-3/Flux support, conversation engine and consent/opt-out handling retained. The browser still captures audio locally while waiting. Only accepted speech windows leave the local Python process for cloud STT. Turning Smart Microphone off deliberately restores the continuous path for comparison. No deployment or outbound calling was performed.

### Findings and processing path

Code inspection confirmed that the old browser forwarded every PCM frame and that backend RMS above 380 extended speech activity and could cancel a pending response. The reported RMS of 1595 is therefore sufficient to affect that path even without useful speech. Requested AGC was previously on; whether the physical device actually applied it, and whether room echo contributed, could not be verified. The reported physical-microphone symptom is **not fully diagnosed acoustically**.

```mermaid
flowchart LR
  A[Browser capture: AEC and native noise suppression] --> B[PCM16 mono at 16 kHz]
  B --> C[Local per-session Silero ONNX VAD]
  C --> D[Adaptive gate and pre-roll]
  D --> E[Ordered accepted audio and finalization]
  E --> F[Deepgram Nova-3 or Flux]
  F --> G[Existing complete-turn engine]
  G --> H[Existing TTS and generation-tagged playback]
```

- Silero v5.1 runs on ONNX Runtime CPU, using 512-sample / 32 ms frames, 64 samples of model context and independent recurrent state for each session. The shared model file is checksum-verified; its MIT license and source/hash are in `assets/silero/`. Inference runs outside the asyncio event loop. A runtime/model error closes the gate instead of falling back to amplitude-only forwarding.
- Defaults: start probability **0.70**, continuation/end threshold **0.35**, **128 ms** consecutive speech confirmation, requested 300 ms pre-roll rounded to **320 ms**, and **416 ms** trailing silence. The first 64 ms of the tail retains captured sound; subsequent tail frames are controlled zeros. Each gate opening has an utterance ID and epoch. Pre-roll is sent once and cleared after completion/reset.
- Six gate states are exposed. Noise-floor adaptation uses only high-confidence non-speech outside an active/candidate utterance. Quiet speech has no mandatory amplitude cutoff. Optional close-talk mode adds an energy-to-noise-floor condition; it does not identify the speaker.
- Long stationary fan noise exposed a real failure: without recurrent-state refresh, the short word after 30/60 seconds was missed. Refreshing model state after 2.048 seconds of sustained high-confidence non-speech fixed those live cases, without resetting pre-roll or the noise estimate. This is covered by a real-model regression using synthetic audio.
- Browser AEC/native suppression are requested on; AGC is separately selectable and defaults off. The interface reads `MediaStreamTrack.getSettings()` and displays actual values or Unknown. These are requested defaults, not a measured winner on the user's hardware.
- Optional **experimental spectral Wiener attenuation** operates on 16 kHz / 512-sample frames, learns only non-speech noise and limits attenuation to avoid aggressive stacking. It is **not RNNoise** and is off by default. Native browser suppression operates upstream of resampling; the optional local stage operates afterward. It showed no recognition benefit on the selected live samples. Browser-native suppression versus this stage remains unmeasured because real-browser access was blocked.
- Nova receives ordered accepted PCM, a controlled silent tail, then v1 `Finalize`; `from_finalize` finals flush accumulated segments. It also receives initial controlled 100 ms silence and idle text KeepAlive at four-second intervals. Flux retains its separate `ForceEndTurn` and controlled-silence keepalive path. Neither path reconnects for every utterance. Existing bounded recovery and Strict Deepgram behavior remain.
- Timestamped final transcripts use audio timestamps for deduplication: two new timestamped “yes” answers are not discarded merely because the text matches. Local gate closure never directly creates a conversation turn. Empty trailing finalization events cannot replay a cleared transcript buffer.
- Incomplete fragments retain Phase 7 continuation handling. A newly closed gate supplies a bounded two-second wait for its delayed provider final before an older fragment's continuation timer may expire. Timestamped arrival releases that wait; explicit stop/opt-out remains immediate. This fixed an observed two-response split on the optional-denoiser paused sentence.
- Turn-taking blocks capture during **reported playback**, plus a configurable 100–600 ms echo tail (250 ms default). Playback start invalidates queued capture. TTS generation alone does not block participant speech. Full duplex requires at least 0.90 probability and 256 ms onset evidence, but cannot reliably distinguish another speaker or uncancelled echo. Headphones/physical echo tests remain pending. Optional push-to-talk provides deliberate gating; releasing it emits a silent tail and one finalization.
- Mute/reset discards queued capture and invalidates in-flight gate work. Muting stops browser transmission; already accepted provider audio can still finish recognition. Bounded queues report overflow. The local PCM stream remains memory-only; benchmark fixtures contain synthetic speech only.

Protocol references: [Silero v5.1 wrapper](https://raw.githubusercontent.com/snakers4/silero-vad/v5.1/src/silero_vad/utils_vad.py), [Deepgram Finalize](https://developers.deepgram.com/docs/finalize), [Deepgram KeepAlive](https://developers.deepgram.com/docs/audio-keep-alive), and [Deepgram initial-audio troubleshooting](https://developers.deepgram.com/docs/stt-troubleshooting-websocket-data-and-net-errors). RNNoise was considered from its [official implementation](https://github.com/xiph/rnnoise); no native RNNoise binary was installed or claimed.

### Reproducible noise benchmark

[Benchmark implementation](scratch/phase9_benchmark.py), [full measured JSON](scratch/phase9/benchmark.json), and [onset investigation](scratch/phase9_onset_diagnostic.py). Seed 109; authorized synthetic Emma speech; deterministic modelled fan, AC, traffic, typing, clicks and tonal music proxies. These are **not recordings of real rooms, real traffic, or commercial music**. Background conversation is separately synthesized speech. Gains 0.15/1/2 and SNRs 20/10/0 dB cover quiet/normal/loud speech. Speech boundaries are synthesis-padding estimates, not human phoneme labels.

There are **224 cases per configuration, 448 total**, with and without the extra denoiser. They include yes/no/hello/B, a longer sentence, 250/700/1200 ms mid-sentence pauses, 10/30/60-second noise intervals and Lisa-like synthesized echo mixed with fan noise. Echo blocking is simulated from playback state; it is not a physical AEC measurement.

| Measurement | Neural gate, extra denoiser off | Extra denoiser on |
|---|---:|---:|
| Non-speech-only false openings: silence/fan/AC/typing/clicks/traffic/music, 700 seconds | 0 | 0 |
| Captured audio forwarded during those 700 seconds | 0 bytes | 0 bytes |
| Missed speech spans | 5 / 201 (2.49%) | 5 / 201 (2.49%) |
| Clean quiet/normal/loud speech accepted | 15 / 15 | 15 / 15 |
| Synthetic background-conversation openings across 10/30/60 s | 31 | 31 |
| Clean-speech onset detection from approximate boundary | 152 ms | 152 ms |
| Gate tail from last VAD-voiced frame | 416 ms | 416 ms |

All five misses occurred at **0 dB SNR**: two “no” traffic cases, two quiet “hello” fan/traffic cases, and one quiet “B” traffic case. Silero scores the browser-processed input before the optional local DSP, so identical gate decisions across these two modes are expected by design; the live transcription comparison evaluates the optional DSP's effect. Among accepted spans, approximate clipping was 24 ms at the start of loud long speech with 0 dB traffic, 1.4 ms at the end of quiet B with 10 dB typing, and 1.2 ms at the second fragment's start with a 250 ms pause. Other accepted spans had zero estimated boundary clipping. These estimates do not certify phoneme preservation.

The continuous baseline would forward 22,400,000 PCM bytes during the same 700 seconds. Gate counters exclude provider initialization/keepalive control silence; zero cloud capture does not mean zero network traffic. Pre-roll can intentionally carry up to 320 ms of nearby background sound. Ordinary background people remain speech to VAD. The echo cases report both blocked and deliberately unblocked behavior in the JSON; blocking during reported playback forwards no echo capture.

Final benchmark process measurements were approximately **64.3 ms CPU per audio second** without extra DSP and **78.4 ms** with it (about 6.4%/7.8% of one logical core in this run). Mean per-case VAD wall computation was about 1.90 ms per frame. Working set after the run was **44.4 MiB**, peak **122.6 MiB** for the whole benchmark process, including Python, NumPy, model/runtime and fixture arrays. These are host-load-dependent measurements, not isolated per-session memory or a production capacity estimate.

### Actual local application/provider results

[Probe](scratch/phase9_live_probe.py) sends paced synthetic PCM through the actual FastAPI WebSocket, VAD worker, queue, Deepgram and existing TTS. It does not use Quick Test text utterances. It records **speech-end to first audio received by the Python client**, not playback/audibility. All comparison sessions use Nova-3 endpointing 400 ms; this does not change the application's selected endpointing setting. Small samples, provider jitter, concurrent sessions and warmed caches limit causal/performance conclusions.

| Identical sample | Continuous path | Smart default | Smart + extra DSP |
|---|---:|---:|---:|
| No, traffic 10 dB | 1938 ms | 939 ms | 892 ms |
| Hello, clean | 854 ms | 1151 ms | 870 ms |
| Hello, fan 10 dB | 2650 ms | 1619 ms | 823 ms |
| B, clean | 3280 ms | 826 ms | 858 ms |
| Long sentence, fan 10 dB | 1809 ms | 1278 ms | 1857 ms |
| Incomplete opening + 700 ms pause | 1569 ms | 709 ms | 694 ms |
| Median of these six samples | **1874 ms** | **1045 ms** | **864 ms** |

[Final comparison evidence](scratch/phase9/comparison_live.json). All 18 runs produced exactly one user transcript and one response. No repeated transcript or false split was observed in this final set. Token WER was zero for five samples; the longer sample had 13.33% literal WER solely because “seventy four” became “74” in all modes. Extra DSP did not improve these transcripts, and its latency advantage was not consistent, so it stays experimental/off. Earlier failure evidence is retained in `comparison_before_final_wait_fix.json`.

[Live silence evidence](scratch/phase9/silence_live.json): Nova-3 remained connected and recognized Hello after each 10/30/60-second silence and fan-noise interval. There were zero user/bot transcript events during all six idle intervals and no provider errors. Post-speech audio-arrival times were 729–2636 ms. Flux also stayed connected and recognized Hello after 30 seconds of fan noise (1588 ms arrival). Thus the 0.7–1.2 second target is **not met consistently**. Earlier missed-onset evidence is retained in `silence_before_idle_fix.json`.

The pipeline trace records neural onset, gate closure, ordered finalize request, final transcript, complete turn, engine, TTS first audio and dispatched audio. Last neural-voiced capture time and per-frame computation are exposed in microphone telemetry. Reported onset delay in the interface is the **confirmation/debounce duration**, whereas the benchmark's 152 ms includes acoustic/model onset relative to its approximate label. Provider-word timestamps still map to browser capture-clock metadata for the existing playback latency instrumentation. Browser timing remains unavailable until an actual browser reports playback; cache retrieval is not reported as total conversational latency.

### Validation, pending acceptance and files

The full suite passed **119 Python tests**, including all 94 existing tests and 25 Phase 9 tests ([log](scratch/phase9/tests_final.log)). The final targeted run is recorded in [Phase 9 log](scratch/phase9/tests_phase9_final.log). One earlier full run timed out in an existing identity/coverage test; the unchanged test passed individually and the full 119-test rerun passed. The failed run remains in `scratch/phase9/tests_timeout_run.log`; no timeout or assertion was weakened. The existing JavaScript playback suite and new microphone-controls suite both passed. They use a simulated clock/mocked DOM and are **not real-browser tests**. Python tests cover real Silero inference/session isolation, speech/noise transitions, pre-roll, long speech, quiet speech, state refresh, DSP, echo, mute/PTT, finalization ordering, delayed continuation finals, timestamp deduplication, keepalive, opt-out and reset isolation. Existing recovery and consent/termination regressions remain in the suite.

The interface distinguishes gate-admitted/blocked bytes from bytes successfully written to the current Deepgram WebSocket. The latter includes controlled initialization/keepalive silence, resets with a new provider connection and is not an acknowledgment of transcription by the provider. A failed socket write does not increment it.

**Real browser verification is blocked; physical microphone, speakers/headphones and browser-native suppression comparisons are pending.** Computer Use stopped because it could not determine the current Windows browser URL confidently enough to enforce its policy. No alternate UI automation was used to bypass that stop. The local app and provider paths were tested, but no real-browser injected-audio pass, physical microphone quality result or end-to-end audible latency is claimed. Synthetic WAVs `scratch/phase9/hello_gain1.0_fan_snr10.wav` and `scratch/phase9/mid_sentence_0.7s.wav` are available for subsequent browser/device verification.

Modified application files: `main.py`, `voicebot/stt.py`, `voicebot/web_ui.py`, `requirements.txt`. Added: `voicebot/smart_mic.py`, model/license/provenance under `assets/silero/`, `tests/test_phase9_microphone.py`, `tests/phase9_microphone_ui.cjs`, synthetic test fixture under `tests/fixtures/`, and benchmark/probe/evidence under `scratch/phase9*`. This README contains the implementation report. Existing conversation/state-machine code, campaign configuration and `.env` were not replaced.

From this project directory, with the existing configured `.env`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8080
# Open http://localhost:8080/test and reload the page after updating.
# Smart Microphone is on. Start Session waits silently for speech.

.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node tests/phase8_browser_unit.cjs
node tests/phase9_microphone_ui.cjs

# Local deterministic ONNX/DSP benchmark; cached synthetic assets are included:
.\.venv\Scripts\python.exe scratch/phase9_benchmark.py
# Optional authorized synthetic provider calls; keep the local server running:
.\.venv\Scripts\python.exe scratch/phase9_benchmark.py --generate
.\.venv\Scripts\python.exe scratch/phase9_live_probe.py --silence
.\.venv\Scripts\python.exe scratch/phase9_live_probe.py
```

Use one server on port 8080. An already-running older process must be restarted to load Python changes. Stop the local server with Ctrl+C in its terminal. Browser permissions, actual device processing and real acoustic conditions must be verified before judging microphone quality from this prototype.

## Phase 10 — neural enhancement, calibration and environment profiles

**Historical implementation report:** the hotfix below disables these experimental defaults. GTCRN and calibrated foreground rejection now require explicit Phase 10 Experimental selection.

Implemented locally on Windows 11, Intel Core i5-12450H (8 cores / 12 logical processors), 15.68 GiB RAM. Lisa/company configuration, Emma and the selected rate, providers, pronunciation/cache behavior and conversation/safeguard logic were retained. No deployment, dialer, real customer data or production configuration was used. This report covers work completed across November 30–December 1, 2026.

### Audit and technology decision

Phase 9 did **not** contain RNNoise or DeepFilterNet. It requested browser-native AEC/noise suppression, defaulted AGC off, resampled capture to 16 kHz and ran local per-session Silero inference in an asyncio worker thread. Its optional spectral filter ran after resampling and did not feed enhanced audio into Silero. Therefore its identical VAD results with that filter enabled/disabled were expected. Native browser settings were displayed but not physically verified. Gate closure was reliable on the synthetic non-speech tests; speech from other people was still speech to the model.

The selected local implementation is **GTCRN streaming neural enhancement**, using the existing ONNX Runtime CPU dependency and the author's 535,190-byte model. No PyTorch, DeepFilterNet model, AV toolkit or plotting dependencies were installed. DeepFilterNet's Python route was evaluated for dependency fit; GTCRN served as the requested lightweight neural alternative. The native RNNoise library was extracted from the PyPI Windows `pyrnnoise 0.4.6` wheel for actual comparison, without installing that wrapper's transitive dependencies. Model/library provenance, SHA-256 hashes and licenses are under `assets/gtcrn/` and `assets/rnnoise/`.

The focused denoiser comparison used 20 speech samples (the five Phase 9 severe-noise misses plus 15 clean amplitude/word combinations), and four ten-second noise/background samples. Phase 9 missed 5/20; RNNoise and GTCRN each missed 0/20. Both still activated on background speech. RNNoise preprocessing used about 167 ms CPU per audio second, GTCRN about 138 ms in that focused run. RNNoise subsequently transcribed all five difficult words correctly through the live provider; its longer-sentence result had the same number-formatting-only WER as GTCRN. Thus **no recognition superiority over RNNoise is claimed**. GTCRN was chosen for its native 16 kHz fit, lower measured comparison CPU, much smaller model, and reuse of ONNX Runtime.

Sources: [official GTCRN implementation](https://github.com/Xiaobin-Rong/gtcrn), [author's streaming implementation](https://github.com/Xiaobin-Rong/gtcrn/tree/main/stream), [RNNoise wrapper/frame API](https://github.com/pengzhendong/pyrnnoise), and [DeepFilterNet installation](https://github.com/Rikorose/DeepFilterNet). The measured local results are in [denoiser_selection.json](scratch/phase10/denoiser_selection.json) and [rnnoise_live.json](scratch/phase10/rnnoise_live.json).

GTCRN operates at **16 kHz, 512-sample sqrt-Hann windows, 256-sample hops**, with per-session recurrent caches and overlap-add. Its 16 ms algorithmic delay is accounted for in capture timestamps. Light/Balanced/Strong blend 35%/65%/90% enhanced signal with the **time-aligned** dry signal. Both the forwarded speech and Silero input use this blend. The legacy spectral filter is bypassed when neural enhancement is active. RNNoise's comparison uses its correct **48 kHz / 480-sample** API, with offline resampling; that comparison does not establish a browser RNNoise capture pipeline.

To avoid unmeasured stacking, the proposed profiles initially use local GTCRN with browser noise suppression off. Browser AEC remains requested on and AGC remains off. The browser suppression checkbox permits an explicit comparison; it is not assumed ineffective. **Browser-native processing versus GTCRN and AGC on/off remain unmeasured on the physical device**, so these are provisional hardware defaults, not a claim that browser processing is inferior.

### Profiles, calibration and gate behavior

| Profile | Start / continuation probability | Minimum onset | Trailing capture | Initial strength |
|---|---:|---:|---:|---|
| Quiet Room | 0.65 / 0.35 | 96 ms | 384 ms | Light |
| Office Mode (default) | 0.70 / 0.35 | 128 ms | 416 ms | Balanced |
| High Noise | 0.75 / 0.35 | 160–192 ms | 448–480 ms | Strong |

High Noise adds 32 ms onset confirmation only for weak evidence at estimated level-to-noise ratio below 3 dB, and a bounded extra 32 ms tail in low-SNR speech. It does not lengthen every conversation timeout. Quiet/Office retain **384 ms pre-roll**, and High Noise **448 ms**, to accommodate denoiser/VAD onset delay. Their entire bounded captured tail is preserved, followed by **64 ms of controlled zero audio** and the existing provider finalization. This repairs packet-boundary cuts when a resumed consonant arrives before VAD probability rises. Phase 9 comparison mode keeps its original parameters and audio path.

The existing utterance IDs, gate epochs, queue bounds, reconnect/Strict Deepgram behavior and generation-tagged echo protection remain. Profile changes invalidate queued capture and enhancer history. Mute stops browser capture transmission; reset clears calibration statistics as well as pending audio. Playback-start gating remains distinct from TTS generation. No acoustic speaker/headphone echo claim is made from simulated playback-state tests.

Calibration is optional: click **Calibrate**, remain silent for three seconds, then say “Hello, my test number is seventy four.” The speech phase lasts up to six seconds; stop speaking to complete its short settling period. An insufficient silence/speech sample reports retry rather than success. During all calibration phases the cloud speech gate is closed, including the end-of-phrase settling period. It retains only bounded aggregate level/probability statistics in memory, with no recording, persistent acoustic template or voiceprint.

Diagnostics include adaptive non-speech noise floor, normal/peak speech level, clipped-sample percentage, recent VAD percentiles and estimated level-to-noise ratio. The latter is an **energy ratio estimate**, not separated-source ground-truth SNR. Noise-floor updates require high-confidence non-speech; speech calibration never enters that estimate. Live noise adaptation continues without a mandatory startup delay. A session-start calibration checkbox is optional.

Foreground handling is deliberately non-biometric. It combines neural probability, duration, noise level, optional close-talk energy checks and, after calibration, relative speech level. Office Mode uses a permissive 8% of calibrated normal level to preserve quieter speech. High Noise or calibrated close-talk uses 50%. This stronger rule reduced the defined attenuated background sample from one opening in Phase 9 to zero, while retaining the quiet foreground fixture; nearby speech still opened the gate twice. **Office/Quiet each opened twice on that distant sample**, so improved low-level speech detection can increase background-speaker acceptance. Physical distance cannot be inferred reliably from volume, and changing microphone distance/gain after calibration can reject valid soft speech. Recalibrate, select Quiet Room or use Push-to-Talk when needed.

The dashboard now exposes profile/strength/backend, calibration progress, quality statistics, processing time and actual device label/sample rate/channel count. `getSettings()` remains the source for actual AEC/NS/AGC values, with Unknown when unreported. Only profile, strength and backend preferences are saved in local storage; voice settings and calibration statistics are not saved there.

### Recognition, latency and failures found

The full selection sweep ran **932 trials**: the original 224 Phase 9 cases plus nine extended cases, for the frozen Phase 9 baseline and each of the three new profiles. On the original 201 speech spans, baseline misses were **5/201**, while all three neural profiles had **0/201**. Including changing-volume and faster/slower synthetic variants, the corresponding totals were **5/204 versus 0/204**. Each profile retained zero gate openings across the original 700 seconds of defined non-speech noise, plus the added equipment-hum sample. These are synthetic proxies, not a physical room certification.

The frozen baseline implementation is retained in `scratch/phase10/phase9_smart_mic.py`; it is not imported by the application. [Full selection matrix](scratch/phase10/benchmark.json), [additional calibrated/correction cases](scratch/phase10/extra_final.json) and [final speech-preservation checks](scratch/phase10/preservation_recheck.json) keep favorable and unfavorable outcomes. The full sweep preceded the final pre-roll/tail repair; that repair does not change model probabilities or activation thresholds. Every detected boundary-cut case, clean word/amplitude combination, pause length and calibrated voice case was specifically rechecked afterward: **73 checks, zero missed spans and zero estimated packet-coverage cuts**. The initial nonzero-only mask incorrectly treated zero-valued captured padding as discarded audio; the repaired metric distinguishes captured frames from the separately inserted control silence. The earlier result is retained in `preservation_before_zero_padding_metric_fix.json`. Packet-boundary estimates use synthetic padding labels and do not measure perceptual phoneme damage caused by enhancement. The distant-background fixture uses 0.08 gain and the level-reference fixture uses 1500 PCM RMS; these do not represent a calibrated physical distance.

[Live comparison](scratch/phase10/comparison_live.json) contains 34 paced PCM sessions through the actual local app, Deepgram and TTS. Phase 9 missed the five severe-noise short words again; Office Mode recognized all five. For the six ordinary matched samples, median client audio arrival was about **799 ms Phase 9, 858 ms Quiet, 914 ms Office, 885 ms High Noise**. These small concurrent samples do **not** show a latency improvement over Phase 9. Office had a 2762 ms long-response outlier, Quiet a 2046 ms letter outlier, and High Noise a 2416 ms greeting outlier. Results include provider/cache/host-load variability and exclude actual browser audibility. Final Office-mode checks after the preservation repair are recorded separately in [comparison_final_office.json](scratch/phase10/comparison_final_office.json).

Recognized ordinary samples matched the reference words; the long sentence's literal WER was 13.33% because “seventy four” became “74”, in all compared modes. The model comparison did not show an accuracy gain on already-correct samples. It did recover the five severe-noise words. No perfect-real-world recognition claim follows from this small synthetic set.

The final Office rerun after speech-preservation changes recognized **11/11 samples**, with exactly one user transcript and one bot response each, and no provider errors. Client audio-arrival median was **838 ms**, range **782–1001 ms**; the six ordinary matched samples had an 808 ms median. This favorable repeat does not erase the earlier multi-second outliers or establish an audible-latency guarantee.

A numerical-correction probe found a genuine synchronization defect: an older final transcript overwrote the neural active-speech flag while the correction was already being spoken. The app sent a response about 1314 ms **before** synthetic speech ended. The fix preserves active local speech when that older final arrives, while keeping explicit stop requests immediate. The repeated probe produced one combined “seventy four … sorry, I mean 75” transcript and one response, arriving 888 ms after speech end. Its 18.18% literal WER is solely “seventy five” → “75”. Both [failure](scratch/phase10/correction_before_active_fix.json) and [fixed result](scratch/phase10/correction_live.json) are retained. The conversation state machine itself was not changed.

All **nine live fan-noise/silence-recovery sessions** passed: 10, 30 and 60 seconds for each profile, no user/bot transcript during idle, followed by recognized Hello and a connected provider. [Evidence](scratch/phase10/silence_live.json). Arrival times ranged from 745 to 3244 ms, so the earlier 0.7–1.2 second engineering target is not consistently achieved.

### CPU, memory and validation scope

[Loaded-system performance probe](scratch/phase10/performance.json) measured approximately 343–364 ms CPU per audio second for the complete neural profiles, versus 58 ms for the legacy path. That is about 34–36% versus 6% of one logical core in this run, **not** 34% of the whole 12-thread CPU. The neural 32 ms frame-processing p95 was about 18–19 ms; observed maxima were about 22–28 ms. It remained faster than real time in this probe, with a material CPU increase. Working set was approximately 81–84 MiB with enhancement and 77 MiB legacy, with a whole-process peak near 85 MiB. The longer matrix recorded different CPU averages under changing concurrent load; these are measurements, not capacity guarantees. The additional algorithmic delay is 16 ms, separate from compute, STT and playback timing.

The existing 119 Python tests were retained unchanged and passed at the start of this phase. New coverage exercises STFT/sample alignment, session-local model state, strength/profile validation, no redundant spectral stacking, calibration privacy/retry/settling, foreground thresholds, quiet speech, severe-noise onset rules, profile switching, mute/echo/reset and the correction race. Full regression output is in [tests_final.log](scratch/phase10/tests_final.log); the new targeted suite is in [tests_targeted.log](scratch/phase10/tests_targeted.log). Both original JavaScript suites and the new profile/calibration preference suite exercise actual page logic with a mocked DOM, not real browser capture.

The full suite finished with **139 Python tests passing (119 existing + 20 new)**. All three JavaScript suites passed. One loaded-system run timed out in the existing identity/coverage test; the unchanged test passed individually and the full suite passed on rerun. Its failed output remains in `regression_timeout_under_load.log`; no existing timeout or assertion was weakened. The final pre-roll adjustment was covered by the targeted audio suite and the 73-case preservation recheck.

**Real-browser capture and physical-microphone verification remain pending.** The local server was started, but Computer Use again stopped because it could not confidently determine the current Windows browser URL. No alternative automation was used to bypass that stop. Actual physical device constraints, AGC amplification during silence, speaker/headphone echo behavior and audible response latency therefore remain unverified. HTTP health and served-HTML checks are not substituted for those tests.

### Short manual microphone acceptance test

Open `http://localhost:8080/test`, reload the updated page, and use synthetic phrases only. No recording needs to be saved.

1. Start Office Mode. Confirm the displayed **actual** device, sample rate/channels, AEC and AGC. Pass: the intended microphone is identified and actual AEC is on. Unknown/off is a pending or failed device check, even if the requested checkbox is on.
2. With headphones, calibrate: three seconds silent, then “Hello, my test number is seventy four,” then silence. Pass: calibration completes, no user transcript/bot response is created by the calibration phrase, and noise/normal/peak/clipping diagnostics populate. Retry indicates insufficient input, not a successful calibration.
3. Stay silent for 30 seconds with fan/typing noise. Pass: the gate remains closed, gate-admitted bytes do not grow, and no transcript/reply occurs. The current provider byte counter may increase for controlled keepalive silence.
4. Say yes/no/hello/B softly and normally, then “I have … [short pause] … a test sentence,” and “My test number is seventy four. Sorry, I mean seventy five.” Pass: words/ends are preserved, each intended complete turn appears once, the correction stays together, and no response starts while speech continues. Any miss/repetition is a failure to record as a result, not to dismiss.
5. Repeat calibration/silence/phrases with AGC on versus off, using the same distance and Windows input gain. Compare actual settings, silent noise floor, clipping and missed words. Then compare **GTCRN on / browser NS off** against **GTCRN off / browser NS on**. Keep AEC on. Do not assume a checkbox changed the actual setting, or stack both filters before these separate comparisons.
6. Repeat with laptop speakers at low/normal/higher playback volume, then headphones, and two input-gain settings. Pass: Lisa's actual playback creates no new user transcript and the next participant phrase is accepted. Recalibrate after changing gain/distance. Test Mute (no browser transmission), Unmute, Reset and all profiles. If distant speech still activates the gate, compare calibrated High Noise/close-talk or Push-to-Talk; nearby-speaker rejection is not guaranteed.

Physical acoustic latency needs an actual playback observation or authorized loopback measurement; the dashboard's browser-clock estimate is not a physical speaker measurement.

### Changed files and local startup

Application: `voicebot/audio_enhancement.py`, `voicebot/microphone_quality.py`, `voicebot/smart_mic.py`, `main.py`, `voicebot/web_ui.py`. New licensed assets are under `assets/gtcrn/` and `assets/rnnoise/`. Tests: `tests/test_phase10_audio.py` and `tests/phase10_microphone_ui.cjs`. Reproducible benchmarks/probes/results: `scratch/phase10/`. `requirements.txt` needs no new dependency for the selected implementation because ONNX Runtime/NumPy/miniaudio were already present. No `.env`, voice profile or campaign configuration was changed.

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8080
# Open http://localhost:8080/test; reload after updating; use one server on this port.
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node tests/phase8_browser_unit.cjs
node tests/phase9_microphone_ui.cjs
node tests/phase10_microphone_ui.cjs

# Local synthetic benchmarks (the full matrix takes several minutes):
.\.venv\Scripts\python.exe scratch/phase10/select_denoiser.py
.\.venv\Scripts\python.exe scratch/phase10/benchmark.py
.\.venv\Scripts\python.exe scratch/phase10/preservation_recheck.py
.\.venv\Scripts\python.exe scratch/phase10/performance.py
# Authorized synthetic provider probes, with the local app running:
.\.venv\Scripts\python.exe scratch/phase10/live_probe.py
.\.venv\Scripts\python.exe scratch/phase10/live_probe.py --silence
```

Office/Balanced is the proposed default from the measured local candidates. The remaining acceptance work is real-device selection of NS/AGC settings, physical echo/latency tests and broader speech/noise coverage. No perfect noise removal or reliable intended-speaker identification is claimed.

## Phase 10 Hotfix — restore Phase 9 Stable

December 1, 2026. Implementation and automated verification are complete; **physical microphone acceptance remains pending**. The earlier Phase 10 conclusion above is superseded. Work was local only, with existing synthetic audio and authorized provider tests. No new models or dependencies, deployment, outbound calling, or customer screening were added.

### What regressed, and what the evidence establishes

Before editing, `main.py`, `voicebot/smart_mic.py`, `voicebot/web_ui.py`, `voicebot/microphone_quality.py`, `voicebot/audio_enhancement.py`, and this README were copied to `scratch/phase10_hotfix_backup_20261201_003156/`. There was no Git reset or unrelated source rollback.

The audit found these changes from Phase 9:

* Phase 10 selected Office/GTCRN by default, fed enhanced rather than original PCM to Silero, and turned browser noise suppression off. GTCRN adds a 16 ms signal delay and substantially more processing. Old saved profile preferences could restore the experimental selection.
* Calibrated Office rejected speech below 8% of the reference speech level; High Noise or close-talk used 50%. This rejection happened even when Silero considered the frame speech. A deterministic high-probability test reproduces rejection of all 12 frames at RMS 100 against a 2,000 reference. In the real-Silero ablation, foreground filtering alone lost two additional quiet “Yes” samples with keyboard noise. This is a demonstrated regression mechanism, not a claim that the user's calibration was necessarily active.
* High Noise increased onset probability/duration and added 32 ms onset/tail requirements at low estimated SNR. Phase 10 also changed pre-roll and captured-tail handling. All those changes are removed from Stable.
* Guided calibration closed the cloud gate during silence, speech and settling. Settling had no total bound: input never classified as confident silence could leave it waiting indefinitely. A regression test reproduces this condition. Experimental settling now stops after at most 20 seconds of captured input and requests a retry; Stable never enters guided calibration.
* The gate had no independent wall-clock recovery when capture stopped or speech probability stayed active. This was a pre-existing robustness gap, not evidence that every failed physical utterance deadlocked. The hotfix adds bounded recovery.

**The exact cause on the user's physical device is not yet established.** No failing physical capture/probability trace was available. GTCRN alone actually recovered the five severe-noise misses in the synthetic comparison, so those results do not justify claiming that GTCRN itself suppressed the user's voice. The unvalidated default pipeline change, definite foreground rejection mechanism and calibration stall justify restoring the known working configuration while physical diagnostics are collected.

### Restored pipeline and controls

`Microphone → browser AEC + noise suppression → existing resampling → Silero → Phase 9 speech gate → existing Deepgram Nova-3 → existing conversation engine → existing TTS`

| Setting | Phase 9 Stable / Browser Native |
|---|---|
| Input and Silero | 16 kHz mono PCM16, original Silero v5.1, 512-sample frames |
| Activation / continuation | 0.70 / 0.35 |
| Minimum consecutive onset | 128 ms |
| Pre-roll | Original 300 ms request, rounded to 10 frames / 320 ms |
| Speech-end tail | 416 ms; original first 64 ms captured, then controlled silence |
| Local GTCRN / spectral denoising | Off |
| Foreground / close-talk / adaptive rejection | Off; low volume or estimated SNR alone cannot reject speech |
| Browser requested AEC / noise suppression / AGC | On / On / Off initially; actual device settings remain visible |
| Echo protection | Existing turn-taking playback block and 250 ms default echo guard |
| Provider completion | Original ordered audio then Nova-3 Finalize; existing transcript accumulation/deduplication |

The selector offers **Phase 9 Stable — Default**, **Browser Native**, and **Phase 10 Experimental**. Browser Native deliberately uses the same minimal local Silero/gate settings as Stable; it does not introduce another VAD or an RMS gate. Both rely on browser processing and disable experimental controls. Phase 10 profiles, strengths, calibration and filters remain available only after selecting Experimental. Old saved preferences and old clients sending only `profile` cannot silently enable it. A new page load always starts Stable. Refresh existing tabs after restarting the server.

For API tests, send `pipeline: "phase9"`, `"browser"`, or `"experimental"` with the `smart_mic` message. Experimental tests can independently set `enhancement`, `foregroundFilter`, and `adaptiveFilter`. Stable overrides stale experimental values and ignores guided calibration requests. The historical Phase 10 provider script did not send `pipeline`; use the hotfix harness below for current comparisons.

The microphone worker ticks every 250 ms even without capture. An accepted utterance is finalized after a two-second capture stall; candidate/finalizing states recover after two seconds, trailing silence has a two-second safety bound, and continuous activation is segmented at 60 seconds. Only already accepted audio receives an end action; recovery never invents a transcript or sends fake speech. Finalize sends, including control changes and reconnect-buffer replay, have a two-second deadline with an explicit UI error. Provider recognition/network availability is still required. The Phase 10 fix preventing an older final transcript from interrupting ongoing speech is retained.

### Individual feature comparison

All four modes received identical deterministic samples: **224 cases per mode, 896 total, 201 labeled speech spans per mode**. Stable's gate actions, PCM bytes, epochs and timestamps matched the frozen Phase 9 implementation exactly in all 224 cases. Extra watchdog behavior is tested separately.

| Isolated configuration | Missed speech spans | Ordinary noise openings over 700 seconds | CPU ms per audio second | 32 ms frame p95 processing | Added signal delay |
|---|---:|---:|---:|---:|---:|
| Phase 9 Stable | 5 / 201 | 0 | 12.3 | 0.64 ms | 0 |
| Phase 9 + GTCRN only, Balanced | 0 / 201 | 0 | 171.3 | 6.94 ms | 16 ms |
| Phase 9 + foreground filter only | 7 / 201 | 0 | 13.4 | 0.68 ms | 0 |
| Phase 9 + adaptive sensitivity only | 5 / 201 | 0 | 18.2 | 1.02 ms | 0 |

Foreground/adaptive experiments use fixed numeric calibration references (speech RMS 1,500; noise reference 100), not speaker identity. The adaptive-only run isolates the low-SNR onset/tail adjustment with GTCRN and foreground rejection off; it does not time a user completing guided calibration. Calibration measurements alone do not change Stable thresholds. The foreground-only run uses the less strict 8% rule and still loses two additional quiet words. All modes can open on background speech and unblocked playback; these are excluded from the ordinary-noise column, not hidden as successful speaker rejection. Stable/GTCRN/foreground produced 31 background-speech openings over the 10/30/60-second fixtures; adaptive produced 23. Echo correctly remained blocked when the existing playback guard was enabled.

The five baseline misses remain the original severe 0 dB cases. Restoring Phase 9 does not claim to solve those. GTCRN's synthetic improvement is insufficient to make it default after the user's physical regression. No experimental feature remains enabled in Stable.

CPU was measured separately after initialization, with no frozen-baseline inference included. The full parity sweep itself executes two gates for Stable, so its raw CPU field is not a fair standalone performance comparison. Evidence: `scratch/hotfix/comparison.json`, `scratch/hotfix/performance.json`; scripts `scratch/hotfix_compare.py` and `scratch/hotfix_performance.py`.

### Actual provider results and limitations

`scratch/hotfix/live.json` contains 13 paced synthetic sessions through the actual local WebSocket, Deepgram Nova-3 and configured TTS: eight Stable speech cases, four GTCRN-only comparisons, and a Stable 30-second fan-noise/recovery case. Every session produced one user transcript and one bot response, with no provider error. **One Stable background-conversation sample transcribed the background speaker instead of “hello”; it is a recognition failure.** The seven other Stable speech cases and the fan-recovery case recognized the intended content, including quiet speech, normal speech, short “No”, keyboard noise, fan noise, a long sentence and a 0.7-second pause. Number formatting (“seventy four” → “74”) accounts for the long-sentence literal WER, not missing content. The 30-second fan segment produced zero turns, then recognized “hello”.

| Synthetic Stable case | Speech end → first received audio |
|---|---:|
| Quiet hello | 1,822.1 ms |
| Normal hello | 948.1 ms |
| Hello with fan | 1,166.1 ms |
| Yes with keyboard noise | 802.5 ms |
| Short no | 719.3 ms |
| Long sentence with fan | 1,137.7 ms |
| Mid-sentence pause | 724.8 ms |
| Background conversation (wrong speaker recognized) | 2,260.1 ms |
| Hello after 30 seconds of fan | 854.1 ms |

Stable median across those nine sessions was **948.1 ms**. The four matched Stable/GTCRN-only cases had medians 1,151.9 / 941.4 ms respectively. These are sequential small-sample provider measurements, affected by network/cache/load, not proof that either mode consistently responds faster. Foreground/adaptive-only response-network latency was not measured; their local processing and detection outcomes are above. Synthetic PCM bypasses browser hardware processing. First received audio is not audible latency; the UI separately reports the browser output-timeline estimate. The previous passing synthetic results did not establish physical quality, and these results do not either.

### Regression tests and physical acceptance

**149 Python tests and all three JavaScript suites pass.** All original Phase 9 tests remain unchanged. Phase 10 calibration/profile tests now explicitly opt into Experimental; JavaScript assertions were updated for the requested new default while retaining experimental controls, saved preference and actual-device diagnostics coverage. Ten new Python tests cover stale experimental settings, low-volume acceptance, deterministic foreground rejection, all bounded states, capture loss, continuous activation, provider Finalize timeout and calibration settling. An initial run caught calibration being swallowed when switching modes; this was fixed and the full suite rerun. Logs: `scratch/hotfix_regression_final.log`; initial failed run retained at `scratch/hotfix_regression.log`.

**Physical test status: pending.** There is no verified human microphone capture/listening result in this hotfix run. The existing local interface now shows the active pipeline, captured and processed RMS, probability/noise floor, activation/end thresholds, gate/state age, last rejection reason, recovery count, accepted/rejected durations, admitted/blocked/provider bytes, final transcript and playback latency estimate. “Raw” means browser-captured PCM after device/browser processing, before local enhancement; it is not an unprocessed hardware tap.

Manual acceptance procedure, using only synthetic phrases:

1. Start or restart the local server, refresh `/test`, select **Phase 9 Stable**, start a session, and confirm actual AEC/NS settings and the intended device. Keep the existing voice/rate selection. Leave AGC off initially. No calibration is required.
2. Say a quiet “hello”, a normal “hello”, “yes”, “no”, and a long test sentence. Repeat with a fan, keyboard typing and background conversation, then wait silently for 30–60 seconds and speak again. Record whether the intended words, rather than a background voice, were recognized.
3. Each intended utterance should progress through candidate/active/trailing to listening, increase provider bytes, display the full final transcript and produce exactly one response. Ordinary non-speech should produce none. Note both typical latency and any outlier; a moving input meter alone is not success.
4. If speech fails: low captured RMS points to device/gain/distance; substantial processed-level loss in Experimental points to enhancement; high RMS but low probability points to VAD/input quality; high probability with `calibrated_foreground_level` identifies experimental rejection; admitted bytes without provider bytes points to forwarding; provider bytes without text points to STT; final text without playback points to response/TTS/output. Inspect provider errors and the existing pipeline timeline.
5. Repeat with Browser Native (same minimal local gate), then optionally Experimental one feature at a time. Return to Stable immediately if detection worsens. Test mute/unmute, microphone disconnect/reconnect, speakers versus headphones and playback echo separately. A provider outage should surface an error, not fabricate a response.

A physical result is required before labeling this regression resolved for the user's device. Background-speaker separation and very low-SNR words remain limitations.

### Files and local startup

Modified application files: `main.py`, `voicebot/smart_mic.py`, `voicebot/web_ui.py`, `voicebot/microphone_quality.py`. Updated tests: `tests/test_phase10_audio.py`, `tests/phase10_microphone_ui.cjs`; new tests: `tests/test_phase10_hotfix.py`. Benchmark/probe utilities: `scratch/hotfix_compare.py`, `scratch/hotfix_performance.py`, `scratch/hotfix_provider.py`, `scratch/hotfix_live.py`. This README is the consolidated report. The conversation engine, Nova-3 client, credentials, selected voice/rate, questions, response caching, pronunciation and safeguards were not edited.

From the project directory, run one local server:

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8080
```

Open `http://localhost:8080/test` and refresh any old tab. Verification commands:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
node tests/phase8_browser_unit.cjs
node tests/phase9_microphone_ui.cjs
node tests/phase10_microphone_ui.cjs
.\.venv\Scripts\python.exe scratch/hotfix_compare.py
.\.venv\Scripts\python.exe scratch/hotfix_performance.py
# Authorized synthetic provider test; local server must already be running:
.\.venv\Scripts\python.exe scratch/hotfix_live.py
```

## Targeted hotfix — background-speaker interference

December 1, 2026. The user reported that restored Phase 9 Stable works significantly better physically, but another person's cooking conversation contaminated an answer. This update preserves Stable as the default. It does **not** claim reliable separation of simultaneous speakers from a single microphone.

Before changes, the application entry point, microphone/UI code, STT client, conversation engine and README were copied to `scratch/speaker_hotfix_backup_20261201_004924/`. No production deployment, calling, customer screening, new AI model, voiceprint, personal embedding, or actual background-speaker recording was introduced. All stored benchmark speech was synthesized specifically for testing.

### Findings: speech interference, not ordinary noise

The controlled two-speaker test reproduces the reported behavior. In Stable, a foreground answer followed 100 ms later by cooking speech produced one open gate and one combined transcript. The gate opened at 1.152 seconds and ended at 5.760 seconds; it was responding to continued human speech, not stuck. The simultaneous mixture also passed both sources into the same mono stream, after which Deepgram sometimes recognized the competing speaker or an incorrect mixture.

| Possible contributor | Evidence / status |
|---|---|
| Laptop microphone array | Physical device has not been identified in this run. New device selector and actual track label/settings expose the selected input. Mono output does not identify the microphone array's internal processing. |
| Excessive AGC | Stable still requests AGC **off**. Actual hardware/browser AGC status and an explicit on/off comparison are available; no measured physical AGC contribution is claimed. |
| Position / distance | Not measured physically. The benchmark varies relative source levels, including equally loud and louder background voices. Level ratios are not represented as actual distances or headset measurements. |
| Overlapping speech | Reproduced with distinct synthetic voices. Neither Silero nor PTT separates voices while both are inside the accepted interval. |
| Background speech after an answer | Reproduced. PTT's release boundary excluded the following cooking sentence in the controlled test. |
| Playback echo | Existing echo-block/mute tests still pass. No evidence establishes playback echo as the cause of the reported cooking conversation. |
| Utterance buffering | Stable action/PCM/timestamp/epoch parity passed all 224 prior cases. The sequential mixture is admitted speech within the existing gate/continuation window, not demonstrated stale-buffer leakage. An independent PTT release/partial-frame weakness was fixed. |

The actual microphone label, AGC state, room geometry and platform isolation effectiveness remain unverified until the physical comparison is supplied. Raising VAD probability or rejecting quiet energy would not establish which speaker was intended and risks repeating the earlier regression.

### Implemented controls

**Device selection:** `/test` enumerates available audio inputs without opening a recording. Choose the built-in, headset, USB or other input before starting. After permission, labels refresh. A selected device is requested with an exact device ID and checked against `MediaStreamTrack.getSettings()`; an unverified substitute is stopped rather than silently used. The selector is locked during a session; end the session to change devices. Actual AEC, noise suppression, AGC, sample rate, channel count and device label remain visible. AGC can be compared explicitly without changing its off default.

**Optional Voice Isolation:** the new checkbox uses the platform's `voiceIsolation` capture constraint, only when advertised by the browser. It stays off by default and is disabled with Phase 10 Experimental processing to avoid stacking. When enabled, capture requests it explicitly and verifies the actual track setting. Unsupported/failed/unverified requests are reported and reverted; an “On” setting is labeled as platform-reported with effectiveness unverified. It is not represented as a successful competing-speaker benchmark. The application does not enroll a speaker or retain embeddings.

The [W3C voice-isolation extension](https://w3c.github.io/mediacapture-extensions/#voiceisolation-constraint) describes platform-dependent enhancement of a dominant voice, not guaranteed selection of the intended participant. Support advertisement alone is insufficient: inspect the resulting settings, as described in the [capture constraints guidance](https://developer.mozilla.org/en-US/docs/Web/API/Media_Capture_and_Streams_API/Constraints). No local single-channel separation model, energy gate or GTCRN stage was added to Stable. Spatial processing would require appropriate hardware/multichannel evidence that this mono stream does not provide. Diarization was considered but not enabled: anonymous speaker labels describe speaker changes rather than identifying the intended participant or removing overlapping audio; see [Deepgram diarization documentation](https://developers.deepgram.com/docs/diarization/).

**Hold to Speak:** normal automatic speech detection remains the default. Enable Push-to-Talk, then hold the button with the mouse, Space or Enter. In PTT, the manual hold admits audio without demanding Silero's automatic onset threshold, protecting quiet/short words. Audio frames carry their held/released state through the local queue. Release adds an ordered end marker without waiting for another audio packet, preserves the last accepted partial PCM frame, then sends controlled silence and one Finalize. Speech after release is blocked. The capture track is not stopped/reinitialized for each hold.

Normal button/key release allows the next browser capture buffer to finish before closing the hold, bounded by 150 ms; focus loss, cancellation and mute release immediately. At 48 kHz the existing 4,096-sample browser buffer spans about 85 ms. Thus the physical button boundary is not sample-perfect, and a brief following sound can enter that final buffer. Hold before speaking and release after finishing. The tests cover pointer cancellation, lost capture, keyboard release, window blur, bounded pending release, session reset and ordered partial-frame completion. No PTT benefit is claimed for voices overlapping inside the held interval.

**Optional shared-room transcript safeguard:** expand the small review section and enable it before speaking when the room is ambiguous. Each complete provider transcript is held intact, visibly marked unverified, and cannot reach the conversation engine until the user chooses “Use this complete answer”. “Mixed or incorrect — ask me again” discards it and asks for a repetition without changing the conversation state. Stale review revisions cannot approve newer text; reset and disabling review discard pending text. Existing stop/opt-out requests bypass review immediately. This is explicit human review, **not automatic overlap detection**. Without review enabled, the application still cannot reliably distinguish an unrelated background “yes” from an intended answer. No words are removed to manufacture agreement or consent.

The Nova-3 implementation and conversation-engine files are byte-for-byte identical to the pre-change backup. Emma Neural selection, rate, questions, consent/refusal/termination safeguards, user-first startup, caching and pronunciation were not modified.

### A/B/C/D comparison and measurements

The dataset contains 14 cases per digital configuration: 13 with foreground speech and one background-only case. Four foreground-only cases include a quiet sentence, a normal sentence, a short word and a longer sentence. Nine mixed cases cover equal simultaneous speakers, background immediately afterward, quiet foreground, loud background, three voices, relative levels of −20 dB, a short overlapped word and a long overlapping sentence. Sources use Emma, Guy and Sonia synthetic voices with unrelated notebook/delivery, cooking and travel phrases. No gate thresholds were tuned to these phrases.

| Configuration | Status |
|---|---|
| A. Exact Phase 9 Stable | Measured digitally through the real local app, Nova-3 and existing TTS. Browser hardware processing is bypassed by the synthetic WebSocket harness. |
| B. Stable + close-talk headset | **Pending physical headset capture.** Selecting a headset is implemented; no numeric headset benefit or measured distance is invented. |
| C. Stable + platform Voice Isolation | **Pending supported-platform capture and physical verification.** Capability/status handling is implemented and unit-tested. No separation score is claimed. |
| D. Push-to-Talk | Measured with the same sample arrays as A and a deterministic simulated hold around the known foreground interval. This timing is an optimistic controlled comparison, not measured human button timing. |

| Metric | A. Stable | D. PTT |
|---|---:|---:|
| Complete foreground utterance exact match | 5/13 (38.5%) | 7/13 (53.8%) |
| Foreground word error rate, all recognized words included | 68.4% | 34.7% |
| Mixed cases with recognized source-distinctive background words | 7/9 (77.8%) | 3/9 (33.3%) |
| Foreground-only exact match, including quiet and short | 4/4 | 4/4 |
| No distinctive foreground content word recognized (proxy) | 5/13 | 5/13 |
| Foreground completely missed by local gate | 0/13 | 0/13 |
| Background-only gate openings | 1 | 0 while not held |
| Estimated first/last source samples not forwarded | 0 ms in all 13 foreground cases | 0 ms in all 13 foreground cases |
| First-audio arrival median, responses only | 1,331.8 ms | 511.8 ms |
| First-audio arrival range, responses only | 746.7–3,252.8 ms | 424.8–1,940.8 ms |
| Foreground cases with no response | 0 | 2 (three-speaker and short-overlap cases) |
| Local CPU ms per audio second | 10.50 | 6.68 |
| Largest per-case frame processing p95 | 0.88 ms | 1.20 ms |
| Python gate benchmark working set / peak | 78.03 / 78.03 MiB | 77.86 / 77.86 MiB |
| Added local enhancement algorithmic delay | 0 | 0; browser release buffer can add up to 150 ms |
| Actual audible playback latency | Not measured physically | Not measured physically |

Exact match and WER use the entire raw transcript; no cooking words are removed. Background contamination is a lexical proxy using words unique to the known synthetic background source, so it can miss hallucinated mixtures. The missed-content proxy excludes shared/function words so “the” or “is” alone does not count as recovering the answer; it is not speaker diarization. Packet coverage uses approximate amplitude-trimmed synthetic boundaries and is not a perceptual phoneme-clipping assessment. First-audio arrival is measured at the test client against the known source endpoint, not speaker audibility. PTT's latency median excludes its two no-response cases, and does not establish overall superiority. CPU/memory were measured in separate local Python gate runs, excluding browser, server and provider memory. Smaller PTT CPU mainly reflects blocking audio outside the hold.

The clearest useful example was sequential interference: A returned “The blue notebook is beside the window. Stir the soup and put the carrots in the oven.”; D returned only the intended notebook sentence. With equal overlap, both still returned incorrect mixed wording. PTT also failed to recognize the foreground content when it was substantially quieter than the competing voice. Therefore **PTT remains optional, and no isolation/experimental setting is promoted to default**. These limited results justify a controlled headset/positioning trial and review mode, not a claim of reliable speaker separation.

A separate real-provider review test held that complete notebook-plus-cooking transcript, generated no response, and did not send an answer to the engine. Retry clarification, one-time acceptance, stale approval rejection and immediate stop handling are covered by endpoint tests.

Evidence and reproducible scripts:

* `scratch/speaker/live.json`: 28 live synthetic A/D sessions; `summary.json` and `speaker_summarize.py` define the scoring.
* `scratch/speaker/review_live.json`: real-provider mixed transcript held without automatic response.
* `scratch/speaker/gate_benchmark.json`, `gate_benchmark_A_stable.json`, `gate_benchmark_D_ptt.json`: gate, coverage, CPU and memory results.
* `scratch/speaker/stable_parity.json`: 224 cases, zero action/PCM/timestamp/epoch differences against the backed-up Stable implementation.
* `scratch/speaker_benchmark.py`, `speaker_provider.py`, `speaker_live.py`, `speaker_review_probe.py`, `speaker_parity.py`: synthetic generation and comparison tools. Only synthetic fixtures are saved.

### Regression status and physical acceptance

**All 149 existing Python tests remain unchanged and pass; nine new tests bring the total to 158. All three existing JavaScript suites remain unchanged and pass, plus the new fourth suite.** New tests cover manual quiet-speech admission, accepted partial-frame preservation, no claimed separation of an overlapping mixture, release without capture, held mixed transcripts, review retry/accept/disable, stop requests, exact device verification, isolation capability/settings, AGC defaults and PTT focus/keyboard/cancellation. A full run exposed a timing race in the prior Finalize-timeout assertion: the provider error could be displayed before the next gate watchdog tick. An idle tick now marks an already-closed local gate as listening while provider finalization remains tracked separately; accepted PCM, thresholds and automatic gate actions are unchanged. Final full run: `scratch/speaker_regression_final.log` (158 tests, 49.062 seconds); initial log retained at `scratch/speaker_regression.log`.

**New physical acceptance remains pending.** No controlled headset or supported platform-isolation capture was available to measure here. Use consenting speakers or synthetic playback only; do not record unsuspecting people. The app adds no microphone recording/export facility.

1. Refresh `/test`, leave Phase 9 Stable selected, choose the intended input, start and verify its actual label/settings. Record AEC/NS/AGC and sample rate/channel count. Keep AGC off for the first comparison.
2. Test normal and quiet foreground-only speech, then simultaneous and immediately-following background speech. Include louder competing speech and short/long answers. Compare the complete final transcript, not just the gate meter or presence of a response.
3. End the session and repeat with a close-talk headset if available, using the same synthetic playback volume/position and phrases. Record actual input selection; change one factor at a time. This is configuration B, not the digital level-ratio test.
4. If Voice Isolation is supported, enable it separately and confirm the actual setting reports On. Repeat the same samples. Reject it if quiet words, syllables or usable accuracy worsen; return it to Off. Unknown/unsupported status is not a passing isolation test.
5. Repeat with PTT: press before speaking, finish before release. Check mouse/Space/Enter, blur/cancel, mute and reset. Speech outside the hold should not produce a turn; overlap while held may still contaminate it.
6. In a shared room, enable transcript review before speaking. A mixed answer must remain unverified and leave the conversation unchanged until reviewed; choose retry rather than approving contaminated text. Stop requests must still take effect. Compare AGC on/off separately, restoring Off afterward. Read the browser playback-timeline estimate, but label acoustic audible latency unmeasured unless independently measured.

Modified application files: `main.py`, `voicebot/smart_mic.py`, `voicebot/web_ui.py`; updated documentation: this README. New tests: `tests/test_speaker_interference.py`, `tests/speaker_microphone_ui.cjs`. No dependency changes.

Local startup and checks:

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8080
# Open http://localhost:8080/test and refresh any existing tab.
.\.venv\Scripts\python.exe -m unittest discover -s tests
node tests/phase8_browser_unit.cjs
node tests/phase9_microphone_ui.cjs
node tests/phase10_microphone_ui.cjs
node tests/speaker_microphone_ui.cjs
.\.venv\Scripts\python.exe scratch/speaker_parity.py
.\.venv\Scripts\python.exe scratch/speaker_benchmark.py
# Authorized synthetic provider calls only, with the local app running:
.\.venv\Scripts\python.exe scratch/speaker_live.py
.\.venv\Scripts\python.exe scratch/speaker_review_probe.py
```

## Minor refinements and Bot-First local startup

December 2, 2026. The user reported that the current bot works very well overall. This update adds Bot-First browser startup without replacing the working microphone or conversation engine. **The audio-refinement acceptance target is not claimed achieved:** two conservative candidates were measured, but no candidate established improved end-to-end response latency, so the deployed gate settings were preserved.

### Restore point and unchanged audio configuration

Git status was clean before changes; the repository root was verified. A file restore point was made at `scratch/refinement_backup_20261202_000211/` before product changes, containing `main.py`, microphone/UI source, conversation engine, TTS implementation and README. Captured settings are in `scratch/refinement/baseline_config.json`. No reset, deployment, dialing or customer screening was performed.

Final `pipeline_settings()` matches the captured baseline configuration exactly:

| Setting | Before | Final |
|---|---:|---:|
| Silero activation / continuation | 0.70 / 0.35 | 0.70 / 0.35 |
| Minimum speech onset | 128 ms | 128 ms |
| Pre-roll request / frame-rounded buffer | 300 / 320 ms | 300 / 320 ms |
| Trailing interval | 416 ms | 416 ms |
| Browser NS / AEC / requested AGC | On / On / Off | On / On / Off |
| GTCRN, spectral filtering, foreground/adaptive rejection | Off | Off |
| Device selection, optional platform isolation, PTT, transcript review | Available | Preserved |

No gain increase, new suppression model, noise-floor adjustment or adaptive turn-completion change was retained. `voicebot/smart_mic.py` only adds the existing minimum-onset value to telemetry; it does not change audio behavior. The existing Nova-3/Flux clients, conversation engine and TTS implementation have no diff. The actual live session reported `en-US-EmmaNeural`, `+20%`, `default_synthetic`, `nova-3`.

### Quiet and slow speech: measured candidates and rollback

Quiet speech and slow speech were tested separately. The original 224-case corpus was extended with eight quiet short-word cases at 0.03/0.06 digital gain, four normal/quiet slow-speech cases, and a numerical correction: **237 cases and 214 labeled speech spans per candidate, 711 local trials total**. Slow speech was synthesized at −25% and −40% speaking rates instead of changing playback speed/pitch. Those rates apply only to synthetic test inputs; Lisa's output stays 1.20x.

Only one parameter changed in each candidate:

| Candidate | Missed speech spans | Ordinary-noise openings over 700 seconds | Background-speech openings | Result |
|---|---:|---:|---:|---|
| Current 0.70 / onset 128 ms | 5/214 | 0 | 31 | Kept |
| Onset 96 ms, threshold unchanged | 3/214 | 0 | 31 | Rolled back after provider latency comparison |
| Threshold 0.65, onset unchanged | 4/214 | 0 | 31 | Not selected; little quiet/slow onset benefit |

The 96 ms candidate opened all 12 new quiet/slow cases **32 ms earlier**, recovered two severe-noise short words, and did not increase noise or background-speech openings in this finite dataset. The 0.65 candidate improved fewer cases and left most quiet/slow timings unchanged. Neither result establishes physical microphone performance. The shorter onset did not repair the existing approximate boundary-coverage losses, and no stronger thresholds or added suppression were tried.

Six identical synthetic samples were then sent through the real local WebSocket, Nova-3 and existing TTS before and during the 96 ms prototype:

| Sample | Baseline first-audio arrival after speech | 96 ms prototype |
|---|---:|---:|
| Normal hello | 682.1 ms | 728.1 ms |
| Quiet hello | 791.1 ms | 901.1 ms |
| Quiet no | 782.3 ms | 892.3 ms |
| Slow sentence | 660.5 ms | 1,738.5 ms |
| Quiet slow sentence | 801.5 ms | 770.5 ms |
| Numerical correction | 983.3 ms | 810.2 ms |
| Median across six | 786.7 ms | 851.25 ms |

The baseline correction sample returned only the first clause; the prototype returned the complete correction with numeric formatting. Both recognized the other five samples' intended content; “seventy four” versus “74” explains the slow-sentence literal WER. This exposes an existing correction limitation rather than proving the baseline handles every correction successfully.

Because of the slow-sentence outlier, three alternating baseline/prototype repetitions were run for quiet hello and the slow sentence (12 additional live sessions). Median quiet-hello arrival was **853.1 → 870.1 ms**; median slow-sentence arrival was **754.5 → 769.5 ms**. These small samples cannot establish that the parameter caused the differences—provider/network scheduling varies—but they also do not demonstrate the requested end-to-end benefit. Following the rollback requirement, the prototype control and configuration branch were removed. There is no Faster Onset option in the delivered UI, and no latency improvement is claimed for final audio settings.

Evidence: `scratch/refinement/comparison.json`, `live_baseline.json`, `live_assist.json`, `live_paired.json`. The latter two preserve measurements of the withdrawn prototype. Their old live invocation paths explicitly refuse to rerun the withdrawn setting rather than silently label unchanged Stable results as “assist”. `scratch/refinement_compare.py` still reproduces the one-at-a-time offline comparisons. First-audio measurements are client receive times against synthetic source endpoints, not actual audible playback.

### Bot-First behavior and exactly-once startup

The dashboard now defaults to **Bot-First Mode**, with **User-First Mode** available in the same selector. The choice is persisted locally under `lisa.initiation.mode.v1`; the selector is fixed for an active session. A new Start Session proceeds as follows:

1. Resume the browser AudioContext from the user's Start gesture and acquire the selected microphone.
2. Send configuration, including the selected initiation mode and existing voice/rate; connect STT.
3. Connect the existing capture processor and initialize local microphone monitoring.
4. Send readiness for the current session epoch only when capture and the running AudioContext are ready.
5. After the server also confirms STT connection and local monitoring, claim the introduction once and call the engine's existing `start_session(..., user_first=False)` path.
6. Play the configured introduction using the existing incremental/cache-aware TTS path, then wait for the participant's answer.

The approved configured text in the live test was: “Hi, this is Lisa, an automated assistant from Low Insurance Cost Medicare. How are you doing today?” It is read from campaign configuration, not duplicated or replaced by a new hardcoded script. The generic cache already prioritizes greeting sentences; the new startup path does not await batch prewarming. Session prewarm wrappers are now tracked for cleanup instead of leaving unowned session tasks.

The introduction claim is set before scheduling any asynchronous speech. Duplicate config/readiness events and STT reconnections cannot claim it again. Reset cancels an in-flight introduction, advances the session epoch, clears introduction context through the existing session reset, and requires fresh readiness before speaking once for that new session. Stale readiness is ignored. Browser handlers reject duplicate Start/open callbacks and events belonging to an obsolete socket. Legacy clients that do not request Bot-First retain their silent User-First protocol.

The session displays “Preparing introduction” until its dependencies are ready. If microphone acquisition fails, Bot-First does not pretend readiness or speak into an uninitialized pipeline; the UI explains that User-First can be used for text-only testing. Running AudioContext status confirms browser scheduling readiness, not physical speaker audibility.

During automatic introduction preparation and turn-taking playback, microphone forwarding stays blocked, including the interval between first audio dispatch and the browser's playback-start acknowledgement. Existing generation checks, playback completion and echo-tail protection remain in use. Full-duplex retains its existing deliberate interruption behavior once audio is dispatched. Stop/refusal safeguards and conversation logic are unchanged.

After the introduction, “Hello” follows the existing contextual permission path, not a restart and not consent. Identity and repeat requests use the existing context handling. No changes were made to primary questions, screening, permission, pronunciation, caching or the conversation state machine.

### Verification results

The real local/provider Bot-First harness (`scratch/bot_first_live.py`) supplied only synthetic readiness/capture events and authorized synthetic speech. It measured:

* First introduction audio received **1,402.6 ms after starting the test client**. The initial greeting used existing cached audio; no waiting for the complete prewarm batch was added.
* Exactly one introduction after three repeated config/readiness sequences and an STT reconnect.
* A spoken synthetic “Hello” after playback acknowledgement produced the existing contextual identity/permission question, not the full introduction again.
* Reset followed by stale readiness produced no new greeting. Fresh readiness for epoch 1 produced one new introduction: two introductions across two sessions, plus one contextual response.
* No provider errors. Actual runtime voice/rate/model were Emma Neural / +20% / Nova-3.

Evidence: `scratch/refinement/bot_first_live.json`. Playback completion was synthetically acknowledged by that harness; it is **not real-browser or acoustic verification**. The dashboard's existing “Browser Playback Start” metric remains a separate receive-to-output-timeline estimate. A greeting has no participant speech endpoint, so a voice-to-voice latency is not fabricated for it. Physical audible timing remains unmeasured.

**171 Python tests pass**, preserving all 158 prior tests unchanged and adding 13 targeted tests. **All four prior JavaScript suites pass unchanged, plus the new fifth suite.** Coverage includes quiet short utterances, genuinely slower speech, minor noise, readiness ordering, missing readiness, delayed STT connection, duplicate events, reset before audio, stale reset readiness, reconnect, greeting echo rejection, User-First compatibility, nonblocking prewarm, contextual greeting, identity, repetition and stop handling. Final full-suite log: `scratch/refinement/regression_after_rollback.log` (171 tests, 51.801 seconds). After moving new synthetic test fixtures into the versioned test-fixture directory, the three audio tests and startup JavaScript suite were rerun successfully. `git diff --check` passes.

**Physical acceptance remains pending.** No controlled physical microphone or actual browser playback test was obtained in this run. The user's prior positive physical report applies to the preserved baseline, not proof of the new startup handshake. The requested quiet/slow end-to-end improvement is specifically **not achieved/claimed** by the retained changes; the conservative audio candidates were withdrawn rather than risking the working version. The existing severe-noise misses, occasional correction loss and competing-speaker limitations remain.

Manual acceptance: refresh `/test`, leave Bot-First and Phase 9 Stable selected, and press Start once. Lisa should introduce herself once after the microphone/STT/playback become ready. Answer normally, quietly and slowly; then try “Hello”, an identity question, a repeat request, a correction and a stop request. Reset should produce one new introduction; STT reconnect and setting updates must not. End the session, choose User-First, start again and confirm silence until speech. Verify the actual selected microphone/AEC/NS/AGC and compare browser playback timing separately from listening by ear. Use only synthetic participant information.

### Files and startup

Application changes: `main.py` (startup readiness, per-session greeting ownership and tracked prewarming), `voicebot/web_ui.py` (mode selector/persistence, readiness reporting, duplicate-socket protection), `voicebot/smart_mic.py` (minimum-onset telemetry only). Documentation: this README. New tests: `tests/test_bot_first.py`, `tests/test_refinement_audio.py`, `tests/bot_first_ui.cjs`. New synthetic fixtures and provenance: `tests/fixtures/refinement_no.npy`, `refinement_slow.npy`, `refinement_very_slow.npy`, `refinement_audio.txt`. No dependency, credential or production configuration changes.

From the project directory, use one local server:

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8080
```

Open `http://localhost:8080/test` and refresh any existing tab. Verification:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
node tests/phase8_browser_unit.cjs
node tests/phase9_microphone_ui.cjs
node tests/phase10_microphone_ui.cjs
node tests/speaker_microphone_ui.cjs
node tests/bot_first_ui.cjs
node tests/quiet_speech_ui.cjs
# Existing authorized synthetic fixtures / provider access only:
.\.venv\Scripts\python.exe scratch/refinement_compare.py
.\.venv\Scripts\python.exe scratch/bot_first_live.py
```

### Linux synthetic telephony startup

The pinned Silero v5.1 model must be installed as
`assets/silero/silero_vad_v5.1.onnx`. The upstream basename `silero_vad.onnx`
will not be loaded. Run `python scripts/check_telephony_assets.py` before
`python -m telephony --sessions 1 --scenario handoff`.
See [Linux asset setup, diagnostics and regression commands](docs/linux-telephony-startup.md).
The simulator fails before admission for missing/unreadable/wrong-checksum assets;
no external telephony operations are enabled.
