# Internal VICIdial reception and connected handoff

Scope: Priority 1 (authorized internal caller ↔ Lisa) and Priority 2 (explicitly consenting caller ↔ isolated closer). Campaign customization is deferred. Completed conversation fixes are committed as **317b0fe**. No push, deployment, call, production configuration operation or service restart was performed.

Confirmed targets are unchanged: Ubuntu 22.04.5, Asterisk 18.10.0, VICIdial 2.14-934a build 250103-0843, 79791 ingress, 25003 closer, inventory 15051–15099, persistent loopback media 9024, Nova-3, Emma Neural +20%. Inventory is not availability. Manager authorization for internal testing is acknowledged; the isolated host, participant window, deployed handler samples and actual caller/closer traces remain unavailable.

## What exists, what this change implements, and what remains blocked

| Requirement | Implementation/evidence | Actual end-to-end status |
|---|---|---|
| Two-way Lisa audio | Existing persistent AudioSocket transport/shared engine; new optional fictional call-bound admission prevents pending or active agent/native-call collisions | Native standalone media was previously verified; **VICIdial-origin reception is not verified** |
| Ownership through handoff | New `InternalIntegration` keeps a bounded independent call lease and observation journal after media/AI cleanup | Fictional loopback and callback tests only |
| Consent/refusal/DNC | Reuses shared conversation/lifecycle safeguards; stop cancels playout before a local durable suppression write; failed writes quarantine the available fixture inventory | Production DNC authority is not connected; participant data is fictional |
| Durable lab suppression | SQLite transaction, full synchronization, parameterized queries, persistent fictional participant keys, restrictive file permissions, refusal on unavailable store | Tested close/reopen; not a production suppression service or proof of crash/power-loss durability |
| Closer connection | ACK remains pending. Ordered, attempt-correlated answer plus simultaneous caller/closer shared-bridge membership is required; gaps, wrong legs, stale attempts, caller hangup and withdrawal cannot verify handoff | Normalized **fictional** facts only; deployed AMI/conference normalization is not implemented |
| Deployed API response | New exact HTTP-status/body-hash fixture comparator; unknown/changed/truncated samples stay unknown; connection/disposition cannot be returned by an ACK matcher | No deployed samples available; no executable HTTP adapter |
| Dispositions | Independent conversation, handoff, caller termination and cleanup states; summary says `not_submitted` | No dispositions submitted; authority/mapping/reconciliation unresolved |
| Fresh semantic acceptance | Previous transcript utility and native recording runner reused | No fresh internal participant recording in this phase; previous recordings fail semantics and are not relabeled |

The optional coordinator is a local Python composition seam, **not installed into the running systemd composition root or UNIX control protocol**. Ordinary `admit` behavior is preserved. `CallIdentity` rejects real identifiers: production remote-agent numbers, caller numbers and live call IDs must not be passed into fictional records. Real identifier translation, authorization and native API request construction require the evidence below. An operator cannot enable live control with a flag in this implementation.

```mermaid
flowchart LR
  V[Isolated VICIdial caller: external verification pending] --> R[Reviewed explicit 79791 context: pending]
  R --> A[Single-use admission: existing gateway]
  A <--> G[AudioSocket 127.0.0.1:9024]
  G <--> S[Shared ConversationSession / Nova-3 / Emma]
  B[Fictional call binding and suppression] --> A
  S --> C[Explicit consent / withdrawal / terminal outcome]
  C --> M[Mocked native transfer contract]
  E[Independent correlated answer + shared-bridge observations] --> H[Handoff verifier]
  M --> H
  H --> O[Separate call / media / disposition outcomes]
  X[Isolated VICIdial closer 25003: pending] -. deployed evidence .-> E
```

The 880 Hz closer probe is not a caller-to-closer bridge test. Existing `routing-review.json` confirms production wildcard ingress for 79791 currently reaches the old bot 77777. Do not append an overriding route to the production include chain. Build the explicit 79791 route only in the administrator-confirmed isolated instance/context, without production includes, trunks or outbound dialing. Determine whether the deployed closer uses a bridge, MeetMe or ConfBridge before mapping events. Never interpret extension digits, `Up`, media EOF or API acceptance alone as connection.

## Local implementation and verification

