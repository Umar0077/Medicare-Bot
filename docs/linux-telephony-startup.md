# Linux synthetic startup: exact assets and fail-fast diagnostics

## Confirmed cause and fix

On the reported Ubuntu 22.04.5 / Python 3.12.14 server at commit `0f6b642`, the
valid Silero model was named `silero_vad.onnx`. The runtime loads the **different
exact filename** `assets/silero/silero_vad_v5.1.onnx`. Model validation in another
process had checked the former, not the file requested by SmartMicrophone.

The resulting FileNotFoundError was sent as a transport error and not printed
by the old CLI. Bot-First waited for microphone readiness: STT was Connected,
one startup input packet arrived, but no introduction or generation started.
Zero audio was queued/dispatched/completed. The eventual `simulator.py:118`
TimeoutError was a downstream symptom, not an AudioSocket, decoder, AMI or
playback acknowledgment defect. User-First did not need automatic introduction
readiness, explaining its different result.

The server operator corrected the filename and reported PASS for 1/5/10 sessions
and all 16 integration tests, with all reservations released, zero session errors
and no external connections. Independently, an isolated Ubuntu 22.04/Python
3.12.14 container reproduced the original line-118 TimeoutError with the genuine
model under the wrong name. The new CLI reports `missing_required_asset` at
`asset_preflight` before providers/calls are created. With the exact verified
filename, ordinary synthetic decoding, dispatch, drain and acknowledgment run.

No timeout was increased, acknowledgment synthesized, provider bypassed or
conversation/audio behavior changed. Stable and optional Quiet Speech remain
unchanged. Production telephony flags remain disabled.

## Required filenames

| Asset | Repository location | Requirement |
|---|---|---|
| Silero VAD v5.1 | `assets/silero/silero_vad_v5.1.onnx` | Required by Stable, Quiet Speech and synthetic telephony |
| GTCRN | `assets/gtcrn/gtcrn_simple.onnx` | Only for its separate experimental enhancement path; not activated by this fix |
| Vosk small English model | `vosk-model-small-en-us-0.15/` with am/conf/graph etc. | Offline recognition/full regression assets; synthetic telephony uses fake STT |

Silero SHA-256:
`2623a2953f6ff3d2c1e61740c6cdb7168133479b267dfef114a4a3cc5bdd788f`

GTCRN SHA-256:
`b4718df6228e7bdf1a8a435cf98f838636eb2fd331acabf86ba87c5192ebcb87`

Pinned upstream sources and licenses remain in `assets/silero/PROVENANCE.txt`
and `assets/gtcrn/PROVENANCE.json`. Upstream Silero's URL ends in `silero_vad.onnx`;
when acquiring that pinned version, explicitly save it under the repository's
versioned filename. Do not use an arbitrary current model or disable the checksum.
ONNX files are ignored by Git; cloning the repository does not install them.

For an already-downloaded model, this local-only correction verifies the bytes,
refuses to overwrite a different installed file and does not remove the source:

```bash
cd /opt/medicare-lab/voicebot
# Activate the existing Python 3.12.14 environment first.
python - <<'PY'
from pathlib import Path
import hashlib
source = Path('assets/silero/silero_vad.onnx')
target = Path('assets/silero/silero_vad_v5.1.onnx')
expected = '2623a2953f6ff3d2c1e61740c6cdb7168133479b267dfef114a4a3cc5bdd788f'
if target.exists():
    if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
        raise SystemExit('Installed target has a different checksum; investigate without overwriting it.')
    print('Correct model already installed.')
else:
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise SystemExit('Source is not the pinned v5.1 model; no file written.')
    with target.open('xb') as output:
        output.write(data)
    print('Verified model copied to', target)
PY
python scripts/check_telephony_assets.py
```

Run verification as the same OS user and interpreter that runs the simulation.
If the exact path is present but unreadable, fix its approved ownership/permissions;
do not run production services as root or bypass asset verification.

## Diagnostics and startup behavior

`telephony/preflight.py` checks the exact path, readability and pinned SHA-256.
`run_simulation` checks before constructing admission state; direct `run_one`
checks before allocating an agent or creating providers. It never downloads,
renames or automatically accepts a differently named asset. The check works even
when another process (or an earlier call) has already loaded an ONNX model.

The CLI prints structured JSON to stderr and exits nonzero on preflight failure.
Distinct reasons are `missing_required_asset`, `unreadable_required_asset` and
`asset_checksum_mismatch`. The required absolute path and expected digest are shown.

