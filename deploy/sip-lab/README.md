# Lisa isolated SIP integration — consolidated runbook

This package replaces HTTP-first reception assumptions with a **private SIP IP-to-IP laboratory**. It uses the existing installed Asterisk binary/modules and shared AudioSocket/conversation implementation. It does not modify the running browser, gateway 9024, production SIP peers, dialplan or RTP configuration. No VICIdial HTTP client is used. Existing HTTP evidence tooling is relevant only if a separately approved disposition/control integration later requires it.

Confirmed server: release 1a674d5, fixes 317b0fe, Ubuntu 22.04.5/Python 3.12.14/Asterisk 18.10.0. The bot/media host need not contain VICIdial's web/API or conference services. Missing local api.php, unloaded MeetMe and stopped ConfBridge do not block this private SIP Dial design. **Do not install/load conference modules on production.** Target VICIdial remains 2.14-934a build 250103-0843; destinations 79791 and 25003; inventory 15051–15099 is not an availability declaration.

## Executable topology and boundaries

```text
local test caller endpoint (127.0.0.1:15062)
  -> private return PBX SIP 127.0.0.1:15061, lab-call/79791
  -> private bot PBX SIP 127.0.0.1:15060, lab-ingress/79791
  -> AGI claim: same-UID control socket + single-use enrolled ticket
  -> AudioSocket 127.0.0.1:9025 (separate Lisa SIP lab process)
  <-> unchanged ConversationSession / Nova-3 / Emma Neural +20%
  -> protocol end + independent AGI consent gate
  -> Dial(SIP/LAB_RETURN/25003,20)
  -> private return PBX lab-closer/25003
  -> local test closer endpoint (127.0.0.1:15063)

private bot AMI 127.0.0.1:15038 -> read-only observer -> independent call lease
```

One controlled call at a time. All users/participant records are fictional. SIP digest secrets are freshly generated; guests are rejected, peers are pinned to loopback/source ports, direct media disabled, codecs ulaw/alaw only. Single-use admission expires after 60 seconds and binds an opaque media UUID to a hashed private channel identity. AGI initializes DENY before any RPC. Caller-ID and extension digits do not establish authorization. The return route is hardcoded, not supplied by callers.

9025 is a proposed **new** loopback endpoint checked before generation and atomically bound at startup; 9024 is reused in code/functionality, not occupied by a competing listener. Existing ports 8380/9021–9024 remain untouched. The PBXs use isolated databases, logs, spool and control sockets. No production includes, trunks, DNS SIP destinations, default outbound pattern or conference modules exist in generated files. Private PBX systemd units below restrict all IP traffic to localhost, including RTP. No private port needs firewall exposure or external publication.

The return design is anchored `Dial`, not SIP REFER and not a VICIdial native transfer API call. It may leave the original remote-agent/conference leg owned by VICIdial. **SIP bridging alone does not prove correct VICIdial ownership, agent availability or disposition synchronization.** This package submits no dispositions and cannot claim native VICIdial connection verification.

## Implemented components

- `telephony/sip_lab.py`: persistent composition, enrolled admission, call ownership, durable restart hold, read-only AMI normalization/correlation, one-shot return permit, independent cleanup, bounded sanitized health/results.
- `scripts/sip_lab_service.py`: non-root Linux composition root, existing real providers, model preflight, credential loading, signal shutdown, observer failure exits closed.
- `scripts/sip_lab_agi.py`: local AGI claim/return helper; no shell, HTTP or arbitrary destination.
- `scripts/sip_lab_control.py`: same-UID health and enrollment client. Ticket output is a secret.
- `scripts/prepare_sip_lab.py`: fresh private configurations, module/library/port checks; never starts/reloads a PBX.
- `scripts/check_sip_lab.py`: version, module/control-socket and dialplan validation against explicit private `-C` paths only.
- `scripts/sip_lab_acceptance.py`: fresh, call-correlated directional WAV/report bundle. Never promotes energy to semantic acceptance.
- `scripts/review_telephone_recordings.py`: existing authorized Nova-3 transcript reviewer now explicitly records a missing closer recording rather than requiring a fake closer WAV.
- `deploy/sip-lab/lisa-sip-lab.service`: separate restricted service, no automatic restart or enablement.
- `tests/test_sip_lab.py`: loopback composition/event/ownership/media and generated-config tests.
- `telephony/internal_gateway.py`: shields final cleanup against cancellation arriving during disconnect; retains the original handler identity so reservations/bindings are released correctly.

