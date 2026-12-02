# Local telephony foundation

Implemented December 2, 2026 against the latest local working tree, including
uncommitted Bot-First and shared-session changes. This supersedes the earlier
phase restriction for local simulation only. There is no telephone listener,
SIP stack, production AMI connection, VICIdial client, or deployment.

## Implemented architecture

The confirmed deployment metadata is Asterisk 18, VICIdial 2.14-934a/build
250103-0843, ingress 79791, closer 25003 and 49 supplied agent identifiers.
Executable simulation uses fictional identifiers and destinations only.

```mermaid
flowchart LR
    UI[Existing browser /test] <--> MAIN[main.py composition root]
    MAIN <--> BT[Unchanged BrowserTransport]
    BT <--> CORE[ConversationSession]
    CLI[python -m telephony] --> SIM[Synthetic media and transcripts]
    SIM --> PARSE[AudioSocket parser]
    PARSE --> ADAPT[SimulationTransport: PCM conversion and readiness]
    ADAPT <--> CORE
    CORE <--> ENGINE[Existing engine and adaptive turn completion]
    CORE <--> MIC[Existing Stable smart microphone and Silero]
    CORE <--> SERVICES[Injected STT and TTS services]
    SERVICES --> REAL[Browser: existing Deepgram / Vosk / Emma]
    SERVICES --> FAKE[Simulator: scripted STT / tone TTS / real cache]
    ADAPT --> PLAY[Decode / resample / frame / paced playout]
    ADAPT <--> LIFE[Separate call lifecycle]
    LIFE <--> CTRL[Simulated native control and disposition]
    AMI[Fake AMI byte stream] --> OBS[Observation parser and correlation]
    OBS --> REG[Registry and capacity]
    POOL[49 fictional slots; explicit available subset] --> REG
    LIFE --> JOURNAL[Bounded synthetic journal]
```

The AMI parser yields normalized events; a caller explicitly feeds them to the
lifecycle. It does not invent handoff completion from bridge entry. The CLI
injects complete fictional evidence for its successful handoff scenario.

## Files and responsibilities

All modules below are new. No import starts services or reads the browser .env.

| File under `telephony/` | Responsibility |
|---|---|
| `__init__.py` | Side-effect-free package |
| `__main__.py` | Simulation-only CLI; optout, refusal, handoff scenarios |
| `config.py` | Validated limits; rejects external activation |
| `target.py` | Confirmed inventory metadata and separate fictional roster |
| `models.py` | UUIDv4 identities, synthetic events, separate outcome dimensions |
| `capacity.py` | Locked pending, active, provider and global frame budgets |
| `registry.py` | Exclusive ownership tokens, media binding, correlation, expiry |
| `audiosocket.py` | Incremental framed protocol and bounded stream reader |
| `audio.py` | PCM validation, FIR resampling, framing, mu-law and decoding |
| `playout.py` | Generation cancellation, pacing, drain and queue accounting |
| `session.py` | Shared-core adapter, input conversion, readiness and output |
| `ami.py` | Observation-only parser, synthetic normalizer and fake server |
| `lifecycle.py` | Consent, evidence, deadlines and independent cleanup |
| `call_control.py` | Typed simulated transfer/hangup and disposition contracts |
| `vicidial.py` | Capability requirements; production methods always reject |
| `simulator.py` | Real shared session with fake providers; concurrent scenarios |
| `journal.py` | Bounded synthetic memory / optional new local JSONL journal |
| `monitoring.py` | Redaction, latency, readiness and OS process memory |

Existing files modified in this cycle:

- `voicebot/session_ports.py`: adds neutral command, media readiness, transcript
  and playout completion inputs. Existing browser text/audio inputs remain.
- `voicebot/session.py`: handles those inputs, optionally sends encoded synthesis
  metadata to capable transports, and accepts an optional conversation session
  ID for call correlation. Browser defaults and wire envelopes remain unchanged.
- `.gitignore`: permits the example configuration and excludes telephony secrets,
  journals, private audio and backups.
- `README.md`: points to the local runner and these implementation records.

Added tests: `tests/test_telephony_media.py`, `test_telephony_registry.py`,
`test_telephony_lifecycle.py`, `test_telephony_playout_ami.py`,
`test_telephony_integration.py`; benchmark: `tests/benchmark_telephony_audio.py`.
Added configuration: `.env.telephony.example`. Added documentation: the four
`docs/telephony-*.md` files and `docs/telephony-benchmarks.json`.
Earlier uncommitted changes to main.py, browser UI and smart_mic are retained;
they are not new changes in this cycle.

## Media contract

Default profile `asterisk18` enforces 8 kHz media based on the official 18
resource implementation. The optional `generic_simulation` profile retains
16 kHz test capability without claiming target support. No browser settings change.

AudioSocket uses a one-byte type and two-byte big-endian length. The parser
supports termination 0x00, UUID 0x01 (16 bytes), DTMF 0x03, PCM 0x10 (8 kHz),
PCM 0x12 (16 kHz), and error 0xff. Other documented rates are intentionally
rejected. UUID must precede media, and duplicate handshakes, invalid framing,
oversized frames and trailing data after termination fail explicitly.
The stream reader has absolute handshake and idle deadlines.

