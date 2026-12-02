# Native telephony preparation — isolated review

Prepared December 3, 2026. This is a local test harness and a separate proposed
native integration, not a deployed gateway. No PBX, SIP, RTP, service, browser,
voice, microphone profile, or dialer configuration is changed.

## Environment and evidence

| Item | Status |
| --- | --- |
| Ubuntu 22.04.5, Python 3.12.14 | Target reported by administrator; matching local container used |
| Asterisk 18.10.0, chan_sip, loaded AudioSocket modules, existing RTP | User-confirmed installed infrastructure; reuse it, do not reinstall |
| VICIdial 2.14-934a / build 250103-0843 | Target supplied earlier; native response samples and deployed API source still required |
| Browser service localhost:8380, Deepgram Nova-3, Edge TTS | User-reported working server; existing automated browser parity retained |
| OpenRouter | Not configured; not required by the synthetic runner; no new dependency introduced |
| Bot 79791, closer 25003, remote-agent inventory 15051–15099 | Deployment metadata only; 49 identifiers do not imply 49 available agents |
| Native AudioSocket/PBX interoperability | Not yet verified against installed Asterisk |
| Native VICIdial control, dispositions, AMI subscription | Not connected or enabled |

The [official 18.10.0 application source](https://github.com/asterisk/asterisk/blob/18.10.0/apps/app_audiosocket.c)
depends on `res_audiosocket`, sets signed-linear read/write formats and does not
automatically answer. Its [resource source](https://github.com/asterisk/asterisk/blob/18.10.0/res/res_audiosocket.c)
provides the socket protocol implementation. The
[protocol documentation](https://docs.asterisk.org/Configuration/Channel-Drivers/AudioSocket/)
describes a one-byte type, two-byte big-endian byte length, binary UUID and PCM
payloads. This harness deliberately uses type 0x10, signed PCM16 little-endian,
mono 8 kHz, with 320-byte/20 ms outbound frames. Do not infer that the installed
18.10.0 supports every rate listed in the newer general protocol documentation.
No SIP or RTP implementation is added to Python: Asterisk owns those layers.

## Repository audit and local implementation

| Components | Reused capability | Native gap |
| --- | --- | --- |
| audiosocket.py | Incremental bounded framing, UUID/format validation, EOF | No production listener, authenticated admission or PBX routing |
| audio.py | Stateful 8↔16 kHz conversion, framing, WAV/MP3 decode | Native codec translation and real provider output over telephone path unverified |
| playout.py | Bounded real-clock pacing, generations, cancellation, drain | No remote audibility acknowledgment in AudioSocket |
| session.py / shared ConversationSession | Input normalization, real Silero, turn/readiness and completion handling | Production provider factory and lifecycle reconciliation must be reviewed separately |
| registry.py / capacity.py | Call ownership, collision rejection, independent resource budgets | Durable ownership, actual agent availability and reconnect policy |
| ami.py | Bounded parsing, mocked event correlation | No live AMI connector, credentials or reconnect/reconciliation service |
| vicidial.py / call_control.py / lifecycle.py | Mocked intent/result semantics, consent revisions, unknown outcomes | No native HTTP parser/client or verified deployed response grammar |

New `telephony/interop.py` joins two disposable IPv4 loopback TCP peers. There is
no host/port argument, PBX address, environment-file loading, persistent listener,
cloud provider, dialer API, or service registration. Each synthetic session has
its own ephemeral port, UUID, buffers and socket tasks. The existing simulator
now accepts an optional transport factory; its default behavior is unchanged.
The subclass runs the same shared session with synthetic STT and synthetic WAV
TTS, real decoding/resampling/Silero and real-clock paced TCP output. The peer
parses output and compares SHA-256 over sent/received wire bytes. No raw audio is
retained in reports. Receipt counters are local test observations, never invented
protocol acknowledgments or proof that a caller heard speech.

The fixture sender deliberately fragments headers. TCP may coalesce writes;
existing parser unit tests cover deterministic arbitrary splits as well. Wire
tests also cover invalid PCM, unexpected EOF, cancellation of queued playback,
zero queue reservations after cleanup, and synthesized speech through narrowband
conversion into real Stable Silero onset/end detection. Silence must not activate
speech. These fixtures do not establish noisy PSTN recognition accuracy or echo
isolation. Synthetic STT supplies transcripts; synthetic TTS emits tones rather
than rendering their words. Emma Neural and Nova-3 remain unchanged in the app.

## Architectures

Implemented local harness:

```mermaid
flowchart LR
  P[Synthetic AudioSocket peer] <-->|Loopback TCP PCM8k| T[LoopbackTransport]
  T <-->|PCM16k and session events| C[Existing ConversationSession]
  C --> V[Real Stable Silero]
  C <--> F[Synthetic STT and WAV TTS]
  T --> L[Existing simulated lifecycle and registry]
  L --> M[Mock VICIdial and AMI observations]
```

Separate proposed architecture, subject to administrator review and authorization:

```mermaid
flowchart LR
  S[Existing SIP and RTP] <--> A[Existing Asterisk 18.10.0]
  A <-->|Approved caller-only AudioSocket leg| G[Separate bounded media gateway]
  G <--> C[Shared ConversationSession]
  C <--> D[Approved STT and TTS providers]
  A -->|Read-only AMI evidence| O[Observer and reconciliation]
  G --> R[Call ownership registry]
  O --> R
  R --> L[Consent and outcome lifecycle]
  L -->|Future authorized native API only| V[VICIdial]
  B[Existing browser localhost 8380] <--> C
```

The future gateway requires a separate process/service, approved private endpoint,
pre-registered UUID admission with deadline and exclusive ownership, bounded
queues and write deadlines, metrics, per-session cleanup, reconnect policy and
health checks. A UUID is correlation, not authentication. Use host isolation/ACLs
and an approved protected transport if hosts differ. Do not expose this disposable
harness as that gateway or add a route from production into it. Application
`AudioSocket()` and channel-driver/conference topology must be selected explicitly;
do not replace or duplicate the existing RTP stack.

## Mock call-control contracts and acceptance criteria

Existing environment/lifecycle/integration tests exercise the simulated API seam:

| Input/evidence | Required result |
| --- | --- |
| Native transfer intent | Fictional agent/call ownership and SIM_CLOSER required |
| `value`, `status`, `val` | `value` is call identity; `status` is disposition; undocumented `val=RAXFER` is rejected, not treated as an alias |
| Accepted transfer | Pending only, never proof of answered/connected transfer |
| Rejected/failed reply | Failed outcome, no success disposition |
| Timeout/unknown/observation gap | Unknown/reconciliation needed; no automatic duplicate transfer |
| Complete handoff evidence | Matching call, attempt, channel, destination/agent, answer and caller connection, valid consent revision |
| Refusal/opt-out/withdrawal | No new handoff; pending attempt cancelled; audio cancelled; DNC state retained |
| Ambiguous/failed transcription | Cannot create consent |
| Hangup acknowledgment or media EOF | Neither proves caller hangup nor successful handoff |
| Disposition replay/conflict | Same record idempotent; conflicting record rejected |
| Failing/hung cleanup component | Other resources still cleaned; errors reported independently |

These are semantic mocks, not verification of the actual VICIdial HTTP response
body. Do not write a production response parser by guessing success/error strings.
Obtain redacted deployed-build samples and map each to accepted/rejected/unknown
before enabling any native adapter. `EXTENSIONTRANSFER` parameter support and the
earlier `val` requirement remain unresolved for the supplied build.

## Exact local commands

Run in a disposable checkout with the existing dependencies/models. These commands
do not require root, a PBX, credentials, an application restart, or a free port 8380.
They open loopback TCP only and use fictional sessions. Do not run capacity stress
tests on the production PBX host while customer calls are active; use an isolated
development host/container. No installation or package download is needed.

```bash
cd /opt/medicare-lab/voicebot
. .venv/bin/activate
python --version
python scripts/check_telephony_assets.py
python -m telephony.interop --sessions 1 --scenario optout
python -m telephony.interop --sessions 5 --scenario refusal
python -m telephony.interop --sessions 10 --scenario handoff
python scripts/verify_audiosocket_interop.py > /tmp/medicare-interop.json
python -m unittest discover -s tests -p 'test_telephony*.py' -v
python -m unittest discover -s tests -p 'test_session_transport_parity.py' -v
```

`verify_audiosocket_interop.py` executes opt-out/refusal/handoff at 1, 5, 10 sessions
(48 total). Exit 0 requires matching output bytes, actual output frames, finished
socket tasks, no wire error, successful independent cleanup and zero reservations.
Use external network isolation for the complete historical regression suite (some
older tests may attempt provider fallback). On an isolated Linux container:

```bash
python -m unittest discover -s tests -v
for suite in phase8_browser_unit phase9_microphone_ui phase10_microphone_ui \
             speaker_microphone_ui bot_first_ui quiet_speech_ui; do
  node "tests/$suite.cjs" || exit 1
done
```

No deployment rollback is needed: terminate the test process and its ephemeral
sockets close. To exclude the harness simply use the original `python -m telephony`
simulator. Do not revert unrelated working-tree files; `tests/test_lab_service.py`
was already untracked at the start of this task and is preserved.

## Local verification results

Full details and individual wire counters are in
[native-telephony-validation.json](native-telephony-validation.json).

| Check | Result |
| --- | --- |
| Windows Python 3.12.10 full regression, final sequential run | 288 passed, 100.387 s |
| Ubuntu 22.04.5 / Python 3.12.14 full regression | 288 passed, 78.043 s |
| Strengthened Stable speech onset/end test, final Ubuntu harness suite | 8 passed, 89.758 s |
| Existing Python tests preserved | 280 (including the pre-existing five deployment tests) |
| Added interoperability tests | 8 |
| JavaScript browser suites | All 6 passed; mocked browser/device tests |
| Browser transport parity | All 6 passed within full Python regression |
| Physical microphone/browser, live provider and installed PBX retest | Not performed in this task |

Ubuntu loopback matrix (real-clock playout, synthetic providers):

| Scenario | 1 session | 5 sessions | 10 sessions |
| --- | ---: | ---: | ---: |
| Opt-out | 1347.24 ms | 1250.89 ms | 1550.29 ms |
| Refusal | 1246.15 ms | 1698.08 ms | 1760.43 ms |
| Handoff simulation | 1861.47 ms | 2362.58 ms | 2534.18 ms |

All 48 sessions passed. Every run ended with zero active/pending/provider/queued
reservations, closed peers, finished socket tasks and exact outbound wire hashes.
Elapsed times are whole scenario runtimes, not speech response latency or native
PBX capacity measurements. Linux runs used `--network none`; full Windows
regression blocked external DNS/connect while allowing loopback. Read-only ONNX
runtime warned that it used an in-memory telemetry identifier; model inference
still passed.

One additional simultaneous Windows/Linux diagnostic run had **one Windows
concurrency failure** (`response_playout: session_ended_before_expected_event`),
alongside event-loop slow-callback warnings up to 453 ms. The corresponding Ubuntu
suite passed; the subsequent sequential full Windows suite passed all 288 tests.
The exact cause of that timing sensitivity is not established. It is recorded,
not hidden by raising deadlines or changing the engine. Resource-constrained native
capacity and final-audio delivery remain acceptance gates before lab expansion.

Changed files: `telephony/simulator.py` (optional transport factory),
`telephony/interop.py` (isolated TCP harness and diagnostic CLI),
`scripts/verify_audiosocket_interop.py` (48-session matrix),
`tests/test_telephony_interop.py` (eight new tests), this document, and its JSON
validation report. Existing browser/core/profile/configuration files are untouched.

## Administrator evidence and production blockers

Collect through the authorized administrator, without exposing secrets:

1. Confirm installed module names/builds (`app_audiosocket`, `res_audiosocket`, and
   `chan_audiosocket` only if that topology is intended), codecs/translation support
   and package patches. Availability is reported, operational behavior remains to
   be proven. Read-only `core show version`, `module show like audiosocket`,
   `module show like chan_sip`, `core show application AudioSocket`,
   `core show translation` output is useful; review/redact before sharing.
2. Sanitized media topology: caller-only vs mixed conference audio, answered-state
   ownership, direct media/NAT/ACL relationships, host placement and approved lab
   endpoint. Never assume browser echo cancellation is available on a telephone
   leg. No full peer/registration dumps containing authentication secrets.
3. Prove ingress 79791 and closer **25003** context/ownership and permissions.
   25002 is obsolete. Provide lab-only routes with no production trunks/customer
   lists. Confirm remote-agent enabled/busy/available state and exclusive allocator.
4. Confirm installed VICIdial build and redacted API code/contracts for
   `ra_call_control`, `EXTENSIONTRANSFER`, HANGUP, call identity (`value`), disposition
   (`status`), and whether `val` has any build-specific meaning. Provide mocked
   samples for success, rejection, authentication failure, stale/ended call,
   timeout after possible execution, duplicate request and conflicting disposition.
5. Define UUID↔Uniqueid/Linkedid↔native call↔agent ownership, Local-channel
   optimization and auxiliary-leg handling. Define answered/bridged completion
   evidence, disconnect gaps, timeout reconciliation, disposition ordering and
   idempotency. An accepted API response alone is insufficient.
6. Approve least-privilege read-only AMI event observation, ACL/authentication and
   event filters. No live observer/control client exists in this harness.
7. Approve the isolated lab, synthetic participants, resource budget, privacy and
   retention, production voice licensing, calling authorization and durable DNC
   enforcement. In-memory DNC fixtures are not a production suppression service.

Only after those reviews may a separately authorized native lab use existing
AudioSocket infrastructure. Require both-direction captured synthetic audio with
correct rate/endianness, bounded pacing and delay, verified caller-only input,
speech onset/end and interruption measurements, no stale-generation audio after
the measured socket buffer boundary, refusal/withdrawal precedence, unknown outcome
handling, and zero resource leakage on disconnect/restart. Agree numeric native
latency/recognition/echo thresholds before that run; local tests do not establish
them. Production activation additionally needs security/compliance sign-off,
durable ownership/DNC, verified native control/dispositions and an operational
rollback plan. Existing production calls and services remain untouched.
