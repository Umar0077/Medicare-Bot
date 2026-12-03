# Consolidated terminal playback correction and isolated acceptance

Baseline: 37562b9. Native evidence: run 20261203T185334637623Z and a second refusal reproduction. Greeting and infrastructure are already accepted; this procedure excludes greeting.

## Findings

The native refusal final was "No. Thank you." while the caller was still finishing the sentence. Outcome became NOT_INTERESTED, but neither bot_text nor the received recording contained an acknowledgment. No endpoint or playback error was reported. This is consistent with cancellation before the first TTS header, rather than a successfully completed acknowledgment becoming inaudible.

Two defects were reproduced locally before correction:

1. The neural microphone's pre-playback continuation branch cancelled synthesis even when a priority stop was already pending. A controlled residual-speech test cancelled the refusal and opt-out acknowledgment before any terminal audio was sent. A cancelled synthesis returned false, and the telephone core ended without claiming terminal delivery; that path correctly reported no transport error but lost the acknowledgment.
2. InternalIntegration.withdraw and SimulationTransport.submit_transcript both advanced playout generation. After completed introduction generation 1, the integrated stop path advanced to 3 instead of 2. The engine's next acknowledgment generation could then be rejected as stale. Cancellation now targets the generation captured before withdrawal, so an integration hook cannot increment it twice.

The native run did not retain a cancellation trace, so the historical relative contribution of these defects cannot be proved from that report. Both are confirmed by failing local regression tests, not inferred password, SIP or infrastructure changes.

During the same review, a refusal-to-DNC upgrade exposed a cancellation/shutdown race. A newer explicit stop now owns the acknowledgment, and parent task cancellation is propagated while cancelling speech. Partial TTS failures and superseded telephone generations return incomplete delivery rather than a successful header being mistaken for completed playout.

## Implemented scope

- `voicebot/session.py`: protect the terminal acknowledgment from residual neural speech cancellation; retain ordinary interruption behavior; handle newer stop revisions; propagate parent cancellation; require actual completed telephone playback; emit telephone-only prepared/completed/not_completed terminal diagnostics.
- `telephony/session.py`: invalidate the previous generation once across the integrated withdrawal hook.
- `telephony/sip_lab.py`: retain bounded terminal-response phase/generation/signal evidence in each private call report.
- `scripts/synthetic_sip_acceptance.py`: collect subsequent independent scenarios after a recording-only semantic failure, with explicit safe-continuation checks and consolidated results.
- `tests/test_sip_terminal_playback.py`: terminal ordering, refusal, DNC, withdrawal, duplicate finals, upgrade, synthesis failure and caller disconnect tests.
- `tests/test_sip_independent_scenarios.py`: safe/unsafe continuation checks and actual runner-loop tests with fictional endpoints.
- This runbook.

No timeout was increased. No additional farewell, retry or forced playback was introduced. Caller disconnect cancels synthesis/playback without waiting for acknowledgment completion. Immediate refusal still blocks screening and transfer. Opt-out persists fictional suppression; no permanent production DNC promise is added. Withdrawal after media has detached for ringing retains the existing immediate caller-owned cancellation path; it does not reopen media to force an acknowledgment.

No voice, provider, campaign wording, SIP route, admission credential or production configuration was changed.

## Verification

78 focused Python tests pass across terminal playback (8), scenario collection (11), telephone semantics (11), internal integration (13), lifecycle (17), private SIP laboratory (12), and browser transport parity (6). Six JavaScript suites pass. `git diff --check` passes.

Before fixes, integrated terminal tests failed the generation assertion (3 instead of 2). After fixing that independently, residual-speech refusal and opt-out tests still failed because synthesis was cancelled. Both paths now pass. Tests verify terminal PCM dispatched and completed before the AudioSocket termination frame, plus caller disconnect before and during acknowledgment without completion claims. The additional DNC-upgrade and partial-TTS-failure tests pass.

