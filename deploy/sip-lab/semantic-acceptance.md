# Focused Lisa semantic acceptance — d3efe59 correction

## Confirmed findings and corrections

Administrator evidence, run `20261203T183147607485Z`:

- Caller ASR: "Hello, Lisa. Can you tell me why you are calling?"
- Received ASR: "I'm here to ask a couple of Medicare related questions. There's no obligation if that's okay with you."
- SIP 200, admission successful, 243 received RTP packets, clean media/session cleanup, no gateway errors or reconciliation hold.
- The exact old failing assertion is `'call' in text` (false); `'medicare' in text` is true. The null conversation outcome and `handoff=not_requested` are normal for this greeting followed by caller hangup, not the failed assertion.
- Independently, automated identity disclosure was absent. The purpose-question handler set `introduction_delivered=True` before composing the first reply, suppressing the identity prefix.

The handler now marks introduction after composing the reply. The first purpose reply identifies Lisa, her automated role and configured company, and answers the actual question. Bot-first replies do not repeat the identity. Selling/scam first-turn variants retain disclosure. No voice, rate, provider, microphone or transport changes.

Expected generated response (local engine output, NOT a new native recording):

> I'm Lisa, an automated assistant with Low Insurance Cost Medicare. I'm calling to ask a couple of Medicare-related questions—there's no obligation—if that's okay with you.

A second deterministic harness blocker was reproduced: the existing consent sentence "Yes, I would like to speak with a representative" was classified as a new human-agent request and caused another consent question. A narrowly matched affirmative answer now enters the existing consent handler ONLY at TRANSFER_CONSENT. That handler still independently checks qualified screening and DNC. Earlier requests, missing screening, questions, uncertainty, conditional/mixed answers, refusals and withdrawals cannot use this new path to transfer. General affirmative parsing and campaign behavior are unchanged.

The acceptance runner now saves `semantic_checks` and `failed_semantic_checks`. Greeting retains both existing checks and adds recorded automated disclosure. It cannot substitute the engine's text for missing received ASR. Private handoff requires both recorded verification phrases, verified private bridge and TRANSFER_READY outcome; an acknowledgment is insufficient. Stop/withdrawal checks retain terminal outcome and suppression requirements.

## Local regression evidence

86 targeted Python tests PASS:

| Suite | Tests |
|---|---:|
| test_sip_greeting_semantics | 12 |
| test_sip_lab | 12 |
| test_telephone_semantics | 11 |
| test_conversation | 9 |
| test_phase6_conversational_and_latency | 6 |
| test_session_transport_parity | 6 |
| test_internal_vicidial_integration | 13 |
| test_telephony_lifecycle | 17 |

All six JavaScript suites PASS (mocked browser/DOM/audio/device tests). `git diff --check` PASS. These are focused regressions, not a claim that the entire historical Python suite was rerun.

The new orchestration test uses explicitly injected synthetic transcripts, fixture TTS and simulated AMI over local AudioSocket. It verifies no route before consent, then requires answer and matching bridge evidence. This is NOT acoustic, native SIP or deployed VICIdial evidence. The supplied native recording is the before measurement; after-change native recordings and all five native scenario results remain pending administrator execution. No server or production service was accessed or restarted locally.

## One publish/update/acceptance procedure

Development checkout, after review:

```powershell
git diff --check
git add voicebot/state_machine.py voicebot/response_generator.py voicebot/nlu.py scripts/synthetic_sip_acceptance.py tests/test_sip_greeting_semantics.py tests/test_sip_lab.py deploy/sip-lab/semantic-acceptance.md
git commit -m "Fix first-turn Lisa disclosure and explicit consent response"
git push origin HEAD
git rev-parse HEAD
```

No push is performed automatically. Use the printed reviewed revision below. Existing private services must be stopped; the runner checks this. Production Asterisk, browser 8380 and gateway 9024 remain running.

```bash
set -euo pipefail
cd /opt/medicare-lab/voicebot
test -z "$(git status --porcelain)"
old_commit=$(git rev-parse HEAD)
NEW_COMMIT=REPLACE_WITH_REVIEWED_REVISION
git fetch origin
git merge --ff-only "$NEW_COMMIT"
sudo .venv/bin/python scripts/run_sip_lab_acceptance.py \
  --root /var/lib/lisa-sip-lab/private-20261203T163934Z \
  --execute --authorized-synthetic --retest-existing \
  --scenarios greeting refusal optout handoff withdraw_ringing
```

This reuses existing private files and startup barriers, skips configuration repair, and runs the five requested speech scenarios once. There is no dependency installation or authentication/routing change. Existing Nova-3 and Emma Neural +20% render the actual conversation; fictional caller speech uses the existing fixture voice. The runner writes a fresh comprehensive timestamp directory and preserves earlier recordings.

Inspect the printed `cycle.json`, `acceptance/report.json` and per-scenario `report.json` and WAVs:

- Greeting: all three named recorded-ASR checks true, audible identity and purpose, no unsolicited transfer.
- Refusal: acknowledgment, NOT_INTERESTED, no closer connection, terminal cleanup.
- Opt-out: acknowledgment without unsupported permanent-DNC claims, DO_NOT_CALL, durable fictional suppression and rejected re-enrollment, no closer connection.
- Handoff: explicit consent after screening, TRANSFER_READY, observed answer and shared private bridge, closer ACK, caller hears "violet seven" and closer hears "copper nine" in the directional recordings.
- Withdrawal during ringing: real synthetic speech reaches the retained guard, cancellation before closer answer, durable fictional suppression and cleanup.
- Every case: no leaked calls, admissions, active sessions, capacity or pending enrollments; no reconciliation hold, no added gateway errors; protected PIDs/restart counters unchanged.

The existing runner stops on the first failed scenario and always cleans up its owned processes. Do not rerun failed stages blindly or weaken criteria. Use the named failed checks, received/sent ASR, bot_text and directional WAVs to distinguish behavior, recognition and audio-delivery failures. A missing disclosure in recorded ASR must remain a failure even if generated text contains it. A private bridge is not a deployed VICIdial closer connection.

## Rollback

Allow the runner's finally cleanup to finish; if interrupted, inspect and stop only its timestamped private units and the isolated lisa-sip-lab service. Do not touch production Asterisk or browser/gateway services. Preserve all reports, credentials and suppression state. With a clean checkout:

```bash
cd /opt/medicare-lab/voicebot
test -z "$(git status --porcelain)"
git switch --detach "$old_commit"
```

This update changes no private configuration, so no configuration restoration is needed. Do not restart unrelated services. Actual VICIdial reception and closer connection remain outside the private acceptance claim.
