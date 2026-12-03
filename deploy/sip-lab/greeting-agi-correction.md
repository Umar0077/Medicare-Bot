# Focused greeting correction — 6601abc follow-up

The reported 401/authenticated INVITE/100/403 and successful peer comparisons do not establish the historical rejection origin. Asterisk 18.10 emits the normal new-call 100 Trying after authentication; this narrows investigation beyond the initial caller digest. It does not prove downstream authentication or admission succeeded. No passwords, digest algorithm, ACLs, peer identities or routes were changed.

Confirmed code defect: the AGI environment parser stripped `agi_accountcode: ` then split on `: `, raising before admission. Asterisk 18.10 res_agi.c emits this valid empty field. The parser now partitions at the first colon, accepts empty values, rejects duplicate/malformed/truncated/oversized environments, and preserves deny-first admission. Fixed stage markers contain no identity, ticket or credentials. This is reproduced locally; its role in the historical 403 remains unverified.

The missing stasis.conf is a separate confirmed template omission. Both private generators now provide a threadpool section using Asterisk defaults. No evidence links this warning to SIP 403. Private logger NOTICE is enabled to expose native auth decisions; sanitized reports export only numeric INVITE auth failure codes, keyed by private PBX unit. No SIP packet debug is enabled. The repair accepts only the known previous logger template or the new exact template; custom content remains blocked.

## Update and one greeting retest

Commit/review the changed files in this package and publish using the normal repository process. No push or deployment was performed by this task. On Ubuntu replace REVIEWED_REVISION with the published commit:

```bash
set -euo pipefail
cd /opt/medicare-lab/voicebot
test -z "$(git status --porcelain)"
old_commit=$(git rev-parse HEAD)
git fetch origin
git merge --ff-only REVIEWED_REVISION
sudo .venv/bin/python scripts/run_sip_lab_acceptance.py \
  --root /var/lib/lisa-sip-lab/private-20261203T163934Z \
  --execute --authorized-synthetic --scenarios greeting
```

Do not use --retest-existing for this first run: the existing bounded repair must add stasis.conf and update only the approved private logger template. It also validates the existing module files; no dependency installation or new module development is involved. All three private services must already be stopped. The runner creates a fresh comprehensive timestamp directory, preserves older reports, stops owned private processes in finally, and checks protected services. Do not restart production or the existing browser/9024 gateway.

Inspect cycle.json private_log_categories per bot/return: invite_auth_failure_codes identify which instance reports an auth rejection; agi_stages/agi_denied identify the admission stage if Asterisk forwards child stderr. Absence of a marker is not evidence of success. Inspect acceptance/report.json for greeting result, RTP, transcript and cleanup. If 403 persists with no explanatory native evidence, stop and retain the new report; do not guess a password fix. Native success requires accepted admission, bidirectional speech, semantic greeting verification, zero leaked resources and unchanged protected PIDs/restarts. Private success is not VICIdial success.

## Rollback

After automatic private cleanup, retain reports and suppression state. Use repair.json backup_directory to locate the runner-created module-backup directory. With private services stopped, restore bot-logger.conf and return-logger.conf from that backup to the corresponding role/logger.conf, preserving owner lisa-sip-lab and mode 0600. Restore backed-up role-stasis.conf if present; otherwise remove only the newly created bot/stasis.conf and return/stasis.conf. Do not remove the lab root or suppression database. Then require a clean checkout and run `git switch --detach "$old_commit"`. No production service restart is required.

## Local verification

Focused Python tests cover empty native fields reaching authenticated claim, denied claims, bounded malformed environments, sanitized auth/stasis/AGI evidence, existing SIP transactions and lifecycle safeguards. These are unit/loopback-emulated tests. Matching native Ubuntu/Asterisk execution was not available here and has not been claimed.