The runner-loop test deliberately produces a missing refusal acknowledgment, then successfully executes the next fictional opt-out case while retaining overall FAIL. Separate tests prove unresolved ownership halts the remaining case, and an observer failure after the final otherwise-passing case still returns FAIL. Printed FAIL values in these test logs are deliberate fixture outcomes, not failed unittest assertions.

These tests use loopback AudioSocket, controlled VAD, fixture audio, scripted recognition and simulated AMI. They do not prove native audio semantics. Matching native Ubuntu/Asterisk speech execution was not available here. Native refusal, opt-out, handoff and ringing-withdrawal results after this patch remain unverified. Existing tests retain explicit-consent, answered/shared-bridge and bidirectional phrase requirements; no actual VICIdial connection is claimed.

## Single update and retest

Review/publish this package once from development:

```powershell
git diff --check
git add voicebot/session.py telephony/session.py telephony/sip_lab.py scripts/synthetic_sip_acceptance.py tests/test_sip_terminal_playback.py tests/test_sip_independent_scenarios.py deploy/sip-lab/terminal-acceptance.md
git commit -m "Fix terminal acknowledgment cancellation and collect safe independent SIP cases"
git push origin HEAD
git rev-parse HEAD
```

No commit, push, server connection or deployment is performed automatically. On Ubuntu, use the reviewed revision. Existing private services must be stopped; the runner enforces that requirement.

```bash
set -euo pipefail
cd /opt/medicare-lab/voicebot
test -z "$(git status --porcelain)"
old_commit=$(git rev-parse HEAD)
NEW_COMMIT=REPLACE_WITH_REVIEWED_REVISION
git fetch origin
git merge --ff-only "$NEW_COMMIT"
acceptance_status=0
sudo .venv/bin/python scripts/run_sip_lab_acceptance.py \
  --root /var/lib/lisa-sip-lab/private-20261203T163934Z \
  --execute --authorized-synthetic --retest-existing \
  --scenarios refusal optout handoff withdraw_ringing || acceptance_status=$?
printf 'Isolated acceptance exit status: %s\n' "$acceptance_status"
```

No installation, config repair or greeting rerun. Existing native readiness barriers remain enforced. The runner starts/stops only its isolated owned services and records protected production/browser/gateway service PIDs and restart counters. Fresh timestamped reports preserve previous evidence and fictional suppression state.

Inspect the printed fresh comprehensive directory:

- `acceptance/report.json`: every executed scenario, failed_scenarios, not_run and any stop_conditions.
- Per-case `report.json`: semantic_checks, failed_semantic_checks, continuation_allowed, final_cleanup, received/sent ASR, and `call.terminal_response` phase/generation evidence.
- Directional WAVs: actual terminal acknowledgment and closer phrase evidence. Generated text and PCM energy alone do not pass semantics.
- `cycle.json`: protected service health and final owned-service cleanup.

Refusal must record acknowledgment, NOT_INTERESTED, no screening continuation and no closer. Opt-out must record acknowledgment, DO_NOT_CALL, suppression persistence and rejected fictional re-enrollment. Handoff must retain explicit consent, observed answer/shared private bridge, closer ACK and both received verification phrases. Ringing withdrawal must stop before closer answer with suppression and cleanup.

A recording-only semantic failure remains FAIL but permits a new independent scenario only after terminal caller observation, closed media, zero calls/admissions/sessions/pending enrollments/capacity, unchanged gateway errors, no reconciliation hold, and ready gateway/AMI. Failure of safety semantics (wrong outcome, continued screening, unauthorized connection or unsupported DNC claim), endpoint/guard failure, cleanup error, missing evidence or uncertain ownership stops immediately. No partial run is labeled overall PASS. Aggregate FAIL remains nonzero even if later cases pass.

## Rollback

Let owned-service cleanup finish. Preserve all reports, credentials, reconciliation evidence and suppression database. With the isolated services stopped and the checkout clean:

```bash
cd /opt/medicare-lab/voicebot
test -z "$(git status --porcelain)"
git switch --detach "$old_commit"
```

No configuration rollback or production restart is required. Do not clear reconciliation holds merely to continue tests. Private laboratory success remains distinct from actual VICIdial reception or closer connection.
