# Isolated greeting 403 investigation — baseline 865ab77

## Evidence and limits

The administrator reports native startup, all 17 modules, codec translation, dialplans and protected services passing. Greeting fails with `caller_invite_rejected_403`, no RTP and clean resource release. The original journals remain only on Ubuntu; no journal attachments or SIP transaction capture were available locally. The existing report did not record the challenge/response sequence. Therefore the exact historical rejection cause and originating hop are **not established**. A wrong password is not a finding.

Asterisk 18.10 [chan_sip.c](https://raw.githubusercontent.com/asterisk/asterisk/18.10.0/channels/chan_sip.c) checks static peers by source IP/port, and authenticates against the peer name. The harness caller binds 127.0.0.1:15062, uses LAB_PARTICIPANT and the shared private sip.secret; the generated return peer has the matching name/port and lab-call context. Chan_sip's server-side check uses legacy MD5 without qop. An independent local wire test now verifies that formula against the actual emitted client Authorization header. Existing qop support remains unchanged.

403 is also used for peer/ACL/transport and destination rejection. The generic chan_sip authentication failure is emitted at NOTICE; the generated private logger includes warning/error only. Consequently the reported empty journal filters do not prove authentication succeeded or failed. No authentication, peer or logger configuration was changed.

Confirmed diagnostic defect: the old `(unable|failed|error).*?load` expression can count an ERROR followed by the source filename `loader.c` as a load failure. The new classifier distinguishes explicit module-load failures, configuration-file failures, undefined symbols and unclassified warnings/errors. It reports severity, source/line, journal line number and category without message text. Unknown errors remain visible and require review. This demonstrates a possible false positive; only collection of the actual historical journal can establish what produced that particular count.

## Implemented harness corrections

- Match the response Via branch as well as Call-ID/CSeq before processing a challenge or rejection; unrelated transactions cannot cause a false rejection.
- Bounded SIP evidence: initial/authenticated INVITEs, numeric status/CSeq, retransmits, challenge algorithm/qop/stale flags, and rejection before/after digest retry. No password, nonce, digest response, Call-ID, From tag, admission ticket or raw header is retained.
- The 403 report explicitly leaves originating-hop and exact-cause unverified. Receipt from port 15061 does not prove that the rejection originated there rather than being propagated.
- Read-only `sip show peer` snapshots from the four expected private peers, before admission, export only comparison booleans for name, context, address/port, UDP and credential-presence markers. Raw CLI output is not exported. These are diagnostics, not authentication-success claims.
- Greeting-only retest support and `--retest-existing`: strict preflight and native startup barriers remain, but no configuration repair/rewrite occurs.
- Separate historical journal collector. No SIP debug, logger change, module operation, authentication bypass or production command is used.

## One update and retest procedure

Review and commit the seven changed files in the development checkout, then publish once:

```powershell
git diff --check
git add telephony/synthetic_sip.py telephony/sip_diagnostics.py scripts/synthetic_sip_acceptance.py scripts/run_sip_lab_acceptance.py scripts/collect_sip_rejection_evidence.py tests/test_sip_rejection_diagnostics.py deploy/sip-lab/greeting-403-retest.md
git commit -m "Add sanitized SIP rejection evidence and correct load diagnostics"
git push origin HEAD
git rev-parse HEAD
```

On Ubuntu, set NEW_COMMIT to that reviewed revision. Require the private lab services stopped; the runner checks this. Existing production services stay active.

```bash
set -euo pipefail
cd /opt/medicare-lab/voicebot
test -z "$(git status --porcelain)"
old_commit=$(git rev-parse HEAD)
NEW_COMMIT=REPLACE_WITH_REVIEWED_COMMIT
git fetch origin
git merge --ff-only "$NEW_COMMIT"
sudo .venv/bin/python scripts/run_sip_lab_acceptance.py \
  --root /var/lib/lisa-sip-lab/private-20261203T163934Z \
  --execute --authorized-synthetic --retest-existing --scenarios greeting
```

This uses only the existing fictional caller/closer, unchanged providers, loopback peers and authenticated admission. It stops the owned private instances/gateway after success or failure and checks protected service PIDs/restarts/browser health. The normal default scenario list is unchanged. No additional installation or dependency development is required.

Inspect the fresh `comprehensive-<stamp>` directory printed by the runner:

- `acceptance/report.json`: `private_peer_evidence` and greeting evidence;
- `acceptance/greeting/report.json`: `caller_sip_evidence`, `caller_rejection`, existing failure stage and final cleanup;
- `cycle.json`: corrected `private_log_categories`, source/category findings and protected-service snapshots.

If 403 repeats, do not change secrets or relax peer matching. `before_digest_challenge` vs `after_digest_retry` narrows the observed client stage; it is not proof of a password error. Compare runtime peer booleans and preserve the evidence. Without server-side transaction/decision evidence, downstream versus local rejection remains unresolved.

## One read-only command for the historical evidence

After updating the source, this collects the two exact historical private journals plus a safe summary of the acceptance report. It starts no service, issues no SIP request and prints no credential contents:

```bash
sudo /opt/medicare-lab/voicebot/.venv/bin/python \
  /opt/medicare-lab/voicebot/scripts/collect_sip_rejection_evidence.py \
  --root /var/lib/lisa-sip-lab/private-20261203T163934Z \
  --stamp 20261203T180359036711Z
```

Absent transactions and suppressed NOTICE messages cannot be reconstructed after the fact. Do not export raw SIP authentication packets or enable production debug to fill that gap.

Rollback: let the runner stop its private processes, retain all evidence/suppression state, require a clean checkout, then `git switch --detach "$old_commit"`. This retest changes no service or private configuration files, so there is no configuration rollback. Actual VICIdial reception and caller-to-closer connection remain unverified.
