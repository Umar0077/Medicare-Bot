# Private SIP handoff after the transfer announcement

Source baseline: `dac2ca7`. Historical native recording: `20261203T191032562092Z`. Review date: 2026-12-04.

## Evidence and correction

The administrator's Nova-3 review confirms the screening, consent question, affirmative response and transfer-ready announcement. It does not reconstruct the missing historical engine outcome, return permit or AMI events. The historical native failure's exact ordering remains unverified.

The local regression reproduced a specific post-announcement defect using the unchanged shared engine, scripted transcripts and synthetic PCM playback:

1. The terminal transfer generation completes playout. The engine emits TRANSFER_READY; explicit consent creates a pending handoff.
2. The private adapter sends AudioSocket END so the PBX can run its independent AGI route gate.
3. Peer EOF arrives before local close finishes. Previously every EOF changed PENDING to UNKNOWN.
4. The strict gate consequently returns DENY (`handoff_not_pending`). No closer request is authorized.

Before the correction the regression failed with `{'route': 'DENY'} != {'route': '25003'}`. Afterward it passes both with a controlled EOF at END drain and a real loopback TCP peer closing at that point. These are local transport tests with synthetic providers and simulated AMI, not native Asterisk or real VICIdial evidence.

Only the private SIP adapter opts into planned media detachment. It requires the current completed TRANSFER generation, drained playout, a live independent observer, an answered owned caller and an already accepted pending consent attempt. The lifecycle binds the marker to the attempt and consent revision, under its lock. A matching EOF records `media_detached` and preserves PENDING; it never grants consent, creates an attempt or verifies a connection. Unknown outcomes are not promoted back to pending.

Unexpected EOF, stale/incomplete playback, media write failure, elapsed handoff deadline, caller hangup, observation gap and withdrawal still block return. Caller hangup now also remains terminal if a late EOF follows it; that late EOF previously could move ENDING back to UNKNOWN. The return gate explicitly checks terminal caller ownership as well. Withdrawal through the retained guard still persists fictional DNC and cancels the pending attempt.

Concurrent adapter closes are serialized so only one END is sent. Existing bounded cleanup remains independent. Neither the 30-second handoff bound nor the 1-second END drain bound is increased. The conversation engine, speech providers/voice, browser application, gateway configuration, private dialplans and production services are unchanged.

## Retained diagnostics

Owned active status and final reports now include bounded `media_detach` entries with elapsed seconds from admission:

- `close_started`: whether the current transfer generation really completed.
- `end_frame_sent`: whether planned detachment was armed.
- `end_frame_drained`, `end_frame_failed` or `close_cancelled`.
- `peer_eof`: planned/unexpected classification and handoff before/after.
- `media_closed`.

Route decisions retain elapsed time, lifecycle state, handoff state and all denial reasons. Existing `terminal_response`, `return_issued`, closer SIP authentication evidence and independently observed bridge evidence remain available. The read-only reviewer exports the new media fields. No admission UUID, ticket, attempt UUID, channel identifier or credential is added to these diagnostic entries. END drain is not a claim of remote audibility; recordings remain necessary.

If native return still fails, review these fields together. A completed announcement with no planned detach, a planned detach followed by route denial, an issued permit with no closer INVITE, and an authenticated ringing endpoint with no verified bridge are distinct failures. Do not infer a permit from the recording or a connected handoff from a permit.

## Changed files

- `telephony/lifecycle.py`: opt-in, attempt-bound planned detach and terminal caller precedence.
- `telephony/sip_lab.py`: completion-gated detach, serialized close, terminal ownership guard and bounded media/route diagnostics.
- `scripts/review_sip_handoff.py`: read-only export of media detach evidence.
- `tests/test_telephony_lifecycle.py`: attempt/revision, timeout, unexpected EOF, failure, gap and withdrawal guards.
- `tests/test_sip_lab.py`: shared-engine regression, real loopback EOF, failed drain, stale generation, withdrawal, single END and resource cleanup.
- `tests/test_sip_handoff_evidence.py`: diagnostic export regression.
- `deploy/sip-lab/post-announcement-handoff.md`: this update/retest/rollback procedure.

## Local verification

92 focused tests and six browser transport parity tests passed (98 distinct tests across selected runs): lifecycle 25, private SIP lab 21, handoff evidence 7, internal integration 13, terminal playback 8, independent scenario collection 12, synthetic endpoints/dependency fixture checks 6, browser parity 6. Seventeen tests were added; the existing shared-dialogue test now exercises the END/EOF ordering. All resources are released in the loopback regression and gateway errors remain zero.

The initial dotted-module browser invocation could not import the existing `session_scenarios` test helper. Running the suite with unittest discovery, which supplies the tests directory as expected, passed all six tests. No application or test-helper change was made for that invocation issue.

No new native Ubuntu/Asterisk call, provider transcription, actual VICIdial reception or actual caller-to-VICIdial-closer connection was executed here. No full historical simulation matrix was rerun. Native handoff and ringing withdrawal remain pending the following focused run.

## Publish the reviewed changes once

From the Windows repository:

