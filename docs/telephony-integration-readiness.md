# Consolidated local integration-readiness review

December 2, 2026. **Local synthetic verification passed; actual environment
integration remains blocked on external evidence, platform validation and
authorization.** No production connection, native API submission, telephone call,
disposition, deployment or dependency installation occurred.

## Final results

**253 Python tests passed in 72.221 seconds**, retaining all previous 250 and
adding three regression cases. **All five JavaScript suites and six browser
protocol parity tests passed.** The complete 51-session matrix and refreshed
24-variant offline audio benchmark passed. Temporary preview server exited
normally after its bounded run; no listener was left running by this review.

SHA-256 comparison preserved 93 of 97 inventoried existing files. The four
changed files are `telephony/config.py`, `telephony/session.py`,
`docs/telephony-operations.md` and `README.md`. No `voicebot/`, `main.py` or
pre-existing test file changed. Source snapshot ZIP integrity and
`git diff --check` passed; telephony modules and verification scripts compiled.
The existing full backup remains untouched.

New files: `tests/test_telephony_readiness.py`,
`scripts/audit_local_runtime.py`, `scripts/verify_local_telephony.py`, this report,
`docs/telephony-admin-evidence.md`, `docs/telephony-isolated-lab-acceptance.md`,
`docs/telephony-readiness-results.json`, `docs/baselines/readiness-runtime.json`
and `docs/baselines/readiness-windows-py312.txt`.

| Scenario | Sessions | Wall ms | CPU ms | RSS after MiB | Max per-call queued frames |
|---|---:|---:|---:|---:|---:|
| Opt-out | 1 | 1030.8 | 515.6 | 123.84 | 5 |
| Opt-out | 5 | 646.6 | 140.6 | 124.53 | 11 |
| Opt-out | 10 | 847.4 | 328.1 | 125.79 | 11 |
| Refusal | 1 | 567.8 | 62.5 | 126.59 | 5 |
| Refusal | 5 | 810.8 | 406.2 | 127.79 | 8 |
| Refusal | 10 | 988.4 | 515.6 | 130.96 | 8 |
| Handoff | 1 | 567.1 | 93.8 | 130.98 | 5 |
| Handoff | 5 | 899.8 | 421.9 | 131.16 | 8 |
| Handoff | 10 | 1257.6 | 796.9 | 133.36 | 8 |

All outcomes matched their scenarios: DO_NOT_CALL / NOT_INTERESTED /
TRANSFER_READY, with verified handoff only after explicit matching simulated
evidence. Three additional User-First cases matched these outcomes. Resource
reservations ended at zero throughout. These shared-process measurements use
fake providers and virtual playout; RSS includes retained models/cache and is
not per-call memory or production capacity evidence.

Refreshed audio benchmark: zero clipped samples, exact packet/whole-buffer
resampling continuity; mean offline Vosk WER 10% original, 6.67% narrowband,
8.33% resampled, 6.67% mu-law round trip, 10% ordinary noise, 33.33% interrupted.
Wall time 20.881 s, CPU 20.031 s; maximum fixture conversion p95 0.1239 ms per
chunk. Four synthetic speech fixtures do not establish codec superiority,
Deepgram/PSTN quality, caller audibility or mixed-speaker safety. Timing is host
load dependent; the final regression and audio run shared the workstation.

## Defects found and fixed

Only `telephony/session.py` and `telephony/config.py` changed application behavior
in this review:

1. Duplicate `audio_end` events could spawn two drain acknowledgments for one
   generation. The adapter now records the ended generation and acknowledges once.
2. Truncated EOF raised a parser exception without latching a technical outcome
   or notifying the shared receiver. It now records technical failure and enqueues
   disconnect before propagating the parser error.
3. Direct configuration construction accepted nonfinite/fractional buffer and
   capacity values, deferring failure into allocation. Resource/rate/frame counts
   now require positive integers; all existing default values are unchanged.

