# Medicare Lisa: dedicated 79791 / 9024 integration review

Date: 2026-12-04. Repository baseline: **a5f57d6**. Server: **65.108.15.117**, project `/opt/medicare-lab/voicebot`. Status: **review package complete; live routing approval and internal VICIdial acceptance blocked on evidence and integration gaps below**.

The intended ingress remains **79791** and media remains **127.0.0.1:9024**, owned by `medicare-telephone-gateway.service`. The previous uncommitted `lisa-lab` rename was withdrawn locally and archived at `telephony_backups/withdrawn-alias-draft-20261204.zip`. The existing private synthetic lab is restored to its baseline; it is not a substitute for the requested integration. No server connection, live configuration edit, service restart/reload, admission, call or deployment was performed for this review. The user will run the read-only collector through the existing password-authenticated root SSH session.

## 1. Root cause: established evidence and remaining proof

**Established from the user's server inspections:** intended 79791 currently matches an existing wildcard ingress path reaching the old bot at 77777. This is an Asterisk routing/ownership conflict, not a Python voice choice or proof that 9024 shares another bot's listener. The repository records that observation in `deploy/native-lab/routing-review.json`.

**Not independently confirmed from current server files:** the matching wildcard text, active incoming peer/context, source filename/line, include hierarchy, any caller-ID-specific exact entry, conditional Goto/AGI rewrite, dynamic/realtime route, and final old-bot media endpoint. The repository has no verified copies of `/etc/asterisk/sip.conf`, `extensions.conf` or `extensions-bot.conf`; available peer templates are explicitly fictional 192.0.2.x examples. They cannot replace the previously supplied or currently deployed peer definitions. No real host relationship, port, context or authentication method is invented here.

The exact responsible chain must be recorded from the collector as:

`actual SIP peer -> effective context -> matching extension/pattern + priority -> include/Goto/AGI branch -> 77777 context -> old media endpoint`.

Every dynamic/switch/include gap remains unresolved, not assumed absent. Source text is compared with loaded `dialplan show` results. If they differ, use the loaded route for diagnosis and identify pending reloads/generated files before proposing edits.