For later failures, bounded reports identify the wait stage (`stt_connected`,
`first_playout` or `response_playout`), existing deadlines, Python/package versions,
microphone construction status, readiness, generation IDs, decoded/queued/dispatched
counts, pending frames, completion enqueue/receive counts, recent redacted errors
and session task location. They omit credentials, environment dumps, audio and
transcripts. Known initialization/technical failures fail immediately; genuine
stalls retain the original deadline and get contextual diagnostics.

An error-bearing microphone snapshot no longer incorrectly counts as model
readiness. This is reporting/telephony readiness validation, not a change to the
shared conversation engine or VAD thresholds. Playback completion still comes only
from the real synthetic decoder → resampler/framer → paced sink → drain path.
It remains simulated completion, never proof of caller audibility.

## Linux verification commands

From the repository root and the existing aligned environment:

```bash
python --version
python -m pip check
python scripts/check_telephony_assets.py
for n in 1 5 10; do
  python -m telephony --sessions "$n" --scenario handoff || exit 1
done
python -m unittest discover -s tests -p 'test_telephony_startup_diagnostics.py' -v
python -m unittest discover -s tests -p 'test_telephony_integration.py' -v
python scripts/verify_local_telephony.py
python -m unittest discover -s tests -v
for suite in phase8_browser_unit phase9_microphone_ui phase10_microphone_ui speaker_microphone_ui bot_first_ui quiet_speech_ui; do
  node "tests/$suite.cjs" || exit 1
done
```

These are local synthetic operations; keep `TELEPHONY_ENABLED`, `AMI_ENABLED`,
`VICIDIAL_ENABLED` and `TELEPHONY_ALLOW_LIVE_CONTROL` false. Run full regressions
in an isolated environment with outbound networking disabled: older provider
fallback tests can attempt connections. Existing tests write result JSON files,
so give their disposable work copy write permission; keep production mounts absent.

## Final regression report — December 3, 2026

| Verification | Result |
|---|---|
| Ubuntu 22.04.5 / Python 3.12.14, complete Python suite | **275 passed**, 72.991 s |
| Windows / Python 3.12.10, complete Python suite | **275 passed**, 86.020 s |
| Original Python tests | All **267 preserved** |
| New missing/unreadable/checksum/model/decoder/stall/readiness/drain tests | **8 passed** |
| Browser transport parity | **6 passed** within each Python suite |
| JavaScript on Windows Node 23.10.0 | All **6 suites passed** |
| Ubuntu synthetic matrix | **51 sessions passed**, all resources released, zero reported session errors |

The Ubuntu matrix covers opt-out/refusal/handoff at 1, 5 and 10 concurrent sessions,
plus User-First for each scenario. Linux containers had no network and no production
mounts; models were locally provided. The Ubuntu userspace is exact 22.04.5 with
baseline-pinned packages, running on Docker's WSL2 kernel; it is not a claim that
the remote server kernel was reproduced. The operator separately confirmed the
actual server's successful 1/5/10 handoff runs and all 16 integration tests.

Structured runtime versions, the before/after failure report and acceptance results
are in `linux-telephony-startup-results.json`. Local raw logs are under
`scratch/linux_playout/`. Hash/diff checks confirm that `voicebot/`, `main.py`,
`telephony/playout.py` and deployment templates are unchanged.

## Exact changed files

- `telephony/preflight.py`: exact required-asset validation before admission.
- `telephony/diagnostics.py`: bounded failure reports and typed failure/timeout errors.
- `telephony/simulator.py`: preflight, microphone-init tracking and stage-aware failures.
- `telephony/session.py`: readiness-error correction and diagnostic media counters.
- `telephony/__main__.py`: print structured failure JSON with nonzero exit status.
- `scripts/check_telephony_assets.py`: standalone offline validation command.
- `tests/test_telephony_startup_diagnostics.py`: eight focused regression tests.
- `assets/silero/PROVENANCE.txt`, `README.md`, `docs/telephony-operations.md`:
  exact filename/setup corrections.
- `docs/telephony-integration-readiness.md`: distinguish the earlier untested-Linux
  audit from this completed verification.
- This document and `docs/linux-telephony-startup-results.json`: findings and results.

No `voicebot/`, browser profile, playback implementation, Asterisk deployment
template, credentials or live-service configuration was modified. No deployment
or push was performed. The local Docker engine was started for this task; only
dedicated disposable network-disabled containers were used for execution.
