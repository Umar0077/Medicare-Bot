# Helena internal browser demonstration

Baseline: fe21e1f. Local implementation only; no commit, push or server deployment.
The recovered live gateway and all telephony modules, ports, admission, transfer,
AMI and routing remain unchanged. The demo is a separate browser process bound
to 127.0.0.1:8381. The original application and telephone providers retain Emma.

## Configuration and implementation

Start with `python -m scripts.run_helena_demo` from the repository virtualenv.
That launcher opts into `LISA_INTERNAL_DEMO=helena`; Helena is the sole selected
voice in that process. No new voice-selection menu is added. The existing voice
and rate controls are locked to Helena/provider speed 1.15, including when the browser
has an old +20% preference. Ordinary application starts remain unchanged.

Credentials: server-side `DEEPGRAM_TTS_API_KEY`, or the existing `DEEPGRAM_API_KEY`
loaded by the application. Never put credentials into a browser, command URL,
Git, recordings or report. Existing ignored .env loading is supported.
`DEMO_EDGE_FALLBACK=no` disables fallback; default `yes` permits Emma at +0%.

The provider sends POST https://api.deepgram.com/v1/speak with model
`aura-2-helena-en`, encoding `linear16`, sample_rate `24000`, container `none`, speed `1.15`.
It consumes the HTTP response incrementally (not WebSocket text input), wraps
sample-aligned 200 ms mono PCM16 segments in independent WAV containers and
preserves the existing browser generation/cancellation protocol. No unsupported
Edge rate, pitch, volume, language or SSML parameters are sent to Deepgram.
HTTP connections are reused; existing generic phrase caching is retained with
Helena/PCM-specific cache keys. Personalized numeric responses are not cached.
No new dependencies are needed beyond the existing httpx installation.

Official references checked December 7, 2026:
- https://developers.deepgram.com/docs/tts-models (Helena)
- https://developers.deepgram.com/docs/tts-media-output-settings (24 kHz PCM)
- https://developers.deepgram.com/docs/handling-audio-issues-in-text-to-speech (WAV wrapping)

Cancellation propagates without retry/fallback. A failure after any audio has
been yielded aborts that utterance instead of replaying it. Before audio begins,
an optional single Edge synthesis is allowed. Empty/truncated PCM, HTTP errors,
network loss, deadlines and maximum output size are enforced. A chime is never
reported as successful demo speech. Provider error diagnostics contain category
codes rather than credential-bearing requests or response bodies.

## Conversation changes

The demo introduction is: “Hi, this is Lisa, your AI assistant with Low Insurance
Cost Medicare. How are you today?” Age and transfer questions are shorter and
contain one question. After disclosure, asking to repeat the greeting repeats
the question without another automated identity announcement. Explicit identity
questions still receive truthful answers.

The existing contextual acknowledgment selector is retained: confirmed coverage,
age, permission and corrections use their respective deterministic categories,
with no consecutive identical acknowledgment. Refusal, withdrawal, DNC and
uncertain recognition retain their existing priority and clarification paths.
There is no randomized acknowledgment, assumed consent or new screening rule.
All these wording changes are demo-scoped; ordinary campaign defaults remain.

## Run and preview (PowerShell, repository root)

```powershell
.\.venv\Scripts\python.exe -m scripts.preview_helena --check-fallback
.\.venv\Scripts\python.exe -m scripts.run_helena_demo
```

Open http://127.0.0.1:8381/test in your local browser. Preview files and measured
timings are written under ignored `scratch/helena-preview/`. The fallback check
injects a Deepgram HTTP 503 and invokes the real Edge provider; it does not change
the configured key or production services. Preview text is fixed fictional-demo
text. Physical microphone testing should use only fictional participant answers.

Check both Bot-First and User-First, Stable and optional Quiet Speech profiles:
1. Preview Helena; listen for clear identity/company pronunciation and natural pace.
2. Start a conversation and answer one question at a time. Try incomplete and
   uncertain answers; confirm that clarification precedes any progression.
3. Interrupt during speech, then wait: old queued speech must not resume or overlap.
4. Say “No thank you”, “Stop”, and “Do not call me” in separate sessions; expect a
   brief acknowledgment and termination, without positive acknowledgment or transfer.
5. Use fictional consenting dialogue; verify the existing explicit consent stage.
   Browser transfer signals are not real connected telephone transfers.
6. Review TTS first-audio and browser response/playout diagnostics. Listen to final
   sentences completely. A successful energy or HTTP check is not semantic acceptance.

## Verification and measurements

Real Deepgram generated three WAV previews. Final implementation measurement:

| Phrase | First playable segment ms | Complete synthesis ms |
|---|---:|---:|
| Introduction, cold connection | 1544.14 | 4212.32 |
| Coverage question, reused connection | 492.77 | 2308.25 |
| Termination acknowledgment, reused connection | 480.15 | 2253.63 |

Actual Edge fallback first audio: 1192.11 ms following the injected 503.
These are individual network/synthesis samples, not percentiles or end-to-end
microphone-to-speaker latency. First playback can begin before full synthesis.
No subjective quality or physical acoustic latency claim is made.

Full regression discovery: 485 tests, 484 passed, one skipped. Final demo-focused
tests: nine passed (one additional disclosure test beyond that discovery count).
Six browser protocol parity tests and six existing JavaScript suites passed.
ASGI HTTP checks passed for /test, the demo flag, Helena-only /voices and secret
redaction. Browser automation could not reach localhost (timeout); physical
playback, microphone A/B testing and listening acceptance remain manual.
No native telephony or production tests were performed.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe -m unittest tests.test_helena_demo -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_session_transport_parity.py
Get-ChildItem tests/*.cjs | ForEach-Object { node $_.FullName }
```

The parity module needs discovery with `-s tests` for its fixture imports.
Regression logs include intentionally failing simulated acceptance fixtures;
the unittest summary determines suite success.

## Exact changed files and rollback

Modified: main.py; voicebot/config.py; voicebot/response_generator.py;
voicebot/web_ui.py.
Added: voicebot/demo_tts.py; scripts/run_helena_demo.py;
scripts/preview_helena.py; tests/test_helena_demo.py; this document.

Rollback activation: stop only the demo terminal with Ctrl+C. If set manually,
remove LISA_INTERNAL_DEMO from that shell, then use the original application
launch procedure. The telephone gateway needs no rollback or restart.

For source rollback, preserve all uncommitted work first and review individual
hunks. Do not restore files wholesale from fe21e1f: subsequent conversation and
listening corrections share those files. The opt-in launcher can simply remain
unused. Do not use a repository-wide reset.
No credentials, models, production files or services are changed by rollback.

Remaining limits: physical browser listening and barge-in with real microphones
are not verified here; recognition uncertainty remains dependent on Nova-3 and
room acoustics. The browser rate control remains locked; the provider now uses speed 1.15.
No production use or voice-provider licensing approval is implied.

## Demo conversation correction

The requested introduction now applies to both initiation modes and the browser
preview. Legacy campaign defaults retain their original wording for non-demo
services. Demo fallback responses use "your AI assistant"; already delivered
introductions are not repeated during ordinary recovery. Explicit identity
questions still receive truthful answers. Campaign updates preserve the demo
flag and its selected introduction.

Root cause: greeting recovery, unclear-input, identity and purpose paths could
ask permission without recording permission as the pending question. The next
affirmative was processed as a greeting response and asked permission again.
These demo paths now record the pending permission prompt; permission itself
remains false until an affirmative is understood. Initial greetings and uncertain
answers do not grant permission. Transfer consent checks are unchanged.

Repeat requests recover the last actual question, including after a hold, without
advancing state, granting permission, resetting context or invoking automatic
anti-repetition paraphrases. The demo explicitly recognizes "Please repeat the
question". Existing session generation and STT deduplication are unchanged; no
text-only deduplication was added because identical words can answer different
questions legitimately.

Acknowledgments use deterministic categories: "Okay, got it.", "Alright, thank
you.", "Thanks for confirming." and "I understand." Consecutive identical
acknowledgments are avoided. Stop/refusal/opt-out handlers take precedence.

Correction files: main.py, voicebot/demo_tts.py, voicebot/state_machine.py,
voicebot/response_generator.py, tests/test_helena_demo.py, the new
tests/test_helena_conversation.py, and this document. Audio providers, connection
reuse, STT, gateway configuration, routing and transfer implementations are
unchanged. The full working tree also contains the earlier uncommitted Helena
implementation; retain it when reviewing this correction.

Correction verification: 17 demo tests passed; all six JavaScript suites passed;
the rendered demo HTML contains the exact requested introduction while ordinary
browser HTML remains unchanged. Full discovery ran 494 tests with one skip and
one timeout in the existing real-time identity/coverage test (492 passed). The
entire affected real-time module then passed all 53 tests, including that test,
without timeout changes. This is recorded as a non-reproduced timing failure,
not a clean full-suite pass. No fresh provider calls or deployment were needed
for these text/state corrections. Physical microphone acceptance remains manual.

## Latest speed/listening correction

See [the consolidated listening review](helena-listening-review.md) for current
1.15 provider speed measurements, full-duplex correction, exact additional files,
regression results and the physical microphone procedure. Earlier measurements
and test counts above describe their respective historical implementation stages.
