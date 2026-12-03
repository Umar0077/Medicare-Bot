# Lisa telephone semantic review

Source checkout: e725259. No production operations performed. The supplied reports embed `baseline: 9c0f134`; that metadata does not independently establish which server checkout produced the recordings.

## Actual recording evidence

[Timestamped directional dialogue](evidence/lisa-recordings-e725259/dialogue.md) and [word timings, confidence, source hashes and supplied reports](evidence/lisa-recordings-e725259/review.json) were produced from all four extracted scenario directories under `C:\Users\aliah\Desktop\Lisa-Telephone-Review`. Eight caller/bot WAVs were transcribed with authorized Deepgram prerecorded Nova-3, without keyword prompting. Four closer WAVs were analyzed as synthetic tones. These are machine transcripts, not a claim of human listening or original live STT callback contents. API reference: https://developers.deepgram.com/reference/speech-to-text/listen-pre-recorded

| Scenario | Duration | Overlap | Caller end to next bot onset | Baseline semantic result |
|---|---:|---:|---:|---|
| greeting | 12.82 s | 0 ms | 0.96 s | FAIL: purpose question answered with introduction |
| refusal | 11.96 s | 300 ms | 1.04 s | FAIL: qualification after explicit refusal |
| optout | 12.94 s | 860 ms | 0.88 s | FAIL: qualification after DNC request |
| interruption | 16.80 s | 1180 ms | 1.10 s | FAIL: introduction continues; acknowledgment falsely promises durable suppression |

Overlap uses 20 ms frames with RMS above 100 PCM units, explaining differences from the supplied 280/800/1120 ms figures. Response gaps use prerecorded ASR word boundaries, not instrumented live latency. No clipping found. Energy is not semantic acceptance. The interruption recording includes the final “Have a good day” through 15.77 s; it does not establish successful final delivery in every session.

All four introductions transcribe the company as “low insurance cost Medicare.” Configuration and TTS formatting retain `Low Insurance Cost Medicare`. No confirmed company-text truncation or substitution was found; listener perception and telephone pronunciation still require an actual listening retest. Emma Neural and +20% remain unchanged.

## Implemented corrections

- Internal gateway explicitly selects full duplex for its caller-only AudioSocket input. Previously it inherited turn-taking: microphone audio and Deepgram callbacks could be discarded during playback. Browser defaults are unchanged. Caller-only topology is required; this is not an acoustic echo canceller for a mixed conference feed.
- Caller onset can cancel a pending introduction and claims the introduction epoch so it cannot restart. Cancellation preserves in-progress Deepgram buffers instead of discarding the caller's first words.
- Telephone cancellation checks dispatched audio rather than requiring the browser-only `playback_started` event. A focused regression verifies that an interim caller result advances the playback generation and preserves recognizer buffers.
- Explicit stops cancel pending synthesis/playback and obsolete queued turns. A priority latch prevents a cancelled older turn from overtaking the stop. Repeated provider finals cannot cancel the terminal acknowledgment. Existing generation checks reject stale queued audio; bytes already transmitted to Asterisk cannot be retracted.
- NLU covers the actual recordings: calling-list removal, consent withdrawal and the purpose question. Punctuated “No. Thank you.” is recognized. Explicit DNC/refusal/withdrawal takes precedence over prompt-injection handling across conversation stages. Ambiguous input cannot establish consent.
- DNC acknowledgment ends this conversation and explicitly says permanent suppression cannot be confirmed. No durable DNC service was added or claimed.
- Telephone completion-ack timeout is reported as an error and cannot produce successful terminal delivery metadata. No timeout was increased.
- Private lab configuration supplies minimal local core configuration files, with CDR/CEL disabled. Production files are neither read/copied nor changed.
- Warning diagnostics retain sanitized channel-write/socket-send/socket-receive classifications. Asterisk 18.10.0 `app_audiosocket.c` warns when `ast_write` fails. The supplied report retained only source/category, so disconnect timing is a plausible explanation, not proof of a benign warning. Source: https://raw.githubusercontent.com/asterisk/asterisk/18.10.0/apps/app_audiosocket.c

Stable/Quiet profiles, Silero, noise suppression, browser echo cancellation, response caching, Nova-3 and Emma settings are unchanged. Existing higher VAD confirmation thresholds during playback remain in place.

## Controlled update and rollback

Final local verification (Windows/Python 3.12, external connections blocked during Python regression): **343 tests run in 131.780 seconds; 342 passed, one skipped** (Linux private UNIX control socket). This includes all six browser transport parity tests. All **11 focused semantic/diagnostic tests** pass (6.143 seconds), and all **six JavaScript suites** pass with mocked browser/device/audio clocks. `git diff --check` passes. Generated matrix-result timing files were restored to their original contents. The initial offline runner invocation lacked the repository in `PYTHONPATH`; correcting the invocation resolved its import errors without source changes.

