# Read-only evidence request for the authorized VoIP administrator

This is an evidence checklist, not permission to connect, change configuration,
start calls or run API operations. No administrator message has been sent.
Collect only through your existing authorized access. Do not provide passwords,
API keys, unredacted customer logs, telephone numbers, recordings or full database
exports. Use a consistent fictional mapping for identifiers in topology examples.

For each item supply: evidence ID, collection date/time/timezone, anonymized host
role, version/source, collector, sanitized artifact, and any redactions or gaps.
Existing evidence is preferable to generating new traffic. If no safe evidence
exists, mark it pending for the separately authorized lab.

## Asterisk evidence

| ID | Required evidence | Acceptance question |
|---|---|---|
| A01 | Full 18.x version, distro/package revision, architecture, OS/glibc and local patches | Which exact source/build is installed? |
| A02 | Installed AND loaded chan_sip module, configured transport/codec summary without secrets | Is the intended driver usable here? |
| A03 | app_audiosocket and res_audiosocket module state and AudioSocket application help | Is the selected application route supported? |
| A04 | chan_audiosocket state only if a channel-driver route is proposed | Which route is actually intended? |
| A05 | Supported codecs and translation paths to/from 8 kHz signed-linear; patch summary for AudioSocket | Is the PCM format contract valid on this build? |
| A06 | Sanitized dialplan definitions/includes for 79791 and 25003 in their actual contexts | What executes, who owns the destinations, and which includes affect resolution? |
| A07 | Existing answer/progress, application return, hangup handler and timeout logic for those routes | Who owns each leg after media loss, transfer and AI cleanup? |
| A08 | Conference technology/modules, local-channel topology, optimization/masquerade behavior | Is audio caller-only or a mixed conference, including bot/closer echo? |
| A09 | Redacted AMI listener/ACL/TLS-or-tunnel design, event permissions/filter summary | Can an observer be isolated and least-privileged? |
| A10 | Existing synthetic/sanitized Newchannel/Newstate/Dial/Bridge/Conference/Hangup/VarSet traces with stable ID mapping | How do caller, bot, remote agent and closer legs correlate? |
| A11 | Reconnect, snapshot/reconciliation and clock synchronization design | How are missing/out-of-order events and timestamps handled? |

Examples of read-only CLI queries for the administrator to adapt on the correct
host (not executed by this review):

```text
core show version
module show like chan_sip
module show like app_audiosocket
module show like res_audiosocket
module show like chan_audiosocket
core show application AudioSocket
core show translation
dialplan show 79791@<confirmed-context>
dialplan show 25003@<confirmed-context>
```

Use local CLI help to confirm syntax. These examples intentionally exclude
reload/restart/module-load, originate, redirect, hangup and configuration writes.
Review output before sharing; even route definitions can contain sensitive data.
[Asterisk CLI overview](https://docs.asterisk.org/Operation/Asterisk-Command-Line-Interface/).

## VICIdial evidence and unresolved native contracts

| ID | Required evidence | Acceptance question |
|---|---|---|
| V01 | Version 2.14-934a/build 250103-0843 evidence, file/package hashes and customization history | Does the running handler match the supplied build? |
| V02 | Matching sanitized ra_call_control handler/document excerpt, including parameter parsing | Does it use `value`, `status`, or a documented/custom `val` alias? |
| V03 | Handler rules for EXTENSIONTRANSFER, default context, prefix handling, destination validation | Does the native route resolve specifically to owned closer 25003? |
| V04 | Native call-ID source: CallerID name/SIP header/variables and propagation through each leg | Which identifier must bind a request to the current call? |
| V05 | Sanitized configuration/status inventory for 15051–15099, enabled subset, sessions/channels per identifier and reservations | Which of the 49 are actually available, and can external owners allocate them? |
| V06 | Remote-agent, campaign/in-group, bot 79791 and closer 25003 ownership diagram | Which controller is authoritative, and which races are possible? |
| V07 | Exact success/rejection/timeout response shapes and any operation idempotency support | Is an acknowledgment only acceptance, and how are retries reconciled? |
| V08 | Required disposition codes, allowed values, default behavior, write timing, call-length update and final writer | Does transfer acknowledgment write RAXFER before completion; how are failures corrected? |
| V09 | Hangup semantics: caller leg versus agent/conference, disconnect evidence and cleanup owner | Can closing AI/media accidentally end or retain the wrong leg? |
| V10 | Error/timeout/duplicate-request behavior and authorized test expectations | What must remain unknown rather than retried or reported successful? |

The public Agent API uses `value` for call identity and `status` for disposition;
`val` is not documented as an alias. Its 2025-08-30 revision is newer than the
target build, so a version-matched handler is required. The local fixture
validator rejects `val`; no live request builder exists.
[Public Agent API](https://vicidial.org/docs/AGENT_API.txt).

Do not run a live API operation merely to discover its behavior. Read existing
matching code/docs and obtain sanitized synthetic traces from an approved lab.
The closer is 25003; superseded 25002 must not appear as an active route default.

## Security, licensing and lab governance evidence

- S01: named lab owner, isolated host/network boundaries, no reachable production
  dialer or PSTN/customer routes, allowed synthetic participants and test window.
- S02: authentication/secret-store design; distinct observation and native-control
  permissions; ingress allowlist/session authentication beyond a UUID.
- S03: approved call purpose, required disclosures/consent, recording policy and
  withdrawal response; qualified organizational review remains outstanding.
- S04: provider and voice service licensing/terms for the intended workload;
  the existing Emma/edge-tts implementation is not proof of production entitlement.
- S05: durable DNC authority, pre-admission/retry enforcement, cross-process
  persistence, retention and audit ownership; synthetic JSONL is not sufficient.
- S06: privacy/security review, data minimization, retention/deletion, encryption,
  approved regions and incident/kill-switch ownership.
- S07: Linux runtime/CPU/architecture, approved package/model sources, artifacts
  and hashes, disk/memory limits and process supervision/shutdown policy.

Acceptance requires explicit answers or documented blockers, not presumed
availability from version numbers or a supplied identifier list.
