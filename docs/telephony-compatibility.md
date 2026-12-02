# Confirmed target compatibility and unresolved installation checks

Manager-confirmed target: **Asterisk 18**, **VICIdial 2.14-934a / build
250103-0843**, remote-agent inventory **15051–15099 (49 identifiers)**,
bot ingress **79791**, closer destination **25003**. Earlier **25002** is
superseded. `telephony/target.py` stores metadata only, never executable routes.
Inventory does not prove any identifier is enabled, logged in or available.

## Official documentation review

chan_sip was deprecated in 17 and removed in 21; Asterisk 18 can support it,
but installation/loading remains unverified.
[Official module policy](https://docs.asterisk.org/Development/Asterisk-Module-Deprecations/).

The official 18 application's embedded documentation/source declares dependency
on `res_audiosocket`, selects signed-linear formats and does not automatically
answer. Verify `app_audiosocket.so` and `res_audiosocket.so`, answer/progress and
dialplan return/hangup behavior. A channel-driver route additionally requires
`chan_audiosocket.so`; the application route does not itself require that driver.
[18 application source/documentation](https://github.com/asterisk/asterisk/blob/18/apps/app_audiosocket.c),
[18 channel driver](https://github.com/asterisk/asterisk/blob/18/channels/chan_audiosocket.c).
The generated Asterisk 18 application documentation URL was unavailable during
review; official branch embedded documentation was used instead.

The reviewed 18 resource sends type 0x10, 8 kHz PCM16 mono, and ignores other
media types as non-audio. The default `asterisk18` simulation profile therefore
requires 8 kHz wire audio; the internal microphone remains 16 kHz. Generic
parser 16 kHz/DTMF support does not prove support on the target installation.
Local patch levels must be checked before claiming alternate formats.
[18 resource source](https://github.com/asterisk/asterisk/blob/18/res/res_audiosocket.c).

Framing is a one-byte type plus big-endian two-byte length, binary UUID and
little-endian PCM payload. Asterisk owns SIP codecs/RTP; mu-law test data is not
treated as AudioSocket PCM.
[Protocol specification](https://docs.asterisk.org/Configuration/Channel-Drivers/AudioSocket/).

AMI Hangup ends the identified channel, not necessarily the whole multi-leg call.
Bridge entry alone is insufficient handoff evidence. The observer distinguishes
auxiliary-leg hangup from the registered primary caller leg and ringing from
answer. Lab evidence must validate primary-leg mapping, local channels,
conference type, filters and ordering.
[AMI lifecycle specification](https://docs.asterisk.org/Configuration/Interfaces/Asterisk-Manager-Interface-AMI/AMI-v2-Specification/).

## Public VICIdial contract versus target build

The public Agent API document is dated 2025-08-30, later than build 250103-0843.
It documents `ra_call_control`, remote `agent_user`, native call ID in `value`,
`stage=EXTENSIONTRANSFER` with `phone_number`, and `stage=HANGUP`. Optional
`status` is at most six characters and defaults to `RAXFER`. `val=RAXFER` is not
documented as a status alias. Our validator rejects `val`; it never silently
rewrites it. `value` remains call identity.
[Public Agent API](https://vicidial.org/docs/AGENT_API.txt).

No matching deployed handler/source or version-specific document is available.
Build acceptance of `val`, default/status timing, call-length accounting,
response text and native routing remain unverified. Obtain a sanitized matching
`agc/api.php` handler/document excerpt and approved lab traces before implementing
a client. Tests prove our conservative simulation contract, not deployed behavior.
No Agent or Non-Agent API requests were submitted. Fixtures use fictional agents,
calls and destinations; no URL/request builder was added.

## Installation compatibility matrix

No environment-specific production capability is implemented. The intended
topology is Asterisk with chan_sip, VICIdial remote agents and a VICIdial-native
transfer to a configurable closer extension. Independent SIP transfer is not
the proposed call-control mechanism. No supplied dialer address has been placed
in settings, fixtures or code.

| Required information | Decision it blocks |
|---|---|
| Major 18 confirmed; point release, patches and module list pending | Installed chan_sip/AudioSocket compatibility |
| 2.14-934a / 250103-0843 confirmed; matching handler/documentation pending | Exact native operation behavior |
| Remote-agent configuration, logged-in status and inbound/outbound leg ownership | Which native operation is permitted for this topology |
| Application versus channel-driver route and patch levels pending | 8 kHz target profile; alternate wire formats unverified |
| Caller-only media versus mixed conference/closer/bot audio | Echo control, positive-consent reliability and speaker attribution |
| Channel unique/linked/native IDs and channel variable propagation | Stable mapping through local channels, conferences and transfers |
| MeetMe/ConfBridge topology and full synthetic event traces | Which observations prove intended closer answer AND caller connection |
| Ingress 79791 / closer 25003 confirmed; contexts and route ownership pending | Native routing and verified completion criteria |
| Agent/Non-Agent API permissions and native transfer parameters | Verify candidate `ra_call_control` / `EXTENSIONTRANSFER`; not assumed portable |
| Exact requested production dispositions, codes and write timing | Authoritative outcome mapping, retry/idempotency and conflict policy |
| Hangup responsibility after handoff, voicemail, failed or abandoned handoff | Caller lifecycle ownership independently of AI cleanup |
| AMI permissions, reconnect/reconciliation and event ordering | Safe observer implementation and recovery after an observation gap |

The synthetic AMI envelope requires EventID, PBX and Timestamp fields. These
are fixture metadata, not a claim that all real AMI events provide them. A future
ingest adapter must assign trustworthy event IDs, preserve source timestamps,
define connection epochs and normalize clock domains. No BridgeEnter event is
automatically considered handoff success. Real ownership/correlation and
reconciliation require version-specific evidence.

Production disposition behavior from the manager remains an unresolved
contract: the materials available here do not establish authoritative codes,
API parameter mappings or which component writes each outcome. The simulator
records separate dimensions and rejects conflicting repeats. It never submits
dispositions or assumes an unknown result succeeded.

## Dependencies and platform

No packages were added, installed or upgraded. Verified local environment:
Python 3.12.10, Node 23.10.0, NumPy 2.5.5, miniaudio 1.73, onnxruntime 1.32.0,
Vosk 0.3.45, edge-tts 7.3.1, websockets 17.4 and FastAPI 0.165.0.
Exact inventory: `scratch/telephony_foundation/dependencies.txt`; the prior
reproduction inventory is in `docs/baselines/phase012-requirements.txt`.

Windows local simulation is tested. Linux still requires dependency-wheel,
model path, endian/codec, event-loop timing, process supervision, file permission
and shutdown validation on the actual target. Python uses asyncio and stdlib;
NumPy/miniaudio and existing microphone/models supply audio processing.
No separate telephony requirements file is needed. Existing dependencies and
models must already be available; no automatic model download is authorized.

## Required before any live calling

- Written organizational authorization for the calling purpose, campaigns,
  participant eligibility, required disclosures, applicable consent and
  recording rules, calling hours, opt-out policy and escalation ownership.
  The Medicare context requires qualified organizational/compliance review;
  passing synthetic tests provides no legal authorization.
- Documented licensing/terms approval for Deepgram and the intended TTS voice
  service in the proposed calling workload. Emma Neural via the existing
  edge-tts implementation is not evidence of a commercial telephony license
  or production service entitlement. Confirm an approved provider arrangement.
- Durable opt-out storage, enforcement before admission and across retries,
  retention and audit ownership. The bounded synthetic journal is not this
  system and must not be used for real suppression records.
- Privacy/security review: data minimization, transcript/audio retention,
  access control, encryption, deletion, regional processing and incident response.
- Private authenticated media ingress with expected-session binding; no public
  unauthenticated AudioSocket port. UUID is correlation, not authentication.
  Network isolation, firewall rules, authenticated tunnel where required,
  least-privilege observation-only AMI credentials and separate restricted
  native call-control credentials need target-specific design.
- Secret-manager references, credential rotation, destination allowlists,
  request authentication, rate limits, operation idempotency, operator kill
  switch, durable evidence and conservative unknown-outcome reconciliation.

The current fail-closed adapter cannot be enabled with an environment flag.
A separately reviewed implementation and isolated lab authorization are needed.

References: [Asterisk module deprecations](https://docs.asterisk.org/Development/Asterisk-Versions/),
[AudioSocket specification](https://docs.asterisk.org/Configuration/Channel-Drivers/AudioSocket/),
[AMI specification](https://docs.asterisk.org/Configuration/Interfaces/Asterisk-Manager-Interface-AMI/AMI-v2-Specification/),
[VICIdial Agent API reference](https://vicidial.org/docs/AGENT_API.txt).
The target installation's versioned documentation must resolve these questions.
