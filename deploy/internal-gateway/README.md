# Lisa persistent internal telephone gateway

For the confirmed running gateway at `dda5b6d`, use the
[consolidated telephone acceptance runner and runbook](telephone-acceptance.md).
It reuses this service without reinstalling or restarting it.

For the systemd 249 `ExecStartPre` credential failure at `c20563c`, see
[the targeted startup repair, verification and rollback](systemd-249-startup-fix.md).
Credential/model validation runs inside `ExecStart`, before listener startup and
`READY=1`. Do not add credential-consuming `ExecStartPre` commands on systemd 249.

Prepared from baseline `a0d49bd`. This adds a separate, persistent service; it does
not start/replace the browser, replay a conversation script, originate a call,
reload Asterisk, or connect to VICIdial. No installation was performed by this task.

## Runtime and security boundary

The service composes the existing `ConversationSession`, `NativeLabTransport`,
AudioSocket parser, PCM converter, paced/cancellable playout, Stable Silero gate,
session registry and mocked lifecycle. Each admitted session has real Deepgram
Nova-3 streaming STT and Edge TTS **en-US-EmmaNeural at +20%**, with per-session
provider/model state and response cache. OpenRouter remains unconfigured. No
script supplies utterances or decides when the participant speaks. Bot-First and
User-First are selected per admission. Browser behavior and profiles are untouched.

Incoming telephone PCM is mono PCM16LE 8 kHz, normalized to 16 kHz internally.
The established AudioSocket playout path is reused. Telephone media does not
inherit browser acoustic echo cancellation; administrator-approved caller-only
audio/echo isolation remains necessary. Do not treat mixed conference audio as a
supported caller-only source. Quiet Speech remains browser-only.

Proposed endpoint: **127.0.0.1:9024**, not yet verified available on the server.
Binding fails closed when occupied, without changing or stopping the owner.
There is no fallback bind address or alternate automatic port. Ports **8380** and
**9021–9023** are rejected by configuration. Production 79791 still resolves via
the existing wildcard to 77777; this service does not alter that route. The new
gateway must be reached only from a separately approved isolated test context.

Admission is issued through `/run/medicare-telephone-gateway/control.sock`:

* Directory 0700, socket 0600, plus Linux peer-UID validation (service UID or root).
  Operators use narrowly controlled sudo; ordinary callers cannot mint tickets.
* Explicit synthetic-only authorization; random UUIDv4 valid for 60 seconds,
  one use, consumed before any provider connection. The UUID is a **bearer secret**;
  do not put it into shared logs or reuse a constant dialplan UUID.
* Maximum two admitted/active sessions by default, at most four when explicitly
  configured. Incomplete sockets are bounded to active limit + 4, three-second
  handshake deadline; control requests have size, count and time bounds.
* Per-session media queues and global frame budgets, 30-second input idle limit,
  180-second total duration, independent cleanup; provider failures do not remove
  the listener. Peer EOF/reset, revoke and shutdown terminate the local session.
* All pending tickets disappear on restart. A replay cannot release another
  active session's ownership. No real caller/agent/lead IDs are accepted.

UUID admission and a synthetic-only assertion do not prove the media source is
synthetic. Network/context isolation and operator authorization must enforce that.
Do not expose 9024, the UNIX socket or an admission minting interface to customer
traffic. No TLS/authentication is added to the AudioSocket protocol itself.

VICIdial remains `SimulatedRemoteAgentControl`; transfer acceptance is not verified
handoff and no actual transfer/hangup/disposition API is present. Opt-out and
withdrawal safeguards remain, including the provider callback stop path. DNC here
is session-local, not a durable production suppression system.

The gateway never imports `main.py`, loads project `.env`, or reads dialer secrets.
Only the separate systemd Deepgram credential is used. Cloud access occurs after
admission, so authorized test speech/text is transmitted to Deepgram/Edge. The
preflight and health checks do not contact providers. Provider licensing and test
data authorization must cover that use. Python conversation logging is suppressed
for this process to avoid storing transcripts; private health exposes aggregate
counts and sanitized exception types, not UUIDs/audio/transcripts/credentials.

## Manual installation — no production route change

Run these only after reviewing the source and approving this new internal service.
Use the existing server checkout/venv/models; do not reinstall Asterisk/SIP/RTP.
First confirm the checkout includes these files and the existing browser account
group `medicare-lab` provides read access to source/venv/models. Do not change
ownership or permissions recursively on the browser project.

