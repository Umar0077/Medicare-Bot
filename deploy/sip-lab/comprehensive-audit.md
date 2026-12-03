# Consolidated isolated SIP audit and acceptance — ce16faf baseline

This supersedes the operational commands in runtime-fix.md. All three old private services must be stopped. Existing production Asterisk, Lisa browser 8380 and gateway 9024 remain running and are only inspected. Nothing here enables customer routing, live VICIdial control, public ports, autoload or a conference module.

## Implemented corrections and evidence boundary

- Added `res_speech` before AGI and retained sorcery → PJPROJECT → RTP. Asterisk 18.10 [res_agi.c](https://raw.githubusercontent.com/asterisk/asterisk/18.10.0/res/res_agi.c) explicitly declares `res_speech`; the administrator confirms the installed module exports all eleven missing functions. No speech engine plugin is needed just to satisfy the AGI API.
- Audits every strong dynamic import, not only ast_* prefixes, against core, DT-linked libraries and the explicit allowlist. Missing binaries/libraries, tool failures, unresolved imports and the confirmed PJPROJECT export are collected together. Installed candidate modules are scanned recursively for symbol providers but never loaded or automatically added. Candidate suggestions are evidence for review, not permission to enable modules.
- Checks hashes, declared dependency order, every generated private config, restrictive file/directory access, actual AGI interpreter imports, model checksum, all stopped-lab private ports, service restrictions and credential metadata. Root orchestration verifies the private AMI credential matches the private PBX without printing either value.
- Runtime CLI waits for full boot, checks every required module in BOTH PBXs, built-in dependencies, PCMU translation, zero channels and all ingress/return routes. All discoverable failures are retained, rather than returning after the first missing module. Startup never enrolls a participant.
- Fixed quoted digest token serialization, wrong-transaction ACK/CANCEL acceptance, CANCEL cleanup for abandoned INVITEs (including answer races), invalid RTP padding, BYE acknowledgment evidence, dialog tag checks, bounded speech draining and independent endpoint teardown.
- Fixed control replies exceeding the old 8 KB limit; health excludes verbose bot text and credential hashes. Added unused-ticket revocation, explicit durable SQLite suppression evidence, final per-case cleanup collection, AMI startup readiness and fail-closed retained-monitor RPC errors. Withdrawal remains effective if closer answer races the recognized stop.
- The acceptance cycle starts uniquely named, restricted private PBXs. It stops only its owned transient units and the explicitly started private gateway, on success or failure. Existing old PBX units are never redefined. Protected service PID/state/restart counters and browser health must match before/after.

The development host has no running Docker Linux engine. WSL inspection could not establish a usable distribution. Therefore native Ubuntu 18.10 execution of these changes, real provider recordings and actual VICIdial reception/handoff are **unverified**. Local UDP tests use an emulated PBX. The administrator execution below is the native acceptance gate, not an optional substitute for it.

## Complete reviewed load manifest

The installed ELF report is authoritative for this Ubuntu build. The following is the complete executable manifest; runtime initialization is separately required:

| Order | Module | Required module dependency / purpose |
|---:|---|---|
| 1 | res_sorcery_config | Preload; core sorcery configuration backend |
| 2 | res_pjproject | Preload; requires res_sorcery_config; exports ast_sockaddr_to_pj_sockaddr |
| 3 | res_speech | Preload; exports AGI's speech API; no recognition engine configured |
| 4 | res_timing_timerfd | Linux timer backend |
| 5 | format_wav | Private directional MixMonitor WAV recordings |
| 6 | bridge_simple | Private two-leg bridge |
| 7 | app_mixmonitor | Recording application |
| 8 | res_audiosocket | AudioSocket resource/API |
| 9 | app_audiosocket | Requires res_audiosocket |
| 10 | pbx_config | Private dialplan parser |
| 11 | res_rtp_asterisk | Requires res_pjproject in the confirmed build |
| 12 | codec_ulaw | PCMU ↔ signed linear translation |
| 13 | codec_alaw | Advertised PCMA translation |
| 14 | chan_sip | Core built-ins ccss, dnsmgr, udptl; UDP peers only |
| 15 | app_dial | Core built-in ccss; private closer Dial |
| 16 | app_exec | TryExec around AudioSocket |
| 17 | res_agi | Requires res_speech; authenticated local admission/return gate |

`ccss`, `dnsmgr`, `udptl` are built-in loader dependencies, not additional guessed .so files. [chan_sip source](https://raw.githubusercontent.com/asterisk/asterisk/18.10.0/channels/chan_sip.c), [app_dial source](https://raw.githubusercontent.com/asterisk/asterisk/18.10.0/apps/app_dial.c), and [loader source](https://raw.githubusercontent.com/asterisk/asterisk/18.10.0/main/loader.c) distinguish them. `res_crypto` and `res_http_websocket` are optional for chan_sip and are not enabled for this UDP lab. The installed-symbol audit will fail closed if this build unexpectedly has additional strong dependencies.

Removed from the SIP allowlist: res_clioriginate, app_playback, format_sln. They remain unchanged for the separate historical native harness. No chan_pjsip, conference, customer trunk or arbitrary function module is enabled. Optional module initialization/config dependencies that cannot be proven from ELF are checked by actual private full-boot/module/translation/dialplan validation; static PASS never means native PASS.

## Publish one reviewed update

In the development PowerShell checkout:

```powershell
git diff --check
git add telephony/sip_dependencies.py telephony/module_symbols.py telephony/synthetic_sip.py telephony/caller_guard.py telephony/sip_lab.py scripts/prepare_sip_lab.py scripts/check_sip_lab.py scripts/repair_private_sip_modules.py scripts/sip_lab_agi.py scripts/synthetic_sip_acceptance.py scripts/sip_lab_preflight.py scripts/run_sip_lab_acceptance.py tests/test_synthetic_sip.py tests/test_sip_comprehensive.py deploy/sip-lab/README.md deploy/sip-lab/comprehensive-audit.md deploy/sip-lab/comprehensive-validation.json
git commit -m "Audit private SIP dependency closure and consolidate native acceptance"
git rev-parse HEAD
# After review, publish this branch once:
git push origin HEAD
```

On Ubuntu, set NEW_COMMIT to that reviewed commit; do not reset or discard local modifications:

```bash
set -euo pipefail
cd /opt/medicare-lab/voicebot
test -z "$(git status --porcelain)"
old_commit=$(git rev-parse HEAD)
printf 'Rollback revision: %s\n' "$old_commit"
NEW_COMMIT=REPLACE_WITH_REVIEWED_COMMIT
git fetch origin
git merge --ff-only "$NEW_COMMIT"
lab_root=/var/lib/lisa-sip-lab/private-20261203T163934Z
```

## One comprehensive preflight (no services started)

```bash
sudo /opt/medicare-lab/voicebot/.venv/bin/python \
  /opt/medicare-lab/voicebot/scripts/run_sip_lab_acceptance.py --root "$lab_root"
```

It creates a fresh `comprehensive-<UTC microseconds>` evidence directory. `cycle.json` names protected-service/credential problems; `preflight.json` lists **all** dependency, configuration, permissions, ports, asset and systemd blockers. These checks run as the actual dedicated service UID wherever permissions matter. The wrapper itself requires root solely for systemd orchestration and credential metadata inspection.

Expected preflight result is PASS_PREFLIGHT_ONLY. Module-only template mismatches are marked repairable, not silently ignored; all other mismatches block execution and identify their exact private filename. Do not replace custom configurations to get past this check. No sudo permission widening, package installation, production module operation or timeout increase is part of remediation. Raw credentials/config values are never included in the reports.

## One repair and native acceptance execution

```bash
sudo /opt/medicare-lab/voicebot/.venv/bin/python \
  /opt/medicare-lab/voicebot/scripts/run_sip_lab_acceptance.py \
  --root "$lab_root" --execute --authorized-synthetic
```

This reruns comprehensive preflight, backs up and atomically replaces only the six private modules/sorcery/pjproject files, rechecks exact configuration, starts two restricted transient private PBXs, collects all native startup failures, starts only lisa-sip-lab, waits for authenticated AMI readiness, then runs the self-contained caller/closer. No existing unit is overwritten. Private PBX network policy is deny-all except localhost. The Python speech runner needs the existing authorized HTTPS/WSS provider access; its SIP/RTP destinations remain hardcoded loopback. It uses systemd LoadCredential, not command-line secrets.

Fixed ports: private SIP 15060/15061, caller/closer 15062/15063; private RTP/RTCP 24000–24199 and endpoint RTP 25062/25063; AMI 15038; gateway 9025. Preflight binds probes only while private services are stopped. The 8380 and 9021–9024 ports are never bound, reconfigured or reused by this package.

All scenarios use new fictional identities and actual synthetic speech with unchanged Nova-3 / Emma Neural +20% for Lisa. GuyNeural is only the synthetic endpoint stimulus. Scenarios: greeting, refusal, optout, consented handoff, withdrawal during ringing. Enrollment is after startup/AMI/media endpoint readiness. Wrong credentials, absent transcripts, malformed media, uncertain cancellation, missing ACK/BYE evidence or unknown bridge outcomes cannot produce a pass.

Outputs under the fresh evidence directory:

- preflight.json / preflight-after.json: full static dependency and config findings;
- repair.json: exact private backup directory;
- startup.json: both native module lists, built-ins, translations, routes and failures;
- acceptance/report.json and scenario/report.json: actual provider transcripts/word times, final owned outcome, private bridge evidence, suppression and cleanup;
- directional caller/closer WAVs and monotonic endpoint timelines;
- cycle.json: stage exit codes, protected service snapshots, cleanup and sanitized warning/error categories from ONLY the uniquely named private PBX journals.

Every case must pass, with zero admissions/enrollments, active sessions/reservations, reconciliation hold or new gateway errors. Handoff additionally requires explicit spoken consent, authenticated closer ACK, independently observed current answered private bridge, and distinct verification phrases transcribed in both directions. Refusal/DNC must match the exact terminal outcome, include the acknowledgment and not continue qualification. DNC additionally needs persisted suppression plus rejected reenrollment. Ringing withdrawal needs actual retained Nova-3 stop recognition and no closer answer. Any closer-answer race is stopped but fails the ringing-specific acceptance criterion.

The runner always stops its own private processes, even after PASS, and verifies existing service health. Nonzero exit is an automatic stop condition: inspect all report blockers before another run. Do not erase suppression or reconciliation markers. A warning/error journal category requires private-log review even if the protocol/ASR tests pass; no category is hidden or automatically relabeled harmless. Review final sentences, intelligibility and interruption behavior by listening to the fresh WAVs. ASR criteria are not human listening.

## Rollback and external boundary

If interrupted, stop only the exact `lisa-sip-acceptance-<stamp>`, `lisa-sip-audit-bot-<stamp>`, `lisa-sip-audit-return-<stamp>` units recorded by this cycle and `lisa-sip-lab.service`. Never use wildcard Asterisk stop commands. The automatic finally block performs this on ordinary failures/timeouts. Preserve all evidence and state; if the process was killed externally, confirm no private units remain active.

While private PBXs are stopped, restore the exact backup directory named in repair.json:

```bash
backup="$lab_root/REPLACE_WITH_REPORTED_module-backup_DIRECTORY"
for role in bot return; do
  for name in modules.conf pjproject.conf sorcery.conf; do
    if sudo test -f "$backup/$role-$name"; then
      sudo install -o lisa-sip-lab -g lisa-sip-lab -m 600 \
        "$backup/$role-$name" "$lab_root/$role/$name"
    fi
  done
done
cd /opt/medicare-lab/voicebot
test -z "$(git status --porcelain)"
git switch --detach "$old_commit"
curl --fail http://127.0.0.1:8380/health
sudo systemctl show asterisk.service medicare-voicebot-lab.service \
  medicare-telephone-gateway.service -p ActiveState -p MainPID -p NRestarts
```

If restoring the old allowlist reintroduces missing dependencies, leave the lab stopped. Never bypass validation. No production configuration rollback is needed because none was changed.

Private success does **not** prove actual VICIdial reception or closer connection. Still required: reviewed remote SIP topology and route ownership; approved isolated VICIdial peer/participant window; independently correlated dialer-side caller/closer answer and bridge/conference evidence; authoritative disposition mapping and production suppression authority. The synthetic caller retains its own PCM during ringing; actual VICIdial participants still need a verified retained-media/remote withdrawal path. Actual call control remains disabled and dispositions are not submitted.