Asterisk searches exact extensions before patterns within a context, then included contexts. Consequently an exact 79791 route in a later included context is not sufficient if an earlier local wildcard already wins. The exact exception must be placed in the verified matching context or a reviewed equivalent routing boundary. Overlapping priorities also matter, so every branch must terminate explicitly. [Asterisk search order](https://docs.asterisk.org/Configuration/Dialplan/Contexts-Extensions-and-Priorities/), [include overlap behavior](https://docs.asterisk.org/Configuration/Dialplan/Include-Statements/Include-Statements-Basics/).

## 2. Ownership and compatibility matrix

| Component | Repository behavior | Active server status |
|---|---|---|
| Asterisk ingress 79791 | `telephony/target.py` is immutable target metadata, not dialplan generation or route enforcement | User reports wildcard reaches 77777; exact owner/context still requires current evidence |
| `/etc/asterisk/sip.conf` and included peers | Repository production peer values unavailable; private lab has separate loopback peers | Read-only effective peer/source comparison pending |
| `/etc/asterisk/extensions.conf`, `extensions-bot.conf`, included/generated files | No production writer in this package | Include chain, authoritative generator and source lines pending |
| `medicare-telephone-gateway.service` | Dedicated `medicare-gateway` UID; restricted systemd unit; main-process credentials; no browser import | User reports healthy 9024 service; current unit/drop-ins/PID/env/bind need collector confirmation |
| `/etc/medicare-telephone-gateway/gateway.env` | Template: disabled until approved, port 9024, two sessions, 180-second maximum session duration | Actual current values and process overrides unverified |
| `deploy/internal-gateway/run.py` | Starts one loopback PersistentGateway; no `.env` load; real providers after admission; control at `/run/medicare-telephone-gateway/control.sock` | Effective ExecStart and process environment pending |
| `telephony/internal_gateway.py` | TCP bound to 127.0.0.1; single-use UUID admission; private 0600 UNIX socket; root/same-UID only; bounded resources; call control mocked | Listening alone cannot prove this exact owner/contract |
| `voicebot/config.py` / provider factory | Shared core and Stable Silero path; factory pins Nova-3 and Emma Neural, +20% default | No requested voice change; process/health report provides current metadata, not new provider connectivity proof |
| `telephony/session.py` / `lifecycle.py` | Real generation/drain acknowledgments; explicit consent, stop/withdrawal precedence; ACK is not connected; independent cleanup | Reusable; a deployed call observer/identity mapping is not installed by bare 9024 startup |
| `telephony/sip_lab.py` / `scripts/prepare_sip_lab.py` | Separate private 9025 gateway, SIP 15060/15061, fictional durable suppression, call-bound claim/route, read-only private AMI | Lab-only integration; does not configure production 79791 or attach itself to 9024 |
| Old bot and protected services | No change to 77777, 9021–9023 or browser 8380 | Preserve current routes, owners, calls, PIDs and restart counters |

## 3. Application inconsistencies and prepared corrections

1. **Target metadata is not active configuration.** Keep 79791/9024 in the review manifest; distinguish it from private lab 9025 and ephemeral one-shot listeners. `dedicated-integration.review.json` is an explicitly inactive proposed deployment model with unresolved fields represented as null/false.
2. **Gateway startup currently accepts any non-protected port from 1024–65535, including 9025.** That is appropriate to the generic reusable gateway but too broad for the dedicated Lisa service boundary. `proposed-port-guard.patch` pins only `deploy/internal-gateway/run.py` to an explicit `GATEWAY_PORT=9024` and rejects missing/mismatched configuration. It is prepared and checked, **not applied**. Generic test transports keep their existing port behavior. Concurrency limits are not increased or otherwise changed; confirm the effective current value before approving any resource change.
3. **Private-lab RPC is not the 9024 API.** `sip_lab_agi.py` sends `claim`/`route` with its opaque handle and uses `/run/lisa-sip-lab/control.sock`. The 9024 operator socket accepts only `health`, `admit`, `revoke`, and its operator admission does not accept caller/PBX identity. Redirecting that AGI to 9024 or copying a UUID into a dialplan is incompatible and unsafe.
4. **Asterisk AGI UID cannot be assumed authorized.** Existing socket mode 0600, runtime directory 0700 and SO_PEERCRED checks must remain. Verify the PBX effective UID/GID; do not chmod the control socket, add broad groups or run the PBX as root. A reviewed call-bound admission broker must reuse `InternalIntegration.admit/attach` in the 9024 owner composition, authenticate the actual PBX requester and bind the exact caller/attempt. This is a remaining integration change, not implemented by this audit.
5. **9024 does not currently install the private SIP independent observer, retained ringing guard or persistent fictional suppression coordinator.** Reuse those existing components through a reviewed composition/adaptation; do not transplant private peer assumptions or change the voice engine. The planned-media-detach hook in a5f57d6 is opted into by the private SIP adapter, not automatically by the bare persistent gateway.

The port proposal alone does not solve admission, ownership, DNC persistence or handoff. Applying it is not authorization to activate a production route.

## 4. Administrator-reviewable routing change

`extensions-lisa.review.conf.example` contains **only commented, inactive directives**:

- An exact 79791 entry in `<VERIFIED_EXISTING_INGRESS_CONTEXT>` goes directly to proposed `medicare-lisa-internal,79791,1`.
- That dedicated context starts with DENY defaults and empty media identity; it requires a verified, call-bound admission adapter before answering and running AudioSocket at **127.0.0.1:9024**.
- Missing AGI, invalid/expired/replayed admission, capacity exhaustion, unavailable media or uncertain ownership ends the Lisa attempt. No Goto/Dial/include fallback to 77777 or old media gateways exists.
- The context ends explicitly after media. Handoff remains absent until its separate gates/contracts and destination are approved.

The proposed context name must be checked for existing ownership. The adapter placeholder is deliberately not a fictional claim that an implementation is installed. Do not uncomment/install this draft. Once the collected evidence identifies the actual source and include locations, prepare the smallest source-file diff: one 79791 exception plus one dedicated context. Do not reassign a shared SIP peer's context or change unrelated wildcards/production extensions. If a generator owns `extensions-bot.conf`, change its approved source, not an overwritten generated output.

No numeric extension rename, public listener, production trunk, new Asterisk instance or new simulation framework is required by this plan.

## 5. Media gateway compatibility

The existing gateway implements UUID-framed AudioSocket, little-endian signed PCM16 mono at 8 kHz, 8-to-16 kHz input resampling for shared STT/VAD, TTS decoding and 16-to-8 kHz paced output. Asterisk AudioSocket supplies the UUID and PCM; it does not supply trustworthy VICIdial lead/agent/call ownership or consent metadata. A freshly generated UUID is not authorization unless it was admitted by the intended owner. [AudioSocket framing](https://docs.asterisk.org/Configuration/Channel-Drivers/AudioSocket/), [AudioSocket application](https://docs.asterisk.org/Latest_API/API_Documentation/Dialplan_Applications/AudioSocket/).

Earlier native tests reported by the user establish working Asterisk 18.10.0 bidirectional media. They do not establish the new shared-server 79791 resolution, a call-bound 9024 adapter, current peer authentication, staff authorization or actual VICIdial closer connection. Collector checks only local health/ownership/loaded modules; it makes no AudioSocket handshake, creates no admission and contacts no speech provider.

## 6. Closer discrepancy and lifecycle requirements

**25003 is the earlier explicitly confirmed destination; 25002 is a contradictory later brief.** Preserve historical 25003 metadata and private fixtures. Mark the dedicated integration's destination approval pending; do not silently switch to 25002 or enable either route. The administrator must confirm the actual extension, owning VICIdial PBX/peer/context, agent/queue behavior and disposition authority. No HTTP API or SIP success response is invented.

Before a handoff: completed current terminal playback, exact call/attempt ownership, current explicit consent, no refusal/withdrawal/DNC, current independent observation, and one unused route permit. During ringing: retain caller speech observation and immediate withdrawal cancellation; persist fictional opt-out before any re-entry. Acknowledge opt-out truthfully without claiming a production DNC write. After answer: independently correlate caller and intended closer answer plus actual shared bridge/conference membership; verify two-way speech. An INVITE, 200 OK, routing permit or media detach alone does not prove that connection.

AI/media resource cleanup is independent of PBX call ownership. Caller hangup always wins; retain unknown outcomes and quarantine unresolved ownership. Do not submit a successful transfer disposition based on playback, request ACK or cleanup. Actual disposition and durable customer suppression services remain unconnected.

## 7. One consolidated read-only server inspection

There is no configured SSH key/alias in this workspace. The user confirmed manual `root@65.108.15.117` password login and will execute the inspection. Do not send the SSH password to the assistant.

Open `scratch/lisa-read-only-server-audit-command.sh` in this workspace and paste its **entire contents as one command** into the existing Ubuntu root terminal. It embeds the collector in a `sudo python3 -B - <<'LISA_READ_ONLY_AUDIT'` block, so no source deployment, dependency installation or server file creation is required. It prints one sanitized JSON document to stdout. Send that JSON back for completion of the server-specific diff.

Alternatively, once the reviewed collector file is present in the server checkout, the equivalent one command is:

```bash
sudo python3 -B /opt/medicare-lab/voicebot/scripts/collect_lisa_server_evidence.py
```

The collector reads the requested Asterisk files and bounded local include graph; records source lines, context includes, candidate exact/wildcard routes and actions without raw application arguments; queries effective peers and selected dialplans with read-only Asterisk CLI commands; reads systemd ownership/drop-in metadata, selected environment values and `/proc/<gateway-pid>/environ` keys; records listening ports/PIDs; queries only the existing gateway's UNIX `health`; and stats (never reads) the credential file. Passwords, registration strings, SIP authentication headers, UUIDs, transcript text, unrestricted environment variables and raw ExecStart arguments are not exported. No `#exec` directive is executed. A file/peer/context/time budget or dynamic include creates an explicit evidence gap rather than a false complete audit.

The collector does not modify configuration, log in to VICIdial, issue AMI actions, initiate calls, touch active channels, reload modules/dialplan, restart services, install packages or probe external providers. A health request may perform the gateway's normal expired-admission housekeeping; it does not admit/revoke a call.

## 8. Backups, approval and exact rollback requirements

Before any later approved change, record installed source hashes, metadata/ACLs, effective routes and protected service PIDs/restarts. Create a root-owned 0700 backup directory with umask 077; preserve exact original bytes, owner/group/mode and ACLs of **the verified files actually changed**. Keep any credential-bearing server backup on that protected server, never in Git or a shared report. Include the authoritative generated-config source when applicable. No backups are created on the server by the current collector.

The final change record must name the actual ingress file/line, include file, new context file, source commit and approved admission/observer changes. These remain pending; a guessed `/etc/asterisk/extensions-bot.conf` replacement is not an acceptable executable patch.

Rollback after approval is the inverse of that exact diff:

1. Stop further **Lisa test admission** and observe zero Lisa-owned calls; never terminate unrelated active production calls.
2. Compare current file hashes with the recorded post-change hashes. If another administrator changed a shared file, restore only the reviewed Lisa hunk; do not overwrite their changes with a full old file.
3. Remove the single 79791 exception/new include and restore original reviewed context blocks from the protected backup, retaining all unrelated peers/wildcards. Restore service/source configuration only if it was part of the approved change; never replace the running gateway with the private 9025 service.
4. Asterisk must reparse an approved dialplan change to activate or roll it back. This requires a separately approved, monitored dialplan reload window; it is not an Asterisk restart, and the static reload scope is broader than one context. No reload command is executed or authorized by this audit. Reverify loaded routes, protected calls/services and original 79791 behavior after rollback.
5. Preserve suppression, outcomes, recordings and reconciliation records. Rolling back code does not erase opt-outs or invent a terminal result.

Until the active file/context evidence arrives, precise restore-file/reload commands cannot be finalized without guessing. The commented draft and unapplied Python patch are concrete review artifacts, not live-install instructions.

## 9. Authorized staff acceptance and readiness verdict

**Ready for read-only administrator review; NOT ready to activate shared-server internal VICIdial reception or connected handoff.** Gate activation on collected route/owner evidence, approved minimal diff, a compatible 9024 call-bound admission/observer/suppression composition, resolved closer destination, approved consenting-staff window and rollback ownership. No customer campaign is enabled.

| Acceptance item | Pass evidence | Fail/stop condition |
|---|---|---|
| Exclusive 79791 ownership | Loaded peer/context trace selects the exact Lisa route; request comes from authorized staff/test boundary | Any resolution/continuation to 77777, old gateway or unreviewed wildcard |
| Independent 9024 service | Listener PID matches expected service/process/control socket; 8380 and 9021–9023 owners unchanged | Wrong PID/port, duplicate listener, changed protected service |
| Admission/authentication | Authorized staff + fictional participant, single-use ticket bound to this PBX call/attempt; replay rejected | Arbitrary UUID, caller-ID-only trust, broadened UNIX permissions or guest access |
| Two-way conversation | Fresh directional recordings and actual transcript review; Nova-3, Emma +20%, introduction/interruption intact | One-way media, wrong bot, clipped acknowledgment, energy-only semantic claim |
| Consent and closer | Explicit recorded consent; approved destination; correlated answered caller/closer bridge plus both test phrases heard | Mere permit/ACK/200, wrong party, unknown ownership or observation gap |
| Refusal/opt-out/withdrawal | Immediate stop precedence; truthful acknowledgment; fictional durable suppression; ringing cancelled before closer connection | Continued screening/transfer, failed suppression or false durable DNC claim |
| Cleanup and rollback | Zero Lisa reservations/tasks/admissions; independent caller termination; protected PIDs/restarts/call continuity unchanged; reviewed rollback available | Orphan leg, retained capacity, reconciliation hold or unrelated service effect |

Use one controlled staff session at a time, within existing verified capacity. Do not rerun infrastructure installation or historical synthetic matrices. No readiness row is marked passed by this document.

## Local verification and deliverables

- Nine focused collector/privacy/include/template tests passed without any server or provider calls.
- The unapplied port guard accepts explicit 9024 and rejects eight missing/invalid/wrong-port cases; `git apply --check` passes. Application source was not patched.
- Existing conversation code, voice settings, Asterisk/service configurations and committed a5f57d6 lifecycle fixes are preserved.
- Review artifacts: this report, `dedicated-integration.review.json`, `extensions-lisa.review.conf.example`, `proposed-port-guard.patch`, `scripts/collect_lisa_server_evidence.py`, `tests/test_lisa_server_evidence.py`, and the generated single-command collector in `scratch/`.
- Native server configuration and actual VICIdial reception/closer connection remain unverified in this turn. The next input is the sanitized collector output, not another request for already-known versions, extensions or ports.