These results do not establish physical browser microphone quality or post-fix native telephone semantic acceptance. No post-fix Asterisk process, provider speech call or deployed VICIdial operation was executed here. The actual supplied recordings fail semantic acceptance as listed above; live callback traces were not supplied. After-fix native latency, pronunciation and warning outcomes must be recorded rather than inferred from these unit tests.

Changed runtime files: `voicebot/session.py`, `voicebot/nlu.py`, `voicebot/state_machine.py`, `telephony/session.py`, `telephony/internal_gateway.py`, `telephony/asterisk_lab.py`, `scripts/verify_native_asterisk.py`.

Added review utility: `scripts/review_telephone_recordings.py`. Added focused coverage: `tests/test_telephone_semantics.py`. The only browser parity fixture changes in `tests/fixtures/session_protocol_baseline.json` are the two DNC acknowledgment strings; protocol events, audio fixtures and ordering are unchanged. This document and the two linked evidence files are the remaining additions.

To reproduce focused regression checks without cloud providers:

```bash
cd /opt/medicare-lab/voicebot
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -p test_telephone_semantics.py
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -p test_session_transport_parity.py
for suite in tests/*.cjs; do node "$suite" || exit 1; done
```

No commit/push/deployment was performed by this review. Review the diff and commit only these files (PowerShell, repository root):

```powershell
git diff --check
git add voicebot/nlu.py voicebot/state_machine.py voicebot/session.py telephony/session.py telephony/internal_gateway.py telephony/asterisk_lab.py scripts/verify_native_asterisk.py scripts/review_telephone_recordings.py tests/test_telephone_semantics.py tests/fixtures/session_protocol_baseline.json docs/lisa-telephone-semantic-review.md docs/evidence/lisa-recordings-e725259
git commit -m "Fix isolated Lisa telephone stop priority and duplex interruption"
git push origin HEAD
git rev-parse HEAD
```

Ubuntu commands below update only the reviewed checkout and restart only the dedicated test gateway. Substitute the printed commit hash for `REVIEWED_COMMIT`. Existing browser and Asterisk services must not be restarted. Run as the authorized repository operator, using the established acceptance account with access to the private control socket. Do not loosen permissions to obtain access.

```bash
cd /opt/medicare-lab/voicebot
test -z "$(git status --porcelain)" || exit 1
old_revision=$(git rev-parse HEAD)
printf '%s\n' "$old_revision" > "$HOME/lisa-semantic-rollback-revision"
git fetch origin
git show --stat REVIEWED_COMMIT
.venv/bin/python - <<'PY'
import asyncio
from scripts.telephone_acceptance import control, idle
h = asyncio.run(control({'op': 'health'}))
assert idle(h), 'Gateway must be idle before the controlled update'
PY
git merge --ff-only REVIEWED_COMMIT
sudo systemctl restart medicare-telephone-gateway.service
sudo systemctl is-active medicare-telephone-gateway.service
sudo systemctl show medicare-telephone-gateway.service -p NRestarts
curl --fail http://127.0.0.1:8380/health
```

Use the same authorized account/environment as the previously successful native acceptance. No infrastructure reinstallation, production dialplan changes or service reloads are required. Fresh directories preserve previous failures:

```bash
cd /opt/medicare-lab/voicebot
stamp=$(date -u +%Y%m%dT%H%M%SZ)
for scenario in greeting refusal optout interruption; do
  .venv/bin/python scripts/telephone_acceptance.py --authorized-synthetic \
    --module-dir /usr/lib/x86_64-linux-gnu/asterisk/modules \
    --scenario "$scenario" --output "/tmp/lisa-semantic-$stamp-$scenario" || break
done
```

Review both directional WAVs and fresh reports. Pass requires: first question answered without a redundant introduction; no qualification/transfer after refusal/withdrawal/DNC; obsolete introduction audio stops; exactly one appropriate acknowledgment completes; no claim of durable suppression; cleanup releases all reservations; browser remains healthy; no unexplained media failure. Capture onset/cancellation/completion times and actual transcript content. Any missing original callback trace must remain explicitly unknown. A successful synthetic 25003 endpoint is not deployed VICIdial transfer verification. Recordings and new ASR review directories must be fresh; preserve credentials outside reports.

Rollback while the gateway is idle, using the recorded revision and only the changed runtime files (retains history; no hard reset):

```bash
cd /opt/medicare-lab/voicebot
old_revision=$(cat "$HOME/lisa-semantic-rollback-revision")
git restore --source="$old_revision" -- voicebot/nlu.py voicebot/state_machine.py voicebot/session.py telephony/session.py telephony/internal_gateway.py telephony/asterisk_lab.py scripts/verify_native_asterisk.py
sudo systemctl restart medicare-telephone-gateway.service
sudo systemctl is-active medicare-telephone-gateway.service
curl --fail http://127.0.0.1:8380/health
```

Rollback leaves intentional local modifications; do not blindly pull over them. Never restart production Asterisk or change ports 8380/9021–9023. Durable suppression, production authorization and deployed VICIdial contracts remain external blockers. Post-fix native audio quality, interruption latency and private-config warning resolution are unverified until this controlled Ubuntu retest.