Final local result: **71 targeted Python tests in 15.386 seconds: 70 passed, one skipped** (Linux private UNIX control socket). This includes **13 new integration/evidence tests**, the **11 conversation semantic tests**, and **six browser transport parity tests**, plus existing gateway, lifecycle, registry and playout/AMI coverage. All **six JavaScript suites passed** (mock browser/device/audio clocks). `git diff --check` passed. The prior full regression baseline remains 342 passes/one skip; the historical full simulation matrices were not rerun in this phase. These targeted checks use fictional STT callbacks and tone TTS, not fresh real-provider semantic acceptance.

The actual repository evidence manifest was examined and the offline review returned **BLOCKED_MISSING_EVIDENCE**, as expected. Public documentation retrieval was unavailable in this session and was not substituted for missing build-matched source evidence. The existing five requested repository documents were reviewed; none contains the missing deployed wire samples or actual connected-closer trace.

Changed files in this phase:

- `telephony/internal_gateway.py`: optional validated fictional identity binding, collision checks, expiry/revoke/shutdown cleanup; existing protocol/default provider composition unchanged.
- `telephony/lifecycle.py`: when explicitly attached to the independent controller, pending handoff remains observable as unknown after media EOF; actual caller hangup still ends it. Existing default EOF behavior is preserved.
- `telephony/internal_integration.py`: bounded call leases, separately owned journal, fictional inventory availability, durable lab suppression, evidence-based connection verification and unknown-outcome quarantine.
- `telephony/contract_evidence.py`: offline manifest gap report and exact sample comparator; no network functions.
- `tests/test_internal_vicidial_integration.py`: targeted reception, ownership, handoff, withdrawal, suppression and contract tests.
- `docs/internal-vicidial-evidence-review.json`: report from the actual existing evidence manifest, **BLOCKED_MISSING_EVIDENCE**.
- This administrator package.

The coordinator is attached in a trusted local test factory before the session starts:

```python
# Illustrative composition of implemented interfaces; no remote/control adapter.
def factory(transport):
    integration.attach(transport)
    return existing_services_factory(transport)
gateway = PersistentGateway(factory, port=0)  # ephemeral isolated loopback only
integration = InternalIntegration(gateway, lab_suppression,
                                 available_agents={'SIM_RA_A'})
# CallIdentity and participant must be fictional; ticket UUID is a secret.
ticket = integration.admit(fictional_identity, 'SIM_PARTICIPANT', mode='user_first')
```

The media UUID is bound to one identity and consumed once. The controller must call `expire()` periodically; expired attached calls quarantine the agent rather than assert completion. Call leases are retained across media cleanup until observed caller termination or explicit unknown-outcome quarantine. Shutdown must stop media first and quarantine unresolved leases. Quarantine is process-local: after an uncertain outcome or failed suppression write, do not restart/re-enable the isolated controller until the administrator reconciles ownership. This is another reason the seam is not installed as a live adapter.

Run only focused checks, not historical scenario matrices:

```bash
cd /opt/medicare-lab/voicebot
PYTHONPATH=.:tests .venv/bin/python -m unittest \
  test_internal_vicidial_integration test_internal_gateway \
  test_telephony_lifecycle test_telephony_registry test_telephony_playout_ami \
  test_telephone_semantics test_session_transport_parity
for suite in tests/*.cjs; do node "$suite" || exit 1; done
stamp=$(date -u +%Y%m%dT%H%M%SZ)
.venv/bin/python -m telephony.contract_evidence \
  --evidence deploy/internal-gateway/vicidial-contract-evidence.json \
  --output "/tmp/lisa-contract-review-$stamp.json"
# Exit 2 / BLOCKED_MISSING_EVIDENCE is expected until evidence is supplied.
```

## One read-only administrator collection procedure

Run on the existing authorized host, locally as the administrator. Keep raw output in an administrator-only directory; inspect and sanitize before sharing. These commands do not reload, originate, transfer, hang up, write dispositions or change configuration. Do not share passwords, API credentials, customer numbers, live channel identities or unrelated call logs. Preserve consistent fictional aliases across every artifact.

