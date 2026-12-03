# Private SIP runtime correction and executable acceptance

Baseline: a41ca41. This procedure updates only the already-created private lab. It does not install Asterisk, alter production configuration, restart production Asterisk, or touch the browser 8380 or telephone gateway 9024. No execution on Ubuntu is claimed by the development tests.

## Root cause and correction

The supplied Ubuntu log is conclusive: `res_rtp_asterisk.so` cannot resolve `ast_sockaddr_to_pj_sockaddr`; both module queries return zero modules. The validator correctly fails. Asterisk 18.10 [res_pjproject source](https://raw.githubusercontent.com/asterisk/asterisk/18.10.0/res/res_pjproject.c) exports that symbol globally and requires `res_sorcery_config`; [res_rtp_asterisk source](https://raw.githubusercontent.com/asterisk/asterisk/18.10.0/res/res_rtp_asterisk.c) declares the PJPROJECT dependency when compiled with it.

Both private generators now explicitly preload `res_sorcery_config.so`, then `res_pjproject.so`, before loading `res_rtp_asterisk.so`. Autoload remains disabled. Private pjproject/sorcery configuration is explicit; existing private RTP ranges remain 24000–24099 / 24100–24199. No production module operation is used.

The repair tool inspects the actual multiarch modules using `nm -D` and `ldd`, checks readability, hashes, shared-library resolution, strong Asterisk API imports against core/allowlist/shared-library exports, and the exact PJPROJECT symbol. This is a static check, not proof of initialization. The strict private CLI validator still requires every allowlisted module Running and both dialplans parsed. Its failure report now retains role, stage and individual module results. Static inspection requires the existing `nm`/`ldd` executables; absence fails closed, without automatic installation.

## Publish the reviewed implementation

From the development checkout, review the diff and commit these files; do not include recordings, credentials or scratch logs:

```powershell
git diff --check
git add scripts/check_sip_lab.py scripts/prepare_sip_lab.py scripts/repair_private_sip_modules.py scripts/synthetic_sip_acceptance.py telephony/module_symbols.py telephony/synthetic_sip.py telephony/caller_guard.py telephony/sip_lab.py tests/test_synthetic_sip.py tests/test_sip_lab.py deploy/sip-lab/README.md deploy/sip-lab/runtime-fix.md deploy/sip-lab/runtime-validation.json
git commit -m "Fix private RTP dependency loading and add loopback SIP acceptance"
git rev-parse HEAD
# After review, publish the current branch:
git push origin HEAD
```

## Update the existing private lab (authorized Ubuntu operator)

Use the reviewed commit printed above as NEW_COMMIT. Keep the original failed reports. All new reports use fresh timestamped names. These commands assume the existing private unit names from the lab runbook; inspect their ExecStart first and stop if they do not point to the private root below.

```bash
set -euo pipefail
cd /opt/medicare-lab/voicebot
old_commit=$(git rev-parse HEAD)
printf '%s\n' "$old_commit"
test -z "$(git status --porcelain)"
NEW_COMMIT=REPLACE_WITH_REVIEWED_COMMIT
git fetch origin
git merge --ff-only "$NEW_COMMIT"
lab_root=/var/lib/lisa-sip-lab/private-20261203T163934Z
stamp=$(date -u +%Y%m%dT%H%M%S%NZ)
sudo systemctl show lisa-sip-pbx-bot.service lisa-sip-pbx-return.service -p ExecStart
sudo -u lisa-sip-lab .venv/bin/python scripts/sip_lab_control.py health
```

Require zero calls, active sessions and capacity reservations, `ami_ready=true`, and no reconciliation hold before stopping anything. Preserve suppression/state and any hold; do not clear it to pass a test.

```bash
sudo -u lisa-sip-lab .venv/bin/python scripts/repair_private_sip_modules.py \
  --root "$lab_root" --output "$lab_root/module-preflight-$stamp.json"
# Proceed only on PASS_STATIC_SYMBOL_PREFLIGHT.
sudo systemctl stop lisa-sip-lab.service
sudo systemctl stop lisa-sip-pbx-bot.service lisa-sip-pbx-return.service
sudo -u lisa-sip-lab .venv/bin/python scripts/repair_private_sip_modules.py \
  --root "$lab_root" --apply --output "$lab_root/module-repair-$stamp.json"
sudo systemctl start lisa-sip-pbx-bot.service lisa-sip-pbx-return.service
sudo -u lisa-sip-lab .venv/bin/python scripts/check_sip_lab.py \
  --root "$lab_root" --output "$lab_root/startup-review-$stamp.json"
# Only after PASS_PRIVATE_STARTUP_ONLY:
sudo systemctl start lisa-sip-lab.service
sudo -u lisa-sip-lab .venv/bin/python scripts/sip_lab_control.py health
curl --fail http://127.0.0.1:8380/health
```

If transient private units have been collected after stop, recreate only those two units using the exact `systemd-run` private-PBX commands in README, with this same `lab_root`; do not run the generator again or reuse production control sockets. Inspect failures via `journalctl -u lisa-sip-pbx-bot -u lisa-sip-pbx-return --since '10 minutes ago'`. Keep logs private: SIP/admission identifiers may appear in raw PBX output. Do not upload raw credentials/traces. No production module load/reload is a recovery step.

## One executable acceptance command

No sipp, pjsua, baresip or linphone installation is needed. Python 3.12 supplies audioop and asyncio; the existing speech dependencies are reused. Caller and closer bind only UDP 127.0.0.1:15062/15063 and RTP 25062/25063. Port collisions fail before admission. Their sole SIP proxy is 127.0.0.1:15061, and only the private return PBX RTP range is accepted. SIP digest plus the existing call-bound single-use ticket remain required. No registration, external routes, REFER or AMI write commands are implemented.

Run the existing credential through systemd LoadCredential, not a command-line token. Outbound HTTPS/WSS is used only for the authorized synthetic speech providers. SIP/RTP destinations are fixed loopback in the endpoint implementation.

```bash
stamp=$(date -u +%Y%m%dT%H%M%S%NZ)
sudo systemd-run --unit="lisa-sip-acceptance-$stamp" --wait --pipe --collect \
  --uid=lisa-sip-lab --gid=lisa-sip-lab \
  -p WorkingDirectory=/opt/medicare-lab/voicebot \
  -p LoadCredential=deepgram:/etc/lisa-sip-lab/deepgram \
  -p UMask=0077 -p NoNewPrivileges=yes -p ProtectSystem=strict \
  -p "ReadWritePaths=$lab_root" -p ProtectHome=yes -p PrivateTmp=yes \
  -p RestrictAddressFamilies='AF_UNIX AF_INET AF_INET6' \
  -p LimitNOFILE=128 -p MemoryMax=1G -p TasksMax=64 \
  /opt/medicare-lab/voicebot/.venv/bin/python \
  /opt/medicare-lab/voicebot/scripts/synthetic_sip_acceptance.py \
  --root "$lab_root" --output "$lab_root/acceptance-$stamp" --authorized-synthetic
sudo -u lisa-sip-lab cat "$lab_root/acceptance-$stamp/report.json"
sudo -u lisa-sip-lab /opt/medicare-lab/voicebot/.venv/bin/python \
  /opt/medicare-lab/voicebot/scripts/sip_lab_control.py health
```

This runs greeting, refusal, optout, handoff and withdraw_ringing sequentially with fresh fictional identities. It preserves each case's caller/closer directional 8kHz WAVs, actual Nova-3 transcripts/word timestamps, SIP timeline, guard final results, owned call outcome and bridge evidence. It never substitutes fixture transcripts for provider recognition. Lisa remains Nova-3 and Emma Neural +20%; GuyNeural supplies only the fictional caller/closer phrases.

Pass criteria: strict startup; authenticated admission; response playback; refusal/DNC terminal outcome and recorded acknowledgment without continuing qualification; durable fictional suppression blocks reenrollment; explicit spoken consent before route; independently observed answered private bridge plus distinct phrases recognized in both directions; zero active calls/reservations/reconciliation hold or new gateway errors after completion. Every case must pass; any timeout, missing transcript, guard failure or ambiguous bridge fails. Inspect recordings manually for intelligibility, interruption timing and complete final sentences before human signoff. Automated ASR criteria are not human listening or actual VICIdial semantic acceptance.

For withdrawal during ringing the synthetic caller retains its own transmitted PCMU as a continuous Nova-3 feed even after AudioSocket detaches. Only recognized explicit withdrawal/refusal may invoke the authenticated call-bound negative guard; positive speech cannot grant consent. The caller sends its own BYE, canceling the pending closer leg; the delayed closer must never answer. This resolves the *synthetic caller laboratory* media gap. A real VICIdial participant does not have this endpoint: a reviewed retained-media/remote withdrawal mechanism is still required before claiming equivalent behavior there.

## Remaining external acceptance and rollback

A private Asterisk bridge is not a verified VICIdial closer connection or disposition. Actual dialer-side SIP peer/routing ownership, answered closer identity/bridge traces, enabled remote-agent mapping, disposition contract and production suppression authority remain external administrator inputs. Live VICIdial control stays disabled.

On failure stop only the acceptance runner (if still running), `lisa-sip-lab`, and the two private PBX units. Preserve reports, WAVs, suppression database and reconciliation marker. The apply report identifies a fresh `module-backup-*` directory. To restore private files while both private PBXs are stopped:

```bash
# Set backup to the exact backup_directory reported by module-repair JSON.
backup="$lab_root/REPLACE_WITH_REPORTED_MODULE_BACKUP_DIRECTORY"
for role in bot return; do
  for name in modules.conf pjproject.conf sorcery.conf; do
    if sudo test -f "$backup/$role-$name"; then
      sudo install -o lisa-sip-lab -g lisa-sip-lab -m 600 \
        "$backup/$role-$name" "$lab_root/$role/$name"
    fi
  done
done
# Restore the previously recorded source revision only with a clean checkout.
test -z "$(git status --porcelain)"
git switch --detach "$old_commit"
```

Previously absent pjproject/sorcery files can remain inert under the old modules allowlist. The old RTP defect is expected to recur if its old allowlist is restored: leave the private lab stopped rather than relaxing validation. No production rollback or service restart is required. Existing 8380, 9024, 9021–9023 and production Asterisk remain untouched.