```powershell
Set-Location 'C:\Users\aliah\OneDrive\Desktop\FE Bot\voicebot-master'
git diff --check
if ($LASTEXITCODE -ne 0) { throw 'Diff check failed' }
git diff --stat
git add telephony/lifecycle.py telephony/sip_lab.py scripts/review_sip_handoff.py tests/test_telephony_lifecycle.py tests/test_sip_lab.py tests/test_sip_handoff_evidence.py deploy/sip-lab/post-announcement-handoff.md
if ($LASTEXITCODE -ne 0) { throw 'Staging failed' }
git commit -m "Preserve consented private handoff across planned media detach"
if ($LASTEXITCODE -ne 0) { throw 'Commit failed' }
git push origin HEAD
if ($LASTEXITCODE -ne 0) { throw 'Push failed' }
git rev-parse HEAD
```

No commit, push or deployment was performed automatically.

## One isolated Ubuntu update and retest

Use the reviewed commit printed above. Keep the existing production PBX, browser 8380 and persistent gateway 9024 running. The existing runner requires the three private lab services to be stopped; if it finds unexpected activity or a reconciliation hold, investigate rather than overriding it. Do not clear suppression state or delete historical reports.

```bash
set -euo pipefail
cd /opt/medicare-lab/voicebot
test -z "$(git status --porcelain)"
old_commit=$(git rev-parse HEAD)
printf 'Rollback revision: %s\n' "$old_commit"
NEW_COMMIT=REPLACE_WITH_REVIEWED_REVISION
git fetch origin
git merge --ff-only "$NEW_COMMIT"
git diff --check

# Selected local regressions only; no speech-provider or telephone call requests.
PYTHONPATH=tests .venv/bin/python -m unittest \
  test_telephony_lifecycle test_sip_lab test_sip_handoff_evidence \
  test_internal_vicidial_integration test_sip_terminal_playback \
  test_sip_independent_scenarios test_synthetic_sip test_session_transport_parity

# Two authorized fictional loopback scenarios, using the existing private files.
sudo .venv/bin/python scripts/run_sip_lab_acceptance.py \
  --root /var/lib/lisa-sip-lab/private-20261203T163934Z \
  --execute --authorized-synthetic --retest-existing \
  --scenarios handoff withdraw_ringing
```

This validates existing isolation/readiness, starts only owned private test processes and the private 9025 gateway, runs the selected scenarios, then stops those owned processes. It does not repair configurations, reinstall modules, rerun greeting/refusal/opt-out, restart production services or enable VICIdial control. Authorized synthetic TTS and ASR use the existing protected provider credentials. Reports go into a fresh `comprehensive-<timestamp>` directory, including on failure.

After either success or failure, use the new run timestamp from the printed cycle path (not the historical timestamp):

```bash
RUN_STAMP=REPLACE_WITH_NEW_COMPREHENSIVE_TIMESTAMP
sudo /opt/medicare-lab/voicebot/.venv/bin/python -B \
  /opt/medicare-lab/voicebot/scripts/review_sip_handoff.py \
  --root /var/lib/lisa-sip-lab/private-20261203T163934Z \
  --stamp "$RUN_STAMP"
```

That command is local and read-only. The main acceptance report already contains real recorded ASR for protocol-complete scenarios. If a failed protocol scenario needs its new recording transcribed, add `--transcribe-existing-synthetic` to the reviewer; it transcribes existing authorized synthetic audio without placing another call or rewriting the report.

## Native acceptance criteria and stop conditions

- **Handoff:** terminal TRANSFER generation completed; owned pending consent remains valid; route permits exactly once; closer INVITE authenticates and answers; independent correlated AMI answer/shared-bridge evidence verifies the private bridge; recorded caller hears “violet seven” and recorded closer hears “copper nine.” Every existing semantic assertion must pass.
- **Withdrawal while ringing:** the retained speech guard recognizes the actual synthetic stop/DNC audio, withdraws consent, persists fictional suppression, terminates the caller leg and cancels closer ringing before answer. No connected closer and no later transfer authorization.
- **Both:** zero calls, sessions, admissions, pending enrollments and capacity reservations; no gateway errors, observation gap or reconciliation hold; protected service PIDs/restarts unchanged. Reports and audio remain retained.

Unexpected EOF stays uncertain. Failed cleanup, uncertain ownership, protocol failure, observer loss or a safety assertion stops subsequent calls. Only safe independent recording-semantic failures may continue under the existing runner policy; failures are never relabeled as passes. Do not increase timeouts or force a route if a stage fails.

Even two passing cases establish only private SIP laboratory behavior. They do not establish actual VICIdial-side reception, a VICIdial closer connection or disposition synchronization.

## Rollback

The runner stops only the private units it started, in reverse order, and records cleanup/protected-health results in `cycle.json`. On failed cleanup, stop testing and reconcile the exact reported owned unit; never use a broad `pkill asterisk` or a wildcard production-service restart.

After the owned private processes have stopped and the checkout is clean, restore the recorded source revision:

```bash
cd /opt/medicare-lab/voicebot
test -z "$(git status --porcelain)"
git switch --detach "$old_commit"
```

If using a new shell, set `old_commit` to the printed rollback revision first (the starting reviewed baseline was `dac2ca7`). No service reload or configuration rollback is needed. Preserve all reports, credentials, suppression data and reconciliation evidence.