```bash
cd /opt/medicare-lab/voicebot
git status --short
git rev-parse HEAD
sudo ss -ltnp '( sport = :9024 )'
# Any existing listener is a STOP: preserve it and have the administrator allocate
# another approved port. The bind preflight below is the authoritative check.

getent passwd medicare-gateway || sudo useradd --system --user-group \
  --home-dir /var/lib/medicare-telephone-gateway --no-create-home \
  --shell /usr/sbin/nologin medicare-gateway
getent group medicare-lab
sudo usermod -a -G medicare-lab medicare-gateway
sudo -u medicare-gateway test -x /opt/medicare-lab/voicebot/.venv/bin/python
sudo -u medicare-gateway test -r /opt/medicare-lab/voicebot/assets/silero/silero_vad_v5.1.onnx

# Stop here if these dedicated unit/config paths already exist: back up and
# review that gateway installation before updating; do not overwrite blindly.
sudo test ! -e /etc/systemd/system/medicare-telephone-gateway.service
sudo test ! -e /etc/medicare-telephone-gateway/gateway.env
sudo install -d -o root -g root -m 0700 /etc/medicare-telephone-gateway/credentials
sudo install -o root -g root -m 0600 deploy/internal-gateway/gateway.env.example \
  /etc/medicare-telephone-gateway/gateway.env

# Reuse the approved synthetic-test Deepgram account securely, without printing it.
# If account reuse is not approved, provision a separate key via sudoedit instead.
sudo install -o root -g root -m 0600 \
  /etc/medicare-voicebot-lab/credentials/deepgram \
  /etc/medicare-telephone-gateway/credentials/deepgram

sudo systemd-run --unit=medicare-gateway-preflight --wait --collect \
  -p User=medicare-gateway -p Group=medicare-gateway \
  -p WorkingDirectory=/opt/medicare-lab/voicebot \
  -p LoadCredential=deepgram:/etc/medicare-telephone-gateway/credentials/deepgram \
  --setenv=GATEWAY_PORT=9024 \
  /opt/medicare-lab/voicebot/.venv/bin/python \
  /opt/medicare-lab/voicebot/deploy/internal-gateway/run.py --check
```

Preflight validates credential **format**, the pinned Silero asset/inference and
port bind availability. It does not prove credential validity or cloud reachability.
The real service performs the bind again atomically; another process taking 9024
between preflight and start causes failure, not port takeover.

After preflight succeeds and internal cloud speech testing is authorized:

```bash
sudoedit /etc/medicare-telephone-gateway/gateway.env
# Set GATEWAY_ENABLED=yes. Keep approved port, capacity and duration limits.
sudo install -o root -g root -m 0644 deploy/internal-gateway/medicare-telephone-gateway.service \
  /etc/systemd/system/medicare-telephone-gateway.service
sudo systemd-analyze verify /etc/systemd/system/medicare-telephone-gateway.service
sudo systemctl daemon-reload
sudo systemctl enable --now medicare-telephone-gateway.service
```

`daemon-reload` loads unit definitions; it does not restart Asterisk or Lisa.
Only the new gateway unit is enabled/started. **Do not reload the Asterisk dialplan
or add a production 79791 override.** Existing 77777 and AudioSocket services stay
unchanged. If the project group differs, have the administrator grant this new
account read/execute access to code, venv and model assets only before continuing.

The unit has no capabilities, runs non-root with a read-only filesystem, private
temporary files, process/file/memory/CPU limits, systemd credentials, readiness
notification, a 30-second watchdog, restart delay/rate limits and bounded shutdown.
Defaults: two sessions, 200% CPU quota, 768 MiB soft/1 GiB hard memory, 128 tasks.
These are safety caps, not a production capacity guarantee. Its runtime directory
is removed on stop, clearing stale admission state. No other service unit is edited.

## Health, admission and verification

```bash
sudo systemctl status medicare-telephone-gateway --no-pager
sudo systemctl show medicare-telephone-gateway \
  -p ActiveState -p SubState -p MainPID -p User -p NRestarts
sudo ss -ltnp '( sport = :9024 )'
sudo -u medicare-gateway /opt/medicare-lab/voicebot/.venv/bin/python \
  /opt/medicare-lab/voicebot/deploy/internal-gateway/control.py health
sudo journalctl -u medicare-telephone-gateway --since '-10 minutes' --no-pager

# Confirm existing listeners remain, without restarting them:
sudo ss -ltnp '( sport = :8380 or sport = :9021 or sport = :9022 or sport = :9023 )'

# Issue immediately before the authorized isolated session; do not log/share UUID:
sudo -u medicare-gateway /opt/medicare-lab/voicebot/.venv/bin/python \
  /opt/medicare-lab/voicebot/deploy/internal-gateway/control.py admit --synthetic-only --mode bot_first
# Alternative: --mode user_first

# Revoke a pending or active session (replace UUID with this test's admission):
sudo -u medicare-gateway /opt/medicare-lab/voicebot/.venv/bin/python \
  /opt/medicare-lab/voicebot/deploy/internal-gateway/control.py revoke --uuid UUID
```

Health readiness means listeners/models are ready, not that cloud providers are
reachable. `completed` counts sessions whose transport/core finished, including
disconnects; it is not a successful transfer count. Watchdog/restart behavior is
limited to this unit. After testing, require active/admissions and all capacity
counts to return to zero; investigate any error increase. No endpoint is provided
for transcripts or raw recordings. Avoid piping admission responses into journald.

