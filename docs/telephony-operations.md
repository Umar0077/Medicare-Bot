# Local simulation operations

Latest consolidated verification and dependency/platform audit:
`telephony-integration-readiness.md`. Administrator evidence requirements:
`telephony-admin-evidence.md`. Separately authorized lab pass/fail plan:
`telephony-isolated-lab-acceptance.md`. No external adapter is enabled by these plans.

Confirmed target inventory is recorded in `telephony/target.py`, separately from
simulation settings. The runner defaults to the Asterisk 18 8 kHz media profile.
The 49 fictional remote-agent slots start unavailable at the registry level;
the CLI explicitly supplies its configured synthetic subset. Default active
capacity remains 10, not 49. Diagnostics now include `synthetic_remote_agent`.
No deployment identifiers become executable destinations.

Before an authorized isolated integration test, obtain:

1. Asterisk 18 point release/patch inventory and read-only module/application
   evidence for chan_sip, app_audiosocket and res_audiosocket; chan_audiosocket
   only if the chosen topology uses it. Verify codec translation support.
2. Version-matched VICIdial 2.14-934a/build 250103-0843 API handler/documentation,
   explicitly resolving `val` versus `status`, call identity, disposition timing
   and termination ownership. No substitutions based only on public docs.
3. Enabled/available remote-agent subset and ownership policy; ingress 79791 and
   closer 25003 dialplan contexts; caller-only versus mixed audio; channel,
   linked/native IDs and conference event traces.
4. Written isolated-lab scope, network/authentication design, test accounts and
   allowed synthetic traffic. Production dialers remain excluded.
5. Calling authorization, provider/voice licensing, privacy/security approval
   and durable DNC enforcement. These remain outstanding; synthetic success
   does not satisfy them. Any conditional lab-only exemption must be explicit.

Only then review and authorize the separate network-adapter implementation and
lab test plan. This build still has no activation path for real telephony.

Run from the repository root using the existing virtual environment:

```powershell
.\.venv\Scripts\python.exe -m telephony --sessions 1 --scenario optout
.\.venv\Scripts\python.exe -m telephony --sessions 5 --scenario refusal
.\.venv\Scripts\python.exe -m telephony --sessions 10 --scenario handoff
```

The standalone runner prints synthetic session/call IDs, media format, engine
stage, input/output counts, processing percentiles, queue depth/age, call/handoff
and termination state, cleanup results, capacity and errors. A null termination
means no caller-disconnect observation was supplied. Completed AI cleanup does
not invent hangup. The handoff scenario supplies fictional completion evidence.

No listener, production endpoint, actual dialer request or SIP call is available.
Imports do not start telephony, and main.py does not import/start this package.
The CLI reads process environment only. `.env.telephony.example` describes
supported fields and comments on future requirements; it is not auto-loaded.
Leave all external feature flags false. Any true external flag is rejected.
No credentials are required for fake providers. The required Silero asset is
exactly `assets/silero/silero_vad_v5.1.onnx`, not the upstream download basename
`silero_vad.onnx`. Validate it with `python scripts/check_telephony_assets.py`
before simulation. The CLI now rejects missing, unreadable or checksum-mismatched
assets before admitting calls; it never downloads or renames a model automatically.
See [Linux setup and failure diagnostics](linux-telephony-startup.md) for the pinned
checksum, safe filename correction and Linux verification commands. GTCRN is not
used by Stable/synthetic telephony; the separate recognition benchmark needs Vosk.

The CLI uses a virtual playout clock to make tests fast and deterministic.
Queue ages are simulated time; processing/wall/CPU times are measured host time.
The playout component also has a real monotonic clock implementation. Physical
speech delivery, scheduler jitter under a real media connection and audibility
are not certified by virtual-clock output.

## Reproduce validation

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_telephony_*.py' -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node tests/phase8_browser_unit.cjs
node tests/phase9_microphone_ui.cjs
node tests/phase10_microphone_ui.cjs
node tests/speaker_microphone_ui.cjs
node tests/bot_first_ui.cjs
node tests/quiet_speech_ui.cjs
.\.venv\Scripts\python.exe tests/benchmark_telephony_audio.py
```

The audio benchmark derives six variants of each of four existing authorized
synthetic speech fixtures. It writes 24 local WAV files and JSON results under
`scratch/telephony_foundation/`. It uses offline Vosk; no new cloud-provider
access is needed. Generated artifacts are ignored by Git. A sanitized benchmark
record is retained in `docs/telephony-benchmarks.json`.

## Baseline and recovery

The existing 9,709-file hash-verified complete working-tree backup remains at
`scratch/phase012_backup_20261202_223046/working_tree.zip`, with its manifest.
It contains private environment data and must remain local. This cycle added
`scratch/telephony_foundation/incremental_baseline.zip`, baseline source hashes,
dependency inventory and baseline test logs rather than another large archive.
No user changes were stashed, reset, committed, pushed or discarded.

Restore archives into a separate local directory, verify hashes, then compare
only selected source files before restoring. Never overwrite newer user changes
or restore archived credentials to shared storage. The phase 0-2 report records
the original backup verification and environment inventory.

## Operational limits

Default admission is 10 active, 10 pending and 10 provider reservations. Output
buffer cap is two seconds per call; shared queued-frame budget is 1,000, including
input queue frames. Frame payload cap is 4,096 bytes. Defaults: initialization
5 seconds, idle 30 seconds, handoff 5 seconds, per-resource cleanup 1 second.
These limits are development defaults, not production capacity recommendations.

`CallRegistry.expire()` and `CallLifecycle.check_timeout()` are explicit supervisor
hooks tested with synthetic clocks; no daemon invokes them in the background.
An eventual listener must own a bounded supervisor loop and shutdown process.
AMI is a fake stream/observer interface, not a reconnecting network client.
Generated output is a tone; transcripts are scripted; background-speaker
rejection tests exercise ambiguity metadata, not deployed speaker separation.

Journal writes accept categorized synthetic fields only. Optional JSONL output
must use a new local file; existing nonempty files are rejected. Capacity
exhaustion raises instead of silently discarding opt-out history. The default
CLI journal is in memory and is not durable production persistence. Metrics
have independent liveness and simulation-readiness checks; external readiness
is always false. Do not confuse engine readiness with environment approval.

## Next authorized stage

The reusable local components are ready for review and further isolated tests.
An actual Asterisk/VICIdial lab requires the compatibility information and
approvals in `telephony-compatibility.md`, then separately scoped network
adapters, authentication, verified native operations and lab evidence. Physical
browser microphone/playback and visual acceptance also remain pending. No
production-readiness or live-call-capacity claim is made.