The defects were reproduced by failing tests before correction. Evidence:
`scratch/readiness/defects_before.log`, `defects_after.log` and `config_before.log`;
the final regression includes all three corrected cases.
New regressions are in `tests/test_telephony_readiness.py`. The browser/shared-core
conversation logic, providers, voice/rate, Stable audio and previous tests were
not edited. No unsupported claim of defect-free production readiness is made.

## Verification results

- The first corrected run passed **252 Python tests in 72.511 seconds**. Final
  regression also includes the configuration-validation test; see the final
  results section below. All prior 250 tests are retained.
- **Five JavaScript suites passed**: Phase 8, Phase 9, Phase 10, speaker microphone
  and Bot-First UI suites. Tests retain their original assertions.
- Full-suite coverage includes malformed/split/oversized media, invalid UUIDs,
  handshake/idle deadlines, provider initialization failure, interrupted/obsolete
  playout, sink failure, ambiguous/failed transcripts, unknown handoff/timeouts,
  observer gaps, consent withdrawal, disposition conflicts, admission/collision,
  terminal-event ordering and independently failing/timed-out cleanup.
- A separate matrix ran optout/refusal/handoff at **1, 5 and 10 concurrent
  sessions**, plus User-First for each scenario: **51 synthetic sessions**. Every
  run released active/pending/provider/queue reservations; agents were distinct.
  Outbound socket connect/connect_ex were forbidden during scenario execution
  (after Windows event-loop self-pipe initialization).
- `/health`, `/ready`, `/test`, `/voices`, `/campaign` and `/metrics` returned HTTP
  200 in the in-process ASGI application using fake providers. `/test` matched
  the existing HTML exactly. These checks do not certify actual cloud availability.