The authorized isolated PBX must send the ticket's 16-byte binary UUID as the first
AudioSocket message within its lifetime. Its reviewed private context uses the
equivalent of `Answer()` then `AudioSocket(TICKET_UUID,127.0.0.1:9024)` on that
isolated instance only. Fresh UUID per session; no static UUID in a persistent
dialplan. There is intentionally no automatic route installation or originate
command here. Host placement must make this loopback address refer to the gateway;
cross-host exposure requires another security/topology review.

## Isolated speech/playback acceptance

Do not repeat the completed 48-session simulation matrix. Use one authorized
internal operator or prerecorded synthetic speech on the separately isolated PBX.
No customer list, production trunk, production wildcard context or real agent
transfer is part of these tests. If no isolated routing path exists, prepare it
separately with the administrator; do not use the live 79791→77777 route.

| Test | Pass criteria |
| --- | --- |
| Admission | Unknown, expired and reused UUIDs close before provider creation; protected services unaffected |
| Bot-First | Lisa introduction plays once after readiness; actual Emma Neural voice at +20%; no scripted test driver supplies utterances |
| User-First speech | No introduction before speech; an authorized spoken hello is recognized through Nova-3 and answered audibly |
| Telephone media | Correct mono PCM8k ↔ PCM16k conversion, no clipping, first words retained, no bot echo interpreted as caller consent |
| Playback/interruption | Full final sentence; spoken refusal/opt-out cancels old playback and cannot trigger a live transfer |
| Consent withdrawal | Withdrawal during an announcement prevents further handoff requests; mocked result never counted as native completion |
| Persistence | Hang up, verify zero reservations, admit a new UUID and repeat without restarting the gateway |
| Capacity/lifetime | Default third reservation rejected; expiry/revoke/duration/idle deadlines release resources; service remains healthy |
| Failure | Disconnect/reset or unavailable provider ends the session safely; no fallback chime treated as delivery; listener survives |
| Control | No VICIdial HTTP, AMI write, SIP transfer, customer call or submitted disposition; all call control remains mocked |

Assess speech intelligibility and end-to-end latency manually; fixture tests do
not establish live provider recognition quality. Production voice licensing,
durable DNC, native VICIdial build contracts, actual closer ownership and handoff
evidence remain unresolved. This is not a production-calling service.

## Rollback — new service only

```bash
sudo systemctl disable --now medicare-telephone-gateway.service
sudo systemctl reset-failed medicare-telephone-gateway.service
sudo ss -ltnp '( sport = :9024 )'
# Unit stop removes its runtime socket and invalidates all outstanding UUIDs.
sudo rm -- /etc/systemd/system/medicare-telephone-gateway.service
sudo systemctl daemon-reload
sudo ss -ltnp '( sport = :8380 or sport = :9021 or sport = :9022 or sport = :9023 )'
```

Retain the root-only configuration/key for investigation, or have the administrator
remove only `/etc/medicare-telephone-gateway` after confirming its exact path and
retention policy. Do not remove the shared venv/models, browser credentials, source
checkout, user/group used by Lisa, or any Asterisk configuration. Do not restart
the PBX. A rollback of an existing gateway update should restore only its backed-up
unit/config/source changes, then restart **this gateway** after checking admission
state; never hard-reset the shared working tree.

Systemd settings target Ubuntu 22.04/systemd 249
[execution and credential semantics](https://www.freedesktop.org/software/systemd/man/249/systemd.exec.html).
Host boot persistence, credential handoff, port availability and real cloud speech
remain manual acceptance checks. See `validation.json` for local checks performed.

## Local verification and files

Focused checks passed: **10 gateway tests on Ubuntu**, **9 on Windows** with the
Linux-only UNIX control test skipped there, and **all 6 browser parity tests**.
Systemd 249 accepted the unit syntax. The real entry point passed two non-root,
network-disabled start/ready/watchdog/control/SIGTERM cycles with a fictional key;
no media was admitted to real providers in those process tests. The acoustic unit
test used real PCM conversion/Silero and mocked provider responses. Server-side
9024 availability and actual cloud voice quality have not been verified.

The prior 291-test baseline and completed 48-session simulation/native work were
not repeated; existing source and tests were not modified. Additions are:

* `telephony/internal_gateway.py`: persistent admission, lifecycle, real provider
  composition and private control/health interface.
* `tests/test_internal_gateway.py`: focused security, persistence, acoustic input,
  playback, failure and cleanup tests.
* `deploy/internal-gateway/run.py`, `control.py`: restricted entry point and
  local operator client.
* `deploy/internal-gateway/medicare-telephone-gateway.service`,
  `gateway.env.example`: independent unit and disabled-by-default configuration.
* This README and `validation.json`: exact manual operations and evidence.
