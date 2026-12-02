# Confirmed-environment implementation report

Local changes only, December 2, 2026. This updates the earlier foundation report;
no production portal, dialer, live API, SIP call or deployment was accessed.
Only public official documentation/source was consulted externally. No package
was installed or upgraded. A local 88-file source snapshot and SHA-256 inventory
were preserved under `scratch/environment_update/` before changes.

## Updated compatibility matrix

| Area | Confirmed target | Implemented locally | Still pending |
|---|---|---|---|
| Asterisk | Major 18, intended chan_sip | 8 kHz target media profile | Point release/patches; installed/loaded modules and codec translation |
| VICIdial | 2.14-934a / 250103-0843 | Typed remote-agent semantic validator and simulated control | Matching deployed handler/documentation and actual parameter behavior |
| Agents | 15051–15099; 49 supplied | 49 fictional slots; explicit availability and exclusive atomic allocation | Enabled/logged-in/available subset and topology |
| Ingress | 79791 | Non-operational target metadata | Dialplan context, caller-leg identity and media routing |
| Closer | 25003 | Metadata allowlist; only SIM_CLOSER executable | Native extension routing and completion evidence |
| Superseded closer | 25002 | Rejected target; no active default | None; do not restore it |
| API parameters | Public `value` is call identity; `status` is disposition | Reject undocumented `val`; validate fields without building requests | Whether target build supports any alias/customization |
| Outcomes | Intent/acknowledgment/evidence remain distinct | Correlation, withdrawal, unknown outcomes, termination and cleanup tests | Actual disposition mapping and write timing |

The public Agent API is newer than the specified build. The precise deployment
cannot be verified from its version label alone. Source review and references
are in `telephony-compatibility.md`; no claim of exact deployed API equivalence
is made. The official Asterisk 18 resource code, rather than the latest generic
protocol's broader rate list, determines the conservative 8 kHz target profile.

## Implemented files

New:

- `telephony/target.py`: immutable confirmed metadata and fictional agent roster.
- `tests/test_telephony_environment.py`: inventory, collision, admission,
  setup-failure cleanup, parameter, identity, outcome and AMI semantics tests.
- `tests/fixtures/remote_agent_contract.json`: fictional transfer, hangup and
  intentionally unsupported parameter fixtures.
- `docs/telephony-environment-update.md` and `telephony-environment-results.json`:
  this report and detailed benchmark evidence.

Modified:

- `telephony/config.py`: target/generic media profiles; target rejects 16 kHz wire audio.
- `telephony/models.py`: distinct fictional agent defaults for independent calls.
- `telephony/registry.py`: locked availability, allocation and exclusive ownership;
  safe reuse after release, failed admission and expiry.
- `telephony/vicidial.py`: target version/build metadata, strict local contract
  validation, call/agent ownership checks and simulated transfer/hangup control.
- `telephony/simulator.py`: explicit fictional availability, registry allocation,
  native contract simulation, provider-setup rollback and correct media frame type.
- `telephony/session.py`: includes fictional remote agent in diagnostics.
- `telephony/ami.py`: auxiliary-channel termination is not caller disconnect;
  ringing is not an answer.
- `.env.telephony.example`: target metadata comments, 8 kHz profile and unchanged
  disabled external flags. No endpoint or credential was added.
- `README.md`, `docs/telephony-architecture.md`, `telephony-compatibility.md`,
  `telephony-operations.md`, `telephony-acceptance.md`: current diagrams, evidence,
  version-specific constraints and prerequisites.

The browser application, shared conversation core/ports, STT/TTS engines,
Stable microphone settings, voice/rate, caches and all pre-existing tests were
unchanged in this update. Generic 16 kHz remains available only as explicit
simulation capability; it does not alter the browser or imply target support.

## Measurements

Final regression: **250 Python tests passed in 104.160 seconds**: 177 original
tests plus 73 telephony tests, including 14 added in this environment update.
The six existing browser transport parity tests passed within that run.
All five JavaScript suites passed: phase8_browser_unit, phase9_microphone_ui,
phase10_microphone_ui, speaker_microphone_ui and bot_first_ui. No existing test
was weakened, removed or skipped. Full logs: `scratch/environment_update/regression.log`
and the five suite-named logs. Provider DNS/fallback warnings in existing browser
tests do not establish provider availability; debug scheduler warnings also
occurred. This is correctness verification, not a real-time deadline guarantee.

