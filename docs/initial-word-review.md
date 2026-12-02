# Initial-word retention experiments — December 3, 2026

## Result and activation decision

The offline candidate fixes **audio retention for all 53 detected annotated speech
spans**, while retaining the previous reduction from 23 missed spans to 2. It
does not yet pass every acceptance condition, so **no application improvement is
activated**. Phase 9 Stable, Silero, browser echo cancellation, providers, conversation
behavior and all telephony configuration remain untouched.

The smallest tested successful audio-retention combination is bounded VAD-input
gain (maximum 8×, target RMS 0.02), 448 ms pre-roll, and original PCM continuity
through an open gate. It preserves the existing 0.70 onset / 0.35 closing
thresholds, four-frame (128 ms) confirmation and 416 ms tail. Bounded gain on
forwarded PCM additionally restores initial words in extremely quiet Vosk samples,
but introduces a normal-speech transcript difference requiring further validation.
No recognition result here establishes Deepgram or physical microphone performance.

## Failure locations established

1. **Confirmation consumes the rolling buffer.** Stable's nominal 300 ms pre-roll
   rounds up to ten 32 ms frames. Frames continue to be discarded while waiting
   for four qualifying onset frames. Gain improves the probabilities but cannot
   recover samples already discarded. A 448 ms buffer recovers the initial audio
   in the detected quiet/slow samples without changing confirmation timing.
2. **An open gate can erase resumed speech.** In the legacy profile, after two
   low-probability frames, subsequent PCM is replaced by zeroes until VAD recovers
   or the gate closes. Thus longer pre-roll cannot repair an onset occurring during
   a short pause inside an already-open gate. Continuous original PCM fixes this.
3. **Recognition can lose words even with complete PCM.** At 0.3% fixture amplitude,
   local Vosk omits “I have” from both slow and very-slow full ungated recordings.
   This isolates an additional recognition/level problem from gate clipping.
   Bounded forwarded-audio normalization restores these words in the candidate.

The continuity experiment reconstructs the original quantized PCM by action
timestamp in the offline harness. It is not a deployed transport adapter. No
candidate bypasses Silero, weakens playback protection or activates a noise model.

## Identical-fixture comparison

There are 69 cases per candidate and 55 annotated speech spans, including two
spans in each paused-speech case. Fifteen non-speech cases total 150 seconds per
variant. Input hashes match across candidates; fixtures are unchanged. Attenuation
is relative to synthetic recordings, not calibrated microphone loudness.

| Candidate | Missed spans | Detected spans losing first nonzero sample | Nonzero samples withheld within detected spans | Non-speech openings |
|---|---:|---:|---:|---:|
| Stable | 23 | 12 | 132609 | 0 |
| Previous gain 8× | 2 | 5 | 11349 | 0 |
| Gain + 448 ms pre-roll | 2 | 2 | 8629 | 0 |
| Gain + 640 ms pre-roll | 2 | 2 | 8629 | 0 |
| Gain + 1024 ms pre-roll | 2 | 2 | 8629 | 0 |
| Gain + 96 ms confirmation | 2 | 4 | 9967 | 0 |
| Gain + continuous PCM | 2 | 3 | 2720 | 0 |
| Gain + candidate buffering | 2 | 2 | 8629 | 0 |
| Gain + 448 ms pre-roll + continuous PCM | 2 | **0** | **0** | **0** |
| Above + bounded forwarded-PCM gain | 2 | **0** | **0** | **0** |

Candidate buffering retains up to 1024 ms after Silero first reaches 0.20,
expires the extended window after eight sub-0.20 frames, and still requires
0.70/four-frame confirmation. It does not outperform the simpler 448 ms buffer.
640 ms pre-roll plus continuity also loses zero nonzero samples; it provides
no measured advantage over 448 ms in this corpus. Shorter confirmation leaves
losses and is unnecessary, so it is rejected.

Metrics distinguish original padded-span boundaries from real quantized nonzero
samples. Some nominal initial-loss durations consist entirely of source silence;
they must not be reported as lost words. Nonzero samples in noisy mixtures can
include noise. Word preservation is checked separately using transcripts.
The two undetected cases remain quiet “Hello” and “B” with 0 dB office noise.
Zero non-speech openings on this corpus does not establish rejection of every
real environment. Other speakers and overlap are separately labeled speech;
VAD is not intended-speaker identification. Guarded echo remains blocked.

## Transcript and latency comparison

Local Vosk only, 49 referenced cases / 301 reference words, lowercase punctuation-
normalized word Levenshtein errors; number/letter spellings are not rewritten:

| Variant | Word errors | WER | Exact transcripts |
|---|---:|---:|---:|
| Stable reference | 161 | 53.49% | 8/49 |
| Previous gain 8× reference | 109 | 36.21% | 16/49 |
| Gain + 448 ms pre-roll | 111 | 36.88% | 14/49 |
| Gain + 448 ms pre-roll + continuity | 111 | 36.88% | 14/49 |
| Above + bounded forwarded gain | 92 | **30.56%** | **19/49** |

The first two recognition rows are the prior verified run, with the same input
hashes; current gate measurements rerun Stable and gain 8×. Decoder variation
and fallback-model quality limit comparisons of individual transcript tokens.
Raw strings and the full ungated control are retained in the JSON report.

Both extremely quiet slow samples regain “I have” with forwarded gain. However,
the normal-volume very-slow sample changes from “…and **I** am seventy four…”
to “…and am seventy four…”, and “Part B” is still misrecognized. Overall WER
improvement therefore does not demonstrate normal-speech nonregression. These
observations support withholding activation, not a claim about live Deepgram.

| Local timing, ms | Stable | Previous gain 8× | Gain + pre-roll + continuity |
|---|---:|---:|---:|
| Quiet slow first forwarding | 1568 | 1152 | 1152 |
| Quiet slow final acoustic end delay | 468.5 | 436.5 | 436.5 |
| Very quiet very-slow first forwarding | none | 1408 | 1408 |
| Very quiet very-slow acoustic end delay | none | 407.0625 | 407.0625 |

Speech starts at fixture time 1000 ms. Pre-roll/continuity and forwarded gain
produce **identical start/end event sequences to gain 8× on all 69 cases**.
They add no gate wait in this benchmark. They do send additional original audio,
which can affect provider throughput and finalization. Browser batching, network,
Deepgram, response generation and TTS latency were not measured. CPU p95 is in
the JSON and was measured under concurrent test load; frame compute p95 covers
the gate, excluding offline output normalization and recognition. Total CPU in
recognition rows includes Vosk. Neither is a production
performance certification. Long-pause gate closures are not equivalent to a
completed conversational turn; existing continuation tests remain required.

## Reproduction, files and rollback

Use the existing environment from the repository root:

```text
python scripts/benchmark_initial_words.py
python scripts/benchmark_initial_words.py --recognize --variants gain8_pre448_continuity --output scratch/initial_words/minimal-recognition.json
python scripts/benchmark_initial_words.py --recognize --variants gain8_pre448_continuity_outputgain --output scratch/initial_words/output-gain.json
python -m unittest discover -s tests -v
```

Different concurrent benchmark runs must use distinct output paths. No packages
or models were installed, and no external provider or dialer calls were made.

Changed: `scripts/benchmark_quiet_speech.py` adds offline overrides, original-PCM
continuity, bounded output gain and nonzero-sample retention metrics.
Added: `scripts/benchmark_initial_words.py`,
`tests/test_initial_word_experiments.py`, this report, and
`docs/initial-word-results.json`. Tests prove buffering preserves ordered PCM
without duplicate delivery or delayed confirmation, candidate storage stays bounded,
echo blocking clears it, and the legacy resumed-speech zeroing is reproducible.

The baseline snapshot is `scratch/initial_words/baseline.zip` with `hashes.json`.
Hash comparison confirms all snapshotted application sources, existing tests and
telephony/deployment files remain unchanged; only the benchmark script changed.
No runtime rollback is needed. Stable remains onset 0.70, closing 0.35, confirmation
128 ms, pre-roll 300 ms, tail 416 ms, enhancement none and no gain normalization.
Do not reset Git or overwrite earlier uncommitted changes to remove experiments.

## Remaining acceptance gates

Final regression checkpoint: **260 Python tests passed in 72.515 seconds**,
preserving all original 256 and adding four focused experiment tests. All five
JavaScript suites passed again (phase8 browser, phase9 microphone, phase10
microphone, speaker/microphone and Bot-First). All six browser transport parity
tests passed within Python. These are automated tests, not physical browser proof.
Logs are in `scratch/initial_words/python-tests-final.log` and the five named
JavaScript logs; structured results are included in `initial-word-results.json`.

Activation requires repeatable transcript nonregression on normal speech, reliable
short-word handling in the difficult noise mixtures, real-provider preservation of
the now-complete quiet PCM, and acceptable measured response latency. Physical
browser capture/echo tests are still needed. The offline evidence fixes the
identified buffering/continuity loss but does not satisfy every requested gate.
No change to production, deployment, SIP configuration or GitHub was made.