The existing conversation engine and profiles are not edited. Persistent suppression is for fictional test participants only. Its failure or unresolved ownership creates an operator reconciliation barrier. On restart with an unresolved call, enrollment is denied. The barrier is not automatically erased to make a test pass.

The SIP root uses a local intent recorder, not the HTTP-shaped remote-agent mock. Its acknowledgment means only “intent retained”; the later one-shot AGI permit, SIP answer and bridge evidence are separate states. No result of this local recorder is a deployed VICIdial response.

### Asterisk 18 return semantics

Asterisk 18.10 `app_audiosocket` returns an error on protocol termination; EOF can also fail while forwarding subsequent caller audio. A plain next-priority `Dial` is therefore not a reliable return path. The private lab explicitly ends AudioSocket and uses `TryExec(AudioSocket(...))`, followed by a separate consent gate. A nonzero AudioSocket result itself never grants permission. Actual caller hangup, technical failure, missing final playback, withdrawal, DNC, observation gap or missing consent denies the route. Errors remain visible in private logs.

Source review: [Asterisk 18.10 AudioSocket](https://raw.githubusercontent.com/asterisk/asterisk/18.10.0/apps/app_audiosocket.c), [resource framing](https://raw.githubusercontent.com/asterisk/asterisk/18.10.0/res/res_audiosocket.c), [TryExec implementation](https://raw.githubusercontent.com/asterisk/asterisk/18.10.0/apps/app_exec.c). This is source-backed design, not a claim that the new sequence ran natively here.

## Installation on an authorized isolated test host

Final local verification: **67 targeted Python tests in 17.009 seconds: 66 passed, one Linux-only UNIX-socket test skipped**. This includes ten new SIP composition/configuration tests, existing internal integration/ownership/lifecycle tests, eleven semantic conversation tests and six browser parity tests. All six JavaScript suites pass; Python compilation and `git diff --check` pass. No historical installation or full simulation matrix was rerun.

The loopback tests execute the shared engine/AudioSocket and an emulated read-only AMI server with fictional callbacks and tone TTS. They do not run SIP signaling, Asterisk, real provider speech or a VICIdial closer. WSL was unavailable/timed out and Docker was unavailable in this development session. Native configuration parsing, private module loading, systemd sandbox behavior, actual SIP/AGI return sequence, acoustic semantics and remote closer evidence remain **not executed**, not passing-by-assumption. Machine-readable evidence is in `deploy/sip-lab/validation.json`.

Reproduce the focused checks without replaying old matrices:

```bash
PYTHONPATH=.:tests .venv/bin/python -m unittest test_sip_lab \
  test_internal_vicidial_integration test_internal_gateway test_telephony_lifecycle \
  test_telephone_semantics test_session_transport_parity
for suite in tests/*.cjs; do node "$suite" || exit 1; done
```

Commands are for administrator execution after reviewing the package; **none was executed on the server by this task**. Do not use these commands to change the current production routes. The source must already be updated to the reviewed package commit. Do not reinstall dependencies/Asterisk/models. Preserve the old release hash and existing evidence.

After reviewing the local package commit, push explicitly from development with `git push origin HEAD`. On Ubuntu, record `git rev-parse HEAD`, require a clean `git status --porcelain`, run `git fetch origin`, inspect `git show --stat REVIEWED_SIP_PACKAGE_COMMIT`, then `git merge --ff-only REVIEWED_SIP_PACKAGE_COMMIT`. Do not use a hard reset. Source update alone is not a service restart; the procedures below start only separate lab units.

```bash
cd /opt/medicare-lab/voicebot
git status --short
git rev-parse HEAD
sudo useradd --system --user-group --home-dir /var/lib/lisa-sip-lab --shell /usr/sbin/nologin lisa-sip-lab
sudo install -d -o lisa-sip-lab -g lisa-sip-lab -m 700 /var/lib/lisa-sip-lab
sudo install -d -o root -g root -m 700 /etc/lisa-sip-lab
# Reuse the existing authorized Deepgram credential without displaying it.
sudo install -o root -g root -m 600 /etc/medicare-telephone-gateway/credentials/deepgram /etc/lisa-sip-lab/deepgram
sudo -u lisa-sip-lab test -x /opt/medicare-lab/voicebot/.venv/bin/python
sudo -u lisa-sip-lab test -r /opt/medicare-lab/voicebot/assets/silero/silero_vad_v5.1.onnx
```

If the account exists, omit `useradd`. If the read checks fail, use the administrator-approved existing project read group; do not weaken source/model/credential permissions. systemd loads credentials inside ExecStart; no credential-reading ExecStartPre is added.

Generate into a **fresh** directory (do not overwrite prior runs):

```bash
lab_root="/var/lib/lisa-sip-lab/private-$(date -u +%Y%m%dT%H%M%SZ)"
sudo -u lisa-sip-lab /opt/medicare-lab/voicebot/.venv/bin/python \
  /opt/medicare-lab/voicebot/scripts/prepare_sip_lab.py --output "$lab_root" \
  --module-dir /usr/lib/x86_64-linux-gnu/asterisk/modules
sudo install -o root -g root -m 600 "$lab_root/ami.secret" /etc/lisa-sip-lab/ami
```

Generation checks all original native modules plus `res_rtp_asterisk`, `codec_ulaw`, `codec_alaw`, `chan_sip`, `app_dial`, `app_exec`, `res_agi`; module autoload remains disabled. Missing modules/dependencies fail; no package installation or production module loading is attempted. It probes TCP 9025/15038, UDP 15060–15063 and RTP 24000–24199. Actual process binding remains authoritative against races.

Start only the two new private processes. Retain systemd's IP restrictions; if unsupported, stop and obtain an equivalent approved isolated network boundary rather than remove protection:

```bash
for role in bot return; do
  sudo systemd-run --unit="lisa-sip-pbx-$role" --uid=lisa-sip-lab --gid=lisa-sip-lab \
    --property=NoNewPrivileges=yes --property=ProtectSystem=strict \
    --property="ReadWritePaths=$lab_root" --property=ProtectHome=yes \
    --property=IPAddressDeny=any --property=IPAddressAllow=localhost \
    --property=RestrictAddressFamilies='AF_UNIX AF_INET AF_INET6' \
    --property=UMask=0077 --property=LimitNOFILE=256 \
    /usr/sbin/asterisk -f -C "$lab_root/$role/asterisk.conf"
done
sudo -u lisa-sip-lab /opt/medicare-lab/voicebot/.venv/bin/python \
  /opt/medicare-lab/voicebot/scripts/check_sip_lab.py --root "$lab_root" \
  --output "$lab_root/startup-review.json"
sudo systemctl status lisa-sip-pbx-bot lisa-sip-pbx-return --no-pager
```

Do not continue unless private readiness passes. Inspect failures only in these units; preserve the directory. No production restart/reload is part of recovery. Then install/start the separate Python service:

```bash
sudo install -o root -g root -m 644 deploy/sip-lab/lisa-sip-lab.service /etc/systemd/system/lisa-sip-lab.service
sudo systemd-analyze verify /etc/systemd/system/lisa-sip-lab.service
sudo systemctl daemon-reload
sudo systemctl start lisa-sip-lab.service
sudo -u lisa-sip-lab .venv/bin/python scripts/sip_lab_control.py health
curl --fail http://127.0.0.1:8380/health
sudo systemctl show medicare-telephone-gateway.service -p ActiveState -p NRestarts
```

`daemon-reload` reads unit definitions; it does not restart existing services. Do not enable boot startup for this acceptance lab. Require `ami_ready=true`, zero active calls/reservations and no reconciliation hold. This standalone lab's AMI account has read permissions and empty write permissions; the client sends Login/Ping only, never Originate/Redirect/Hangup/Setvar.

## Controlled SIP acceptance

**Current consolidated procedure:** use [comprehensive-audit.md](comprehensive-audit.md)
for the ce16faf dependency/configuration/endpoint audit and single repair/start/test/stop command.
It supersedes the earlier runtime-fix commands and external-softphone instructions below.

**Earlier runtime correction:** [runtime-fix.md](runtime-fix.md)
for the confirmed PJPROJECT/RTP dependency failure and the self-contained Python
caller/closer. That runbook supersedes the external-softphone requirement below.
It also supplies retained caller-side speech monitoring for synthetic ringing-time
withdrawal; real VICIdial retained-media integration remains unverified.

Use two existing local test SIP endpoints on the isolated host (no installation performed here): caller binds UDP 127.0.0.1:15062, identity/auth user `LAB_PARTICIPANT`; closer binds UDP 127.0.0.1:15063, identity/auth user `LAB_CLOSER`. Both use the generated `sip.secret`, proxy 127.0.0.1:15061, ulaw/alaw, no registration required, no STUN/NAT/public listener. Keep credentials and SIP traces private. Endpoint support for a custom INVITE header is required; do not replace it with Caller-ID authentication.

```bash
sudo -u lisa-sip-lab .venv/bin/python scripts/sip_lab_control.py enroll \
  --participant SIM_PARTICIPANT_A --agent SIM_RA_A --mode user_first
```

Within 60 seconds, configure that one caller INVITE with `X-Lisa-Ticket: <returned ticket>` and dial **79791** through the private return PBX. Never place the ticket in shared logs or screenshots. Use another fictional participant for tests after opt-out; do not delete suppression to retest the same opted-out participant. Health never returns admission credentials.

1. **Reception:** caller asks why Lisa is calling, then exchanges multiple spontaneous synthetic utterances. Confirm Nova-3/Emma +20%, no repeat introduction, intelligible two-way audio, expected call identity, and no old-bot 77777 routing.
2. **Safeguards:** fresh refusal, DNC, interruption and withdrawal calls. No closer INVITE after refusal/withdrawal; one truthful complete acknowledgment; prompt cancellation; durable lab suppression blocks re-enrollment.
3. **Consenting handoff:** follow the unchanged qualification flow and explicitly consent to speaking with a representative. The private closer endpoint must ring and answer; both participants exchange a unique phrase. The caller must remain connected while AI/media resources close independently. Route permission and SIP response alone are not acceptance.
4. **Failures:** reject or leave the closer unanswered, hang up during ringing, present a duplicate/expired ticket, use the wrong call handle, disconnect the private observer. Unknown/gapped outcomes must stay unverified and block further admission until reconciliation.

The 30-second handoff observation budget is new to this isolated SIP Dial path (20-second ringing deadline), not a change to the existing audio/endpoint timers or production gateway. The observer supports one private Dial leg and ordinary Asterisk 18 Uniqueid/DestUniqueid/BridgeUniqueid events. It does not guess conference, masquerade, REFER or remote bridge relationships. Both answer and current shared-bridge membership are required for a **private bot PBX bridge** result. VICIdial-side closer identity/connection still needs independent remote evidence.

**Remaining cutover limitation:** after AudioSocket detaches, Lisa no longer receives caller speech during SIP ringing. Refusal/withdrawal is enforced while STT is attached and at the final gate; caller hangup is independently observed afterward. Verbal withdrawal during ringing requires a reviewed retained-media/remote-leg mechanism before that behavior can be accepted for VICIdial. Do not claim that the local Dial test resolves it.

Collect per-call recordings without overwriting:

```bash
# Obtain the private caller Uniqueid locally; it is not a customer identifier.
sudo -u lisa-sip-lab .venv/bin/python scripts/sip_lab_acceptance.py \
  --recordings "$lab_root/bot/recordings" --caller-uniqueid PRIVATE_CALL_UNIQUEID \
  --scenario greeting --output "$lab_root/review-greeting-$(date -u +%Y%m%dT%H%M%SZ)"
```

Repeat with the actual scenario name and fresh directory. The collector validates PCM format, hashes recordings, correlates the health result and labels semantic/remote-closer review pending. Run the existing authorized transcription utility against these folders with a new output directory, using the existing approved Deepgram credential handling. Do not invent a closer.wav when none was captured. Record real interim/final/cancellation timings through approved sanitized tracing; the current aggregate report cannot reconstruct missing STT callback history. Missing traces are acceptance gaps, not inferred measurements.

## Exact remaining administrator evidence

No need to reconfirm the known versions/extensions/inventory. On the **actual SIP/dialer host**, not necessarily this media server, provide sanitized:

- Actual inbound/outbound peer definitions: source/destination host roles, ports, contexts, codecs, transport/auth method, ACLs, NAT/directmedia and header preservation. The repository's 192.0.2.x peers are documentation fixtures, not verified production settings.
- The explicit isolated source context/include chain for 79791 and return context for 25003; proof that no wildcard reaches 77777 or customer/PSTN routes. Confirm an isolated host and participant window.
- Whether return `Dial` is accepted or a different SIP transfer mechanism is required; who owns caller, remote-agent and closer legs; whether the remote agent stays occupied; which leg may be ended without ending the participant.
- Enabled/available subset of 15051–15099, authentication authority, and the administrator-approved call/participant identity mapping. Do not infer availability from inventory.
- Synchronized sanitized SIP/AMI traces from both sides showing the originating caller, remote-agent/conference leg, answered closer, actual bridge/conference membership, disconnect and failure. Identify conference technology on the host that owns it; do not load conference modules locally for discovery.
- Disposition writer/status mapping/idempotency, durable production suppression authority, and a mechanism for withdrawal during return ringing. SIP success does not implement any of these.

Read-only collection commands on the appropriate administrator-confirmed host:

```text
core show version
sip show peer <CONFIRMED_ISOLATED_PEER>
dialplan show 79791@<CONFIRMED_ISOLATED_INGRESS_CONTEXT>
dialplan show 25003@<CONFIRMED_ISOLATED_RETURN_CONTEXT>
module show like app_meetme
module show like app_confbridge
```

Collect existing sanitized traces; do not enable broad production SIP debug or initiate a live call for discovery. API source/samples are not an ingress prerequisite under this architecture. If the authoritative disposition mechanism needs an API, collect that contract on the actual web/API host and keep its writer disabled meanwhile.

## Acceptance labels and rollback

**Priority 1 complete** only after an actual authorized isolated VICIdial participant reaches Lisa through the reviewed SIP path and fresh recordings prove complete two-way behavior. **Priority 2 complete** only after explicit consent and independent VICIdial-side evidence plus participant phrase exchange prove caller-to-intended-closer connection, with correct ownership/cleanup. Neither priority is claimed complete by this package or its offline tests.

To stop this lab only:

```bash
sudo systemctl stop lisa-sip-lab.service
sudo systemctl stop lisa-sip-pbx-bot.service lisa-sip-pbx-return.service
sudo systemctl disable lisa-sip-lab.service
curl --fail http://127.0.0.1:8380/health
sudo systemctl show medicare-telephone-gateway.service -p ActiveState -p NRestarts
```

Retain private configuration, WAVs, test reports, suppression database and `reconciliation-required` marker. Do not remove a hold until the administrator verifies both private PBXs have no orphan caller/closer legs and records the unresolved outcome. Archive the marker with the evidence rather than silently deleting it. A fresh lab may use a new state directory only after carrying forward fictional suppression. No production dialplan rollback is required because none is changed. Do not restart production Asterisk/browser/gateway 9024. No automatic Git push or deployment is performed.