The unchanged prior 236-test baseline was preserved in the snapshot; the first
post-change full run passed 248 tests in 69.283 seconds. The final run adds
provider-setup failure cleanup and explicit generic-profile integration coverage.
All 18 telephony modules compiled; `git diff --check` passed. CLI smoke command
`python -m telephony --sessions 1 --scenario handoff` exited successfully, with
only a simulated verified handoff and zero final resource reservations.

SHA-256 comparison retained 75 of the 88 inventoried files unchanged; the 13
changed baseline files are the seven telephony implementation modules, four
existing telephony documents, example configuration and README listed above.
All `voicebot/` files, `main.py` and pre-existing test files retained their hashes.

New benchmark artifacts: `docs/telephony-environment-results.json` and local logs
under `scratch/environment_update/`. The 1/5/10 tests used distinct fictional
agents, real shared-core/VAD/cache code, scripted STT, tone TTS and virtual playout.

| Sessions | Wall ms | CPU ms | RSS after MiB | Peak global queued frames | Max per-call depth | Max virtual queue age ms | Max call processing p95 ms |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 828.60 | 343.75 | 122.63 | 5 | 5 | 100 | 0.2513 |
| 5 | 621.16 | 109.38 | 123.38 | 48 | 11 | 220 | 0.2654 |
| 10 | 698.45 | 218.75 | 125.19 | 106 | 11 | 220 | 0.1434 |

All ended with zero active/pending/provider/queued reservations. Sequential runs
reuse models; the first includes cold setup. RSS includes retained native models.
These are synthetic resource measurements, not real calling capacity or jitter.

The offline Vosk audio benchmark regenerated 24 variants from the four existing
synthetic fixtures. Mean WER: original 16 kHz 10%; narrowband 8 kHz 6.67%;
resampled 16 kHz 8.33%; mu-law round trip 6.67%; ordinary noise 10%; interrupted
speech 33.33%. Every variant had zero clipped samples. Packetized and whole-buffer
resampling matched exactly. Wall time was 20.295 seconds; detailed CPU, memory
and conversion timings are in the JSON record. These fixtures do not establish
codec superiority, real PSTN/Deepgram accuracy or mixed-speaker safety.

## Simulated lifecycle and security verification

Existing lifecycle tests still cover successful evidence, wrong/stale/duplicate
evidence, rejection/failure, delayed acknowledgment withdrawal, opt-out during
announcement, unknown timeout and observation gaps. The native contract now
also checks the PBX/native-call/agent owner before simulated acknowledgment;
released or mismatched calls cannot submit new control actions. Acknowledgment
does not mutate verified handoff or observed termination. Disposition conflicts
remain explicit, and DNC remains latched.

New registry tests exercise threaded competition for one slot, unavailable and
disabled agents, stale owner cleanup after reuse, capacity failure and expiry.
Disabling a busy slot does not terminate its owner; cleanup does not re-enable
it. Registry ownership remains separate from AI/media resource cleanup. Simulated
control is still synthetic-only; deployment extensions/agents are rejected by
the executable contract. No HTTP client, listener or live-control enablement
path was introduced. Existing no-network simulation tests still run.

## Isolated integration prerequisites

The local implementation is ready for review and continued simulation. Actual
lab connection requires all items in `telephony-operations.md`: exact Asterisk
point release/module evidence; version-matched VICIdial handler behavior;
available-agent subset; verified ingress/closer contexts; caller-only/mixed media
and identity topology; native completion/disposition/termination rules; private
authenticated network design and test accounts; written lab scope and approval.
Calling authorization, production voice licensing, durable DNC enforcement and
privacy/security review remain outstanding. A separately reviewed network
adapter and lab test plan are required before activating anything.

Physical microphone, audible playback and visual `/test` acceptance remain
pending. Automated browser protocol tests are not a substitute for those checks.