PCM payloads are signed little-endian, mono 16-bit. Default telephone frames
contain 160 samples / 320 bytes at 8 kHz for 20 ms. A stateful 63-tap low-pass
FIR converts 8/16 kHz with retained filter and decimation phase. Group delay
is 31 high-rate samples (about 1.94 ms); no implicit tail extrapolation occurs.
The internal microphone receives 512-sample blocks at 16 kHz. Mu-law exists for
codec testing only: no RTP or SIP implementation was added.

The output decoder accepts explicitly tagged complete WAV or MP3 segments,
not arbitrary MP3 byte fragments. It bounds encoded input to 512,000 bytes and
decoded segments to 15 seconds. Mono PCM WAV parameters, signatures and
truncation are validated. Miniaudio decodes into mono 16 kHz before independent
telephone resampling and framing. A final partial frame is zero padded.
Chimes, failed synthesis, corrupt/unsupported or empty output produce technical
failure, never a spoken-message completion acknowledgment.

Playout uses monotonic scheduling; delayed dispatch reschedules from the actual
dispatch time rather than emitting catch-up bursts. It tracks generated, queued,
dispatched and simulated-completed audio separately. Cancellation flushes old
generations. Completion means simulated drain, never verified caller audibility.

Protocol references:
[Asterisk AudioSocket](https://docs.asterisk.org/Configuration/Channel-Drivers/AudioSocket/),
[AMI v2](https://docs.asterisk.org/Configuration/Interfaces/Asterisk-Manager-Interface-AMI/AMI-v2-Specification/).

## Session and lifecycle ownership

The registry optionally owns a 49-slot fictional roster (`SIM_RA_01` through
`SIM_RA_49`). Its available set defaults empty. The CLI explicitly enables only
its configured synthetic subset (10 by default), independently of real inventory.
Allocation and ownership checks share one lock; busy agents cannot be reused.
Disabling a busy slot blocks its next admission without erasing the current call.
Release/expiry never changes availability, and stale cleanup cannot release a
new call that reuses the agent. Capacity/provider budgets still apply separately.
Native simulated control verifies the call's agent and PBX/native-call mapping
before acknowledgment. Released or mismatched identities fail closed.

```mermaid
flowchart LR
    META[Target metadata: Asterisk 18 / VICIdial 250103-0843] -. review only .-> LAB[Future authorized lab]
    IN[Ingress 79791] -. pending context and modules .-> LAB
    LAB -. native VICIdial route pending .-> OUT[Closer 25003]
    F[SIM_RA slots with explicit availability] --> REG[Exclusive registry]
    REG --> SC[Shared ConversationSession]
    SC --> INTENT[Simulated native contract]
    INTENT --> DEST[SIM_CLOSER only]
    ACK[Acknowledgment] --> PENDING[Pending evidence]
```

The simulator sends neutral `media_ready` and `playout_complete` inputs; it does
not forge browser microphone or playback acknowledgments. Browser output keeps
its existing encoded format. Real engine, intent handling, microphone, adaptive
turn logic and TTS cache remain shared through injected services. The default
fake TTS produces a deterministic tone, not a spoken rendering of text. Scripted
transcripts verify control flow, not acoustic recognition or speaker identity.

Call internal ID, conversation ID and media ID are distinct UUIDv4 values.
The supplied conversation ID is also the actual core session ID. PBX, channel,
linked ID, remote agent, campaign and native call identifiers use fictional
SIM_ values. Registry correlation requires a unique PBX-scoped match, never an
agent name alone. Owner tokens prevent cross-session connection and release.
Channel aliases and event history are bounded. Cleanup removes registry ownership
only after media cleanup; closing AI/media alone leaves the call registered.

Admission -> media preparation -> providers ready -> active -> requested ->
pending -> verified/failed/unknown is separate from the conversation engine.
Cleanup completed/failed is a separate field, as are conversation outcome,
handoff, termination, technical failure, DNC and disposition status.
TRANSFER_READY is intent; an acknowledgment only makes a handoff pending.
Verification requires matching call, PBX, channel, attempt, configured closer
agent/route, answer, connected-caller evidence and a non-stale timestamp.
An observation gap requires reconciliation. Timeout stays unknown without retry.

Withdrawal latches consent off, flushes pending input/output actions and cancels
the simulated control attempt. DNC is never erased by late events. A previously
verified handoff remains historical fact even if withdrawal or cleanup failure
arrives later. Media EOF is not caller hangup or successful transfer. Simulated
hangup acknowledgment does not fabricate an observed disconnect.

Each STT, TTS, conversation, decoder, resampler, framer, media queue, control,
registry and journal cleanup gets an independently caught deadline. Cooperative
async cancellation cannot forcibly terminate a noncooperative native decoder
thread; input/duration bounds limit that work. Hard process isolation is a
future lab requirement if untrusted codecs or providers warrant it.