```bash
umask 077
evidence_dir="$HOME/lisa-evidence-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir "$evidence_dir"
date -u --iso-8601=seconds > "$evidence_dir/collected-at.txt"
asterisk -rx 'core show version' > "$evidence_dir/version.txt"
asterisk -rx 'core show settings' > "$evidence_dir/settings-private.txt"
asterisk -rx 'module show like audiosocket' > "$evidence_dir/audiosocket.txt"
asterisk -rx 'module show like chan_sip' > "$evidence_dir/chan-sip.txt"
asterisk -rx 'module show like app_meetme' > "$evidence_dir/meetme.txt"
asterisk -rx 'module show like app_confbridge' > "$evidence_dir/confbridge.txt"
asterisk -rx 'core show application AudioSocket' > "$evidence_dir/audiosocket-help.txt"
ss -ltnp '( sport = :8380 or sport = :9021 or sport = :9022 or sport = :9023 or sport = :9024 )' > "$evidence_dir/listeners-private.txt"
systemctl show medicare-telephone-gateway.service -p ActiveState -p SubState -p NRestarts > "$evidence_dir/gateway.txt"

# Find the installed handler by path only; do not execute or request the API.
find /var/www /srv/www -type f -path '*/agc/api.php' -print 2>/dev/null > "$evidence_dir/api-paths.txt"
```

Then fill the three administrator-known values below. They are unresolved context/path names, **not requests to reconfirm the known extensions/build**. Do not run with the placeholders unchanged:

```bash
ingress_context='ADMIN_CONFIRMED_CURRENT_INGRESS_CONTEXT'
closer_context='ADMIN_CONFIRMED_CURRENT_CLOSER_CONTEXT'
api_file='/ADMIN_CONFIRMED_INSTALLED_PATH/agc/api.php'
asterisk -rx "dialplan show 79791@$ingress_context" > "$evidence_dir/79791-private.txt"
asterisk -rx "dialplan show 25003@$closer_context" > "$evidence_dir/25003-private.txt"
asterisk -rx "dialplan show $ingress_context" > "$evidence_dir/ingress-includes-private.txt"
asterisk -rx "dialplan show $closer_context" > "$evidence_dir/closer-includes-private.txt"
sha256sum "$api_file" > "$evidence_dir/api-sha256.txt"
grep -nE 'ra_call_control|EXTENSIONTRANSFER|RAXFER|HANGUP' "$api_file" > "$evidence_dir/handler-locations-private.txt"
```

Inspect the identified handler locally. Supply only sanitized excerpts showing parameter parsing (`agent_user`, `value`, `stage`, destination and `status` versus `val`), call ownership checks, error/success output construction, side effects, transfer destination/context selection, authentication role restrictions and disposition timing. `val` and `status` are not presumed aliases. Do not copy full PHP/configuration files or run a live API request to discover behavior. If helper code is called, identify/hash the relevant installed helper and supply its sanitized contract excerpt too.

Export existing administrator-approved synthetic samples where available, each labeled with build, source hash, operation, HTTP status, exact sanitized body, expected interpretation and collection time. Required cases: accepted, rejected, wrong/stale call, unavailable closer, caller disconnect, timeout/ambiguous outcome, duplicate attempt, late acknowledgment and withdrawal race. If nonexistent, mark pending for the isolated host; do not generate these on production.

Supply a read-only inventory export through the administrator's existing approved tool for 15051–15099: enabled/available subset, sessions per identifier, ownership controller, campaign/in-group and endpoint mapping. No DB credentials, raw lead tables or live caller details. Supply the reviewed isolation diagram and allowlists, explicit 79791 include chain, ownership of 25003, caller-only media topology, suppression authority and disposition authority. For existing event traces, retain stable fictional caller/remote-agent/closer leg aliases, unique/linked IDs, attempt mapping, answer times, bridge/conference joins/leaves, hangup and reconnect gaps. A new live AMI login/subscription is not part of this read-only package.

## Deployment, acceptance and rollback

1. Review/commit the new files and push from the development checkout; conversation fixes are already committed. No production adapter is enabled by these commits.
2. Fetch into a **separate review worktree** on Ubuntu. Run the targeted checks there. Do not switch the running checkout or restart browser/Asterisk. Keep the existing 9024 systemd service as-is until the isolated-host boundary and activation plan are reviewed.
3. Fill the evidence manifest with sanitized artifacts/references and independent administrator review. The offline report only checks presence/target consistency; it never certifies authenticity or authorizes network activity.
4. Implement the version-matched normalization/request adapter only after exact source/wire contracts are reviewed. Do not wire the mock into the deployed dialer. Configure credential-scoped native transfer only to owned 25003, call/agent/attempt ownership, idempotency/reconciliation, and final disposition writer.
5. Schedule the authorized isolated participant window. Preserve a tested rollback and a stop owner. No customer/PSTN paths may be reachable. Bind the route/ticket to the enrolled test participant and verified actual call identity via the reviewed adapter; UUID possession alone is not caller authentication.