Evidence is in `scratch/readiness/`, with a versionable consolidated record in
`docs/telephony-readiness-results.json`. Reproduction commands:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe scripts/verify_local_telephony.py
.\.venv\Scripts\python.exe scripts/audit_local_runtime.py
node tests/phase8_browser_unit.cjs
node tests/phase9_microphone_ui.cjs
node tests/phase10_microphone_ui.cjs
node tests/speaker_microphone_ui.cjs
node tests/bot_first_ui.cjs
```

## Browser verification limits

Backend/static-route checks, exact protocol parity, Bot-First/User-First/reset,
interruption and safeguards passed automated verification. Browser implementation
and Stable configuration hashes were preserved. A temporary loopback-only
preview used fake STT/TTS and no live providers; it was bounded to shut down.

Actual rendering could not be verified: the in-app browser timed out reaching
127.0.0.1; the selected native Chrome window remained minimized and the available
control could not obtain its state, including after a launch/retry. No production
administration page was opened. Therefore **visual /test, actual microphone,
audible playback and human interaction acceptance remain pending**. “Fully
functional in a physical browser” is not established by this review.

## Runtime assets and reproducibility

`pip check` reported no broken requirements. The audit inventoried 50 installed
distributions and 32 model/license/fixture files totaling 89,404,244 bytes, with
SHA-256 per file. Exact versions and wheel tags are in
`docs/baselines/readiness-runtime.json`; pins are in
`docs/baselines/readiness-windows-py312.txt`. They are observed Windows inventory,
not a hash-locked, clean-rebuilt or Linux-tested dependency set.

- Python 3.12.10 / Windows x64 and Node 23.10.0 were used. `requirements.txt`
  contains broad ranges; fresh resolution may change dependencies. No wheelhouse
  or package artifact hashes were produced and no clean install was performed.
- Silero v5.1 ONNX is present and matches the source's pinned SHA-256
  `2623a2953f6ff3d2c1e61740c6cdb7168133479b267dfef114a4a3cc5bdd788f`.
  ONNX CPU inference ran on a 512-sample zero frame.
- Local Vosk `vosk-model-small-en-us-0.15` loaded. Its am/conf/graph and remaining
  files are inventoried. Model lookup is relative to the working directory: run
  from the repository root. Large-model availability is not assumed. Vosk is
  required for offline recognition/fallback, not scripted fake STT.
- Optional GTCRN ONNX passed its pinned checksum/load and finite zero-frame
  processing check. It remains outside the Stable default configuration.
- RNNoise comparison uses `assets/rnnoise/rnnoise.dll` through an explicitly
  Windows-specific loader. It is not required for the Stable/simulation pipeline;
  Linux comparison needs a separately validated library/loader, not copying a DLL.
- Model licenses/provenance are present. They are asset provenance, not approval
  for production voice-provider usage. Browser code is embedded locally; no new
  frontend package or CDN dependency was introduced.

## Linux compatibility status

Update: the subsequent [Linux startup verification](linux-telephony-startup.md)
executed Ubuntu 22.04.5 / Python 3.12.14 regressions and corrected the required
Silero filename documentation. The paragraph below records the earlier audit's
environment limitations, not the latest verification status.

**Not executed on Linux.** WSL inventory returned E_ACCESSDENIED; the Docker
Linux engine pipe was absent. No environment was started, installed or altered.
Installed NumPy, ONNX Runtime, miniaudio and Vosk wheel tags are Windows x64, so
copying `.venv` is not a Linux reproduction strategy.

The telephony implementation uses portable asyncio/stdlib/NumPy interfaces, but
that source review is not execution evidence. Before lab use, select the actual
Linux architecture and Python version, resolve approved matching wheels/native
dependencies, retain artifact hashes, recreate a clean environment and run the
entire regression/matrix there. Verify ONNX/Vosk ABI/load/inference, model file
permissions and case-sensitive paths, miniaudio decode, process memory reporting,
signal/cancellation handling and real monotonic pacing. Set repository-root cwd.
Do not silently skip model-dependent tests or enable alternative audio profiles.

## Compatibility classification

| Classification | Evidence / boundary |
|---|---|
| Implemented locally | Framing, PCM conversion, shared transport, registry/availability, lifecycle, cleanup, simulated contracts, journal and diagnostics |
| Simulated | STT transcripts, tone TTS, virtual playout, AMI source, native control/disposition acknowledgments and explicit handoff evidence |
| Verified against public source/specification | Asterisk 18 app/resource relationship and conservative 8 kHz contract; protocol framing; AMI per-channel semantics; public API field distinction |
| Manager-confirmed target metadata | Asterisk 18; VICIdial 2.14-934a/build 250103-0843; inventory 15051–15099 (49); ingress 79791; closer 25003 |
| Not verified on installation | Loaded modules/patches, Linux runtime, active-agent subset, media topology, API alias/customizations, route ownership, completion/disposition semantics |
| Outstanding approvals/controls | Lab scope, calling authorization, provider licensing, durable DNC and privacy/security review |

The official Asterisk 18 application depends on its resource module and does
not automatically answer; its resource's 8 kHz behavior remains our target profile.
[Official 18 application](https://github.com/asterisk/asterisk/blob/18/apps/app_audiosocket.c),
[resource implementation](https://github.com/asterisk/asterisk/blob/18/res/res_audiosocket.c).
AMI Hangup pertains to an identified channel, not automatically every leg.
[AMI specification](https://docs.asterisk.org/Configuration/Interfaces/Asterisk-Manager-Interface-AMI/AMI-v2-Specification/).
The public API distinguishes call `value` and disposition `status`; `val` remains
unverified for the target build. [Agent API](https://vicidial.org/docs/AGENT_API.txt).

The detailed compatibility matrix is retained in `telephony-compatibility.md`.
The administrator evidence request is `telephony-admin-evidence.md`; the gated
synthetic lab plan with explicit pass/fail criteria is
`telephony-isolated-lab-acceptance.md`. These are prepared documents, not sent
requests or approval to run external tests. The disabled adapter remains intact.
