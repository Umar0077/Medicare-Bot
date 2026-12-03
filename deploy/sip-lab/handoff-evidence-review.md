# Diagnostic-only handoff review — baseline 3da0d92

Historical run: 20261203T191032562092Z. No new call should be initiated until the existing recorded dialogue is reviewed.

## Confirmed defect and scope

The runner previously assigned `case.call` only after closer ringing and subsequent call cleanup succeeded. The closer timeout bypassed that assignment, and failed protocol scenarios also bypassed recorded-ASR verification. Consequently clean resource release did not preserve the conversation outcome, bot_text, terminal playback or route decision. The retained caller recognizer cannot establish the engine's consent decision.

The handoff failure's original layer remains UNVERIFIED. No conversation, consent, screening, transfer authorization, authentication, voice or production routing behavior is changed by this package. The route checks and their 30-second limit are unchanged; their failures are now named. The closer wait retains its existing 10-second maximum and reports an already-observed terminal failure rather than waiting out an uninformative timeout.

Implemented diagnostics:

- Retain the final report after cleanup using the original admission ticket, including on exceptions. Never substitute another call's/latest report.
- Save last owned status during polling so a nonterminal or missing final report is explicit.
- Preserve bounded route-denial reasons, return-permit issuance and terminal playback phases.
- Record closer INVITE/authentication stages without headers, passwords, nonce or digest values.
- Distinguish engine-not-transfer-ready, route denial, caller termination before ringing, and ringing deadline expiry.
- Review historical JSON and WAVs without starting listeners, services, calls or changing historical reports.

New diagnostics cannot reconstruct lifecycle events that were never retained in the historical JSON. Existing recordings remain the next available evidence.

## Exact changed files

1. scripts/synthetic_sip_acceptance.py
2. scripts/review_sip_handoff.py (new)
3. telephony/sip_lab.py
4. telephony/synthetic_sip.py
5. tests/test_sip_handoff_evidence.py (new)
6. tests/test_sip_lab.py
7. tests/test_synthetic_sip.py
8. tests/test_sip_independent_scenarios.py
9. deploy/sip-lab/handoff-evidence-review.md (this file)

## Focused verification

37 tests PASS: handoff evidence (6), private SIP lab (13), synthetic endpoints (6), independent scenario runner (12). Tests exercise failed-handoff report retention through the actual runner exception/finally path, owned-ticket lookup, denied route diagnostics, authenticated closer challenge/response, caller/closer media exchange with an emulated proxy, withdrawal during ringing, and fail-closed continuation. Printed FAIL results in runner fixture output are deliberately expected test cases; unittest reports OK.

`git diff --check` PASS. Reviewer `--help` invocation PASS. These tests use local mocks/loopback fixtures; no new native Ubuntu/Asterisk execution or historical ASR transcription was performed here. No native handoff fix or VICIdial connection success is claimed.

## Publish once from Windows

```powershell
Set-Location 'C:\Users\aliah\OneDrive\Desktop\FE Bot\voicebot-master'
git diff --check
git add scripts/synthetic_sip_acceptance.py scripts/review_sip_handoff.py telephony/sip_lab.py telephony/synthetic_sip.py tests/test_sip_handoff_evidence.py tests/test_sip_lab.py tests/test_synthetic_sip.py tests/test_sip_independent_scenarios.py deploy/sip-lab/handoff-evidence-review.md
git commit -m "Retain failed handoff evidence and add existing-recording reviewer"
git push origin HEAD
git rev-parse HEAD
```

No commit or push was performed automatically.

## Update Ubuntu source only

Use the printed reviewed revision. Do not restart any service or run the acceptance harness yet.

```bash
set -euo pipefail
cd /opt/medicare-lab/voicebot
test -z "$(git status --porcelain)"
old_commit=$(git rev-parse HEAD)
NEW_COMMIT=REPLACE_WITH_REVIEWED_REVISION
git fetch origin
git merge --ff-only "$NEW_COMMIT"
```

## One read-only reviewer command

```bash
sudo /opt/medicare-lab/voicebot/.venv/bin/python -B \
  /opt/medicare-lab/voicebot/scripts/review_sip_handoff.py \
  --root /var/lib/lisa-sip-lab/private-20261203T163934Z \
  --stamp 20261203T191032562092Z \
  --transcribe-existing-synthetic
```

This reads only the selected historical report and caller-received.wav, caller-sent.wav and closer-received.wav for handoff/withdraw_ringing. It prints selected lifecycle fields, WAV durations/checksums and real Nova-3 transcripts with word timestamps. It sends these existing authorized synthetic recordings to Deepgram using the protected `/etc/lisa-sip-lab/deepgram` key; it makes no SIP/dialer request, starts no service and does not write reports. `-B` prevents Python bytecode writes. The credential must remain root-owned and inaccessible to group/others; its contents are never printed. Do not copy credentials into command arguments or relax permissions.

Omit `--transcribe-existing-synthetic` for purely local metadata inspection, with no provider request. No semantic verdict is emitted when ASR is missing or fails. Share the reviewer JSON, not raw credentials or SIP authentication headers.

Interpretation:

- Bot dialogue missing the expected screening/consent question or replying with clarification: investigate engine-observed speech and state, not the retained monitor's positive result.
- Recorded transfer announcement plus completed terminal phase: investigate route decision and closer authentication; that announcement still is not proof of connected transfer.
- Missing historical call/route fields remain explicitly absent; they must not be inferred from clean cleanup or a caller's yes.
- An empty closer recording alone cannot distinguish no INVITE from a rejected challenge. Future bounded closer-stage diagnostics distinguish these without weakening authentication.

Only after reviewing this output should a confirmed correction and handoff/withdrawal retest be authorized. No greeting/refusal/opt-out or infrastructure rerun is needed for this diagnostic step.

## Rollback

This source-only diagnostic update changes no service configuration. Preserve historical recordings/reports and suppression state. With a clean checkout, `git switch --detach "$old_commit"` restores the prior source. Do not restart production Asterisk, the browser, or existing telephone gateway.