Exact review deployment commands (replace only `REVIEWED_INTEGRATION_COMMIT` with the reviewed hash):

Development checkout, after reviewing the diff:

```powershell
git diff --check
git add telephony/internal_gateway.py telephony/lifecycle.py telephony/internal_integration.py telephony/contract_evidence.py tests/test_internal_vicidial_integration.py docs/internal-vicidial-evidence-review.json docs/internal-vicidial-priorities.md
git commit -m "Prepare isolated VICIdial call ownership and handoff evidence"
git push origin HEAD
git rev-parse HEAD
```

If this phase is already committed, omit `git add`/`git commit`; inspect and push that commit after review. No push is performed automatically.

```bash
cd /opt/medicare-lab/voicebot
git fetch origin
git show --stat REVIEWED_INTEGRATION_COMMIT
review_dir="/opt/medicare-lab/lisa-review-$(date -u +%Y%m%dT%H%M%SZ)"
git worktree add --detach "$review_dir" REVIEWED_INTEGRATION_COMMIT
# Reuse verified assets; links affect only the fresh review worktree.
test -r /opt/medicare-lab/voicebot/assets/silero/silero_vad_v5.1.onnx || exit 1
test -r /opt/medicare-lab/voicebot/assets/gtcrn/gtcrn_simple.onnx || exit 1
ln -s /opt/medicare-lab/voicebot/assets/silero/silero_vad_v5.1.onnx "$review_dir/assets/silero/silero_vad_v5.1.onnx"
ln -s /opt/medicare-lab/voicebot/assets/gtcrn/gtcrn_simple.onnx "$review_dir/assets/gtcrn/gtcrn_simple.onnx"
cd "$review_dir"
PYTHONPATH=.:tests /opt/medicare-lab/voicebot/.venv/bin/python -m unittest \
  test_internal_vicidial_integration test_internal_gateway \
  test_telephony_lifecycle test_telephony_registry test_telephony_playout_ami \
  test_telephone_semantics test_session_transport_parity
```

The links reuse the existing verified repository-relative model assets without changing their content or permissions. Do not redownload/reinstall models. This is source verification, not activation.

Review-only rollback: save any new test evidence outside the worktree, verify it is clean, then `git -C /opt/medicare-lab/voicebot worktree remove "$review_dir"` without `--force`. No service rollback is needed because no running checkout changed. If the conversation fixes are separately activated on the isolated gateway, follow the existing `docs/lisa-telephone-semantic-review.md` idle-check/update/rollback procedure; restart only that explicitly targeted test service. Never restart production Asterisk or the browser.

| Acceptance | Required pass evidence | Failure |
|---|---|---|
| P1 reception | Internal VICIdial call resolves specifically to isolated 79791; single-use bound admission; real caller ↔ Lisa intelligible two-way dialogue with Nova-3/Emma; correctly answers first utterance | Old bot 77777, mixed/one-way audio, replay/collision, ignored first question |
| P1 interruption/safeguards | Fresh directional WAVs + actual live callback/cancellation timestamps: greeting, refusal, opt-out and interruption; obsolete speech stops, one complete truthful acknowledgment, no further qualification after stop | Energy-only checks, fabricated transcripts, repeated intro, stale playback, unsupported permanent-DNC claim |
| P2 handoff | Explicit participant consent; one owned native request; separate ACK; correct closer answers; caller and intended closer demonstrably connected in the verified topology; both exchange a unique test phrase | Tone probe, ACK, extension digits or answer alone; wrong leg/destination, event gap, caller hangup, withdrawn consent |
| Cleanup/outcomes | AI/media released independently; caller/closer maintained as intended; unknowns retained/quarantined; disposition synchronized only by verified authority; suppression enforced before re-entry | Premature call release, false transfer success, fabricated disposition or DNC write |

Record UTC time, commit/config hashes, source contract hash, fictional correlation map, exact live STT interim/final timeline, playback generation/cancellation/completion, independent bridge/conference/answer evidence, directional WAV hashes, transcript review, latency and final cleanup. Reuse `scripts/review_telephone_recordings.py` only on newly authorized synthetic recordings and a new output directory. Compare the same four behavioral cases without repeating startup/install matrices. **Neither priority is currently end-to-end verified through VICIdial.**
