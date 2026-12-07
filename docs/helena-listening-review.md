# Helena browser listening and speed review — December 7, 2026

For the subsequent continuous-response streaming and jitter correction, see
[the performance review](helena-performance-review.md). Counts below describe
the earlier verified working tree; later local legacy wording edits affect tests.

Local, uncommitted demo changes on top of the earlier uncommitted Helena work.
No deployment, telephony change, provider replacement or microphone threshold change.

## Confirmed findings

1. A demo full-duplex playback completion/cancellation could reset Deepgram's
   unfinished caller turn buffer. A short interim at the end of bot playback
   reproduces this. The demo now preserves that buffer while caller speech is
   active or playback was cancelled. Legacy browser behavior and telephone
   handling are unchanged. Synthetic async endpoint measurements: baseline one
   reset, corrected demo zero resets; three subsequent PCM frames reach STT in
   both cases. Refusal during interruption still terminates appropriately.
2. Helena used default speed 1.0. The official [Deepgram REST specification](https://developers.deepgram.com/reference/text-to-speech/speak-request)
   supports `speed` 0.7–1.5. The demo now requests 1.15, includes speed in cache
   identity, and retains PCM24k streaming and connection reuse. Browser source
   playback rate remains unchanged; no pitch-shifting resampling is introduced.
3. Existing logs cannot explain historical `outcome=None` or the physical noisy
   room stall. A null conversation outcome is not a disconnect cause. New demo
   categories distinguish End-button intent, conversation terminal outcome,
   transport closure and session errors; unexpected closure does not establish
   whether browser, server or network caused it.

## Microphone audit

Capture requests echo cancellation and noise suppression; AGC remains off by
default. Supported constraints and actual track settings are now shown separately.
Null means the browser did not report a setting, not successful activation.
Actual settings still do not prove acoustic effectiveness.

The existing 4096-sample callback downsamples PCM to 16 kHz and continues sending
during and after playback. The new JS test observes both frames. The demo ignores
callbacks from an obsolete socket; Start still creates only one socket. No new
audio dropping/backpressure policy was added. Buffered bytes and frame age expose
capture/network stalls. Resume Audio resumes a suspended context without reset.

Stable retains Silero .70/.35 thresholds, 128 ms onset, 300 ms pre-roll and 416 ms
trailing audio. Quiet retains the accepted 448 ms pre-roll, bounded 8x gain and
continuous PCM policy. Quiet can amplify competing speech and is not a speaker
identity filter. Neither profile enables GTCRN. Existing optional experimental
GTCRN remains untouched; its filtering/calibration can remove quiet speech and
should not be enabled automatically to solve an unmeasured failure.

Turn-taking deliberately blocks speech during playback and the echo tail.
Use Full Duplex when testing interruptions. Full Duplex retains stricter Silero
onset confirmation during playback. No noise threshold, endpoint delay, consent
rule or STT provider behavior was weakened. VAD cannot establish participant
intent in background speech. Use the existing push-to-talk/review controls when
competing talkers make open-microphone consent unreliable.

Web Audio already schedules decoded segments consecutively. Added underrun count
and accumulated gap measurements expose late segments; no extra buffering delay
or per-segment pause was introduced.

## Measurements and limits

Same fixed fictional introduction, actual Deepgram output, cache disabled:

| Provider speed | WAV duration | First playable | Full synthesis |
|---|---:|---:|---:|
| 1.0, cold connection | 6.840 s | 1767.10 ms | 4636.24 ms |
| 1.15, reused connection | 5.960 s | 483.12 ms | 3098.98 ms |

Duration shortened 0.880 s (12.87%). Single samples, not latency percentiles.
Connection warming confounds latency comparison. WAV generation is verified;
pronunciation, perceived pitch/pace and physical microphone acceptance require
listening. Output: ignored `scratch/helena-speed/`. No physical noise-room
before/after success rate is available. Do not interpret HTTP success or energy
as semantic acceptance.

## Consolidated physical browser procedure

From the repository PowerShell terminal:

```powershell
.\.venv\Scripts\python.exe -m scripts.benchmark_helena_speed
.\.venv\Scripts\python.exe -m scripts.run_helena_demo
```

Open http://127.0.0.1:8381/test. Use consenting internal testers and fictional
answers only. Listen to both speed WAVs at normal player speed. Open the demo
diagnostics and enable its checkbox before Start. It shows numeric/category
telemetry only, keeps no recording or transcript history, and resets between
sessions. Existing conversation UI/provider processing remains as before; this
is not a claim that the whole application never processes conversation text.

1. Select Stable, Bot-First, Full Duplex; verify reported AEC/NS, AGC and selected
   device. Keep microphone position and volume fixed throughout the comparison.
2. Run quiet-room, fan/AC and office-noise conditions with the same fictional
   questions/answers. Include normal speech, quiet speech, short "yes/no", slow
   speech and a pause mid-answer. Check initial words and exact question advance.
3. Repeat with Quiet Speech, changing profiles only between sessions. Repeat
   User-First and turn-taking separately; deliberate turn-taking gating is not a
   full-duplex failure. Do not change thresholds during the comparison.
4. Include silence, fan-only noise and background speech while the participant
   stays silent. No answer or consent should be inferred. Treat any unintended
   state advance as failure; stop open-microphone testing and use PTT/review.
5. Interrupt with fictional clarification, refusal, withdrawal and opt-out in
   separate sessions. Obsolete bot speech must stop, never replay, and no positive
   consent acknowledgment may replace a refusal. Verify final acknowledgment.
6. After every bot reply inspect frame count/age, VAD/gate, provider bytes and
   interim/final counters. Rising capture counts but a closed gate localizes the
   next investigation differently from stopped capture or a disconnected socket.
   Record responseMs (browser speech-to-playback estimate), firstPlayableMs
   (provider first WAV), underruns and gate rejection. Missing values are unknown.
7. On a stall, copy the numeric diagnostic panel before End, then after End.
   It captures profile, mode, effective processing flags and close code. Preserve
   only fictional test data. Record word omissions manually; the panel deliberately
   does not save transcripts. End must show `user_end_requested`; an unrequested
   socket close shows its code and `unexpected_transport_close`.

Acceptance: no clipped/missing initial words, no duplicate intro or answer advance,
no stale playback after interruption, capture resumes after every reply, noise
alone produces no progression, uncertainty asks clarification, all stop requests
prevail. Compare latency with identical conditions and report actual samples;
human pace/clarity approval and physical noise reliability remain pending.

## Files changed for this correction

Final verification: full discovery ran 498 Python tests in 168.645 seconds,
497 passed and one skipped, with no failures. This includes the six browser
transport parity tests and existing Stable/Quiet profile tests. All 21 focused
Helena tests passed separately. Six existing JavaScript suites plus the new
listening suite passed (seven total). ASGI `/test` serving passed. Browser tests
use mocked devices/audio clocks, not a physical microphone. The full log is in
ignored `scratch/helena-listening-regression.txt`; intentional failure-fixture
output follows the successful unittest summary and is not a suite failure.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_helena*.py'
Get-ChildItem tests/*.cjs | ForEach-Object { node $_.FullName }
```

Modified: `voicebot/demo_tts.py`, `voicebot/session.py`, `voicebot/web_ui.py`,
`tests/test_helena_demo.py`, `docs/helena-internal-demo.md`.
Added: `scripts/benchmark_helena_speed.py`, `tests/test_helena_listening.py`,
`tests/helena_listening_ui.cjs`, `docs/helena-listening-review.md`.
Earlier uncommitted conversation/launcher/main/config changes are preserved.

Rollback activation: Ctrl+C in the demo terminal only. Do not reset the working
tree or restart other services. To A/B provider speed use the benchmark rather
than changing the live demo. Stable remains the default microphone profile.
The recovered live gateway SHA256 remains
`03072d29c16c3cacd4e199066c0953bf3baddca5208dfa967b5a84d3c4fbc0a5`.
