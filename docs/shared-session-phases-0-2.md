# Shared session extraction — Phases 0, 1 and 2

Completed locally on December 2, 2026. No telephony package, listener, call-control
client, deployment configuration, package installation, or production connection
was added. Phase 3 and later are not authorized by this implementation.

## Baseline and backup

The baseline was the complete local working tree, not just Git revision
`10d6281f6e0e54d48017953989b9254795b4a480`. It includes the existing uncommitted
Bot-First changes, tests, and refinement fixtures.

Local backup: `scratch/phase012_backup_20261202_223046/working_tree.zip`.
The sibling `manifest.json` records SHA-256 and size for every file. All 9,709
archived files were read back and verified against their original hashes.
Source size: 378,465,714 bytes; ZIP size: 174,277,118 bytes. Hidden files, Git
history, `.env`, ignored model binaries, the virtual environment, and historical
scratch evidence are included. Only the newly created backup directory itself
was excluded. This backup contains local credentials and must remain private.

Restore into a separate local directory first; verify the manifest before
selectively restoring anything to an active workspace. Do not overwrite newer
work or a running application. A copied virtual environment is an archival
snapshot, not a portable installation.

Reproduction inventory:

- `docs/baselines/phase012-requirements.txt`: exact installed package versions.
- `docs/baselines/phase012-baseline.json`: Python/OS/Node versions, source/test/asset
  hashes, and all Stable microphone settings.
- Python 3.12.10, Node v23.10.0, Windows 11 x64 baseline.
- Recreate dependencies only in a separate environment after approval; restore
  ignored model assets from the verified backup and check the recorded hashes.
- Configure authorized provider credentials privately. The inventory contains
  no credentials and does not make remote provider behavior reproducible.

Baseline verification: 171 Python tests passed in 51.527 seconds; all five
JavaScript suites passed. No existing test was edited, removed, or skipped.

## Architecture

```mermaid
flowchart LR
    UI[Unchanged browser /test] <--> WS[main.py WebSocket composition root]
    WS <--> BT[BrowserTransport]
    BT <--> PORT[SessionTransport / SessionInput]
    MEM[In-memory test transport] <--> PORT
    PORT <--> SESSION[ConversationSession]
    DEPS[SessionServices] --> SESSION
    SESSION <--> STT[Existing Deepgram / Vosk]
    SESSION <--> ENGINE[Existing conversation engine]
    SESSION <--> TTS[Existing TTS manager and cache]
    SESSION <--> VAD[Unchanged Phase 9 Stable microphone]
```

`main.py` still owns application resources, HTTP routes, the browser page,
prewarming, and `/ws/{client_id}`. The endpoint supplies explicit dependencies
and delegates to `ConversationSession.run()`.

`voicebot/session.py` owns the existing session orchestration: context, queues,
STT initialization/reconnection, microphone processing, fragment completion,
generation cancellation/rollback, speech synthesis, introduction readiness,
reset, terminal signals, and existing cleanup. Each instance is single-use.
Provider/microphone/prewarm factories remain late-bound at the composition root.
Shared application services remain application-owned.

`voicebot/session_ports.py` defines transport-neutral text, PCM input and
disconnect inputs, event output, encoded-audio output, and transport closure.
Sending output is not a playback acknowledgment. `TransportClosed` has no
FastAPI dependency.

`voicebot/browser_transport.py` alone adapts ASGI WebSocket messages and framework
disconnect exceptions. JSON serialization and binary output are unchanged.

This is a conservative first extraction, not a completed telephony abstraction.
The shared session intentionally retains the existing command/event vocabulary,
browser readiness/timing fields, and browser termination policy. A future adapter
must not fabricate browser playback acknowledgments or treat `[TRANSFER]` as a
verified telephone handoff. Telephone lifecycle and output PCM conversion remain
separate, unimplemented work.

## Preservation and verification

- The moved orchestration AST matches the original after reversing the 12
  documented transport substitutions and normalizing docstring indentation.
  Evidence: `scratch/phase012/extraction_equivalence.json`.
- All 66 inventoried existing source/test/asset files outside `main.py` and
  `README.md` retain their baseline hashes. Evidence: `scratch/phase012/preservation.json`.
- Phase 9 Stable remains threshold 0.70, end threshold 0.35, onset 128 ms,
  configured pre-roll 300 ms, and trailing silence 416 ms; no enhancement,
  foreground filter, adaptive filter, or microphone default was enabled.
- Deepgram protocols, Emma Neural configuration/rate, Silero, suppression,
  caching, engine rules, review/PTT safeguards, and browser JavaScript are unchanged.
- Final suite: **177 Python tests passed in 73.541 seconds** (171 originals plus
  six new transport/parity tests). Log: `scratch/phase012/final_python.log`.
- All five JavaScript suites passed again. Log: `scratch/phase012/final_javascript.log`.
- `git diff --check` passed.

The new golden protocol fixture was generated by executing the original endpoint
from the verified backup, with synthetic providers. It records transcripts,
control events, output audio hashes, state schemas, and final state for User-First
and Bot-First/reset/DNC flows. Both the extracted browser endpoint and a direct
in-memory transport must match it. Clock-dependent values and repeated state
refresh counts are deliberately excluded; existing timing tests remain intact.
Fixture provenance includes the original source SHA-256.

The JavaScript suites exercise real dashboard code with mocked browser/device
APIs. Existing FastAPI tests verify `/test`, HTTP endpoints, and WebSocket flows.
A separate loopback-only server with synthetic STT/TTS was started for visual
verification, but the preview browser and loopback HTTP probe timed out. Its
process was stopped. No visual browser pass or physical microphone/playback pass
is claimed. Some existing tests encounter sandbox DNS failures and exercise the
existing provider fallback; this run is not live cloud-provider acceptance.

## Commands

Run from the repository root with its existing environment:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node tests/phase8_browser_unit.cjs
node tests/phase9_microphone_ui.cjs
node tests/phase10_microphone_ui.cjs
node tests/speaker_microphone_ui.cjs
node tests/bot_first_ui.cjs
```

## Next review boundary

Before any external integration, confirm Asterisk version/module availability
and maintenance status (`chan_sip` is absent from upstream Asterisk 21+), VICIdial
build/API behavior, remote-agent identity/concurrency, caller-only media topology,
native closer-extension routing, and handoff/cancellation evidence.

Production authorization gates, durable DNC suppression, licensing, recording,
privacy, and organizational compliance approvals remain unresolved. The existing
prototype screening behavior was preserved; its flags are not newly represented
as a production enforcement mechanism. No live-call functionality is enabled.
