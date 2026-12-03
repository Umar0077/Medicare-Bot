# Medicare Lisa: isolated telephone acceptance

Readiness repair baseline: `9c0f134`. Server-reported gateway startup, 9024 listener, admission,
zero restarts, healthy 8380 and operational 9021–9023 are accepted as established.
No reinstall, systemd repair, production reload or historical simulation matrix
is part of this procedure.

## What is implemented

`scripts/telephone_acceptance.py` is the consolidated runner. It reuses the
existing persistent gateway, native lab configuration generator, AudioSocket
implementation, PCM decoder/resampler and mocked closer contract. The shared
conversation engine and running gateway require **no source change or restart**.

```mermaid
flowchart LR
  S[Fixed synthetic caller speech] --> A[Private Asterisk Local channel]
  A <-->|79791 at lab-ingress / AudioSocket| G[Existing localhost 9024 gateway]
  C[Private control socket / single-use admission] --> G
  G <--> D[Real Deepgram Nova-3]
  G <--> E[Real Emma Neural +20%]
  A --> R[Private directional WAV recordings]
  T[Separate Local endpoint probe] --> X[25003 at lab-closer / synthetic tone]
  M[Offline fictional call contract] --> V[Mock only / no VICIdial connection]
```

The caller is generated with Edge TTS Guy Neural, distinct from Lisa's unchanged
Emma Neural +20%. Only the fixed utterances in the runner are sent externally.
No real lead data, telephone numbers, agent IDs, caller media or dialer credentials
are accepted. Account/provider authorization must cover these synthetic tests.

The private Asterisk process reuses `/usr/sbin/asterisk` and installed modules.
Its configuration, database, spool, logs and control socket reside in a fresh
0700 `/tmp/lisa-accept-*` directory. Every CLI command uses that directory's
`asterisk.conf` through `-C`. Modules are explicitly allowlisted; autoload is off,
SIP/PJSIP/RTP channel modules are not loaded, and AMI/HTTP are disabled. There are
no production dialplan includes, trunks, wildcard routes or customer destinations.
Production 79791 still resolves to the existing bot; this utility only originates
`Local/79791@lab-ingress/n` **inside its own process**.

This is process/configuration isolation on the gateway host, not a network-namespace
or container isolation claim. The existing gateway needs its normal provider
egress. No new externally accessible listener is created. No existing PBX binary,
module, configuration or runtime directory is changed.

## Exact setup and execution

### Readiness correction in this revision

The actual `18.10.0~dfsg+~cs6.10.40431411-2` version was already supported by the
regex. The failure was treating a transient/incomplete CLI reply as proof of an
unsupported version. Both modes already called `run_native`; they now share its
single `validate_startup` barrier. Empty, partial, temporarily unavailable CLI
responses and nonzero CLI results retry inside the original **15-second** startup
deadline. Complete incompatible version tokens fail immediately. All ten modules,
runtime directories and both parsed dialplans must validate before admission;
unresolved configuration responses fail at that same deadline. Cleanup retains
its separate existing bounded waits; no readiness timeout was increased.

`startup_cli` retains the first and latest sanitized observations (32 maximum),
classifications and CLI exit statuses. No arbitrary CLI output or UUID is saved.
`private_process_cleanup` records exit status before cleanup, whether the runner
sent SIGTERM/SIGKILL and the final status. A historical `-9` cannot establish its
source by itself; the old runner's kill escalation can produce it, and an empty
kernel-log search is not proof of causation. New records distinguish observed
pre-cleanup exits from runner signals without claiming to diagnose OOM.

The prior `unable to load` / `failed` category labels do not identify the actual
failing component. New warning records associate categories with allowlisted
source files, config files and required modules on the **same log line**, flagging
unresolved warnings for review. Required module/dialplan failures remain blocking;
warnings are not silently declared benign or suppressed. Actual server warning
causes remain unverified until these new records are collected.

Additional deterministic parsing defects corrected: `Not Running` no longer
satisfies module readiness, and `10 active channels` no longer matches the
zero-channel cleanup test. Existing voice/engine/gateway code is unchanged.

The server's confirmed installed module directory is
`/usr/lib/x86_64-linux-gnu/asterisk/modules`, from `core show settings` and
`/etc/asterisk/asterisk.conf`. The shared generator previously embedded the wrong
`/usr/lib/asterisk/modules` path. It now accepts the verified path explicitly;
there is no automatic fallback or use of `/opt/ast-build-out`. An administrator
can supply `--module-dir` for a different verified installation. The three
AudioSocket modules present on the production instance are not proof that this
non-root private process can load them. This application-mode harness requires
`app_audiosocket` and `res_audiosocket`; it does not use `chan_audiosocket`.

Before admission or provider access the runner checks every allowlisted module's
ELF/read access, ancestor traversal and `ldd` shared-library resolution as the
test UID. It exercises writes in private database, data, keys, log, spool and run
directories and binds a private UNIX probe socket. It then starts the private PBX,
checks actual CLI readiness/version, verifies all allowlisted modules are Running,
and checks the parsed 79791/25003 dialplans. Runtime loader checks catch Asterisk
symbol/module dependencies that `ldd` alone cannot establish. Autoload stays off.
`ldd` is used only on trusted, administrator-approved installed modules.

### 1. Review, commit and push from Windows

These commands are supplied for the operator; no commit or push was performed by
the implementation task. Review only the listed files; do not stage unrelated work.

```powershell
Set-Location 'C:\Users\aliah\OneDrive\Desktop\FE Bot\voicebot-master'
git status --short
git diff --check
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_telephone_acceptance.py -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_asterisk_readiness.py -v
git add -- scripts/telephone_acceptance.py telephony/asterisk_lab.py tests/test_telephone_acceptance.py tests/test_asterisk_readiness.py deploy/internal-gateway/telephone-acceptance.md
git diff --cached --stat
git diff --cached
git commit -m "Fix transient Asterisk readiness and attribute private process cleanup"
git rev-parse HEAD
git push origin main
```

### 2. Update the Ubuntu checkout without restarting services

Use the normal repository owner, not the gateway service account. Set the exact
reviewed commit hash printed above. Stop if the working tree is not clean; preserve
and reconcile local diagnostic edits rather than stashing/resetting them blindly.
Record the rollback revision and retain all existing failed acceptance reports.

```bash
cd /opt/medicare-lab/voicebot
git status --short
test -z "$(git status --porcelain)" || { echo 'STOP: reconcile local changes'; exit 1; }
rollback_rev=$(git rev-parse HEAD)
update_note=$(mktemp /tmp/lisa-acceptance-update.XXXXXXXX)
chmod 0600 "$update_note"
printf '%s\n' "$rollback_rev" > "$update_note"
printf 'Rollback revision file: %s\n' "$update_note"
reviewed_commit=REPLACE_WITH_REVIEWED_COMMIT_HASH
git fetch origin main || exit 1
git merge-base --is-ancestor "$reviewed_commit" origin/main || exit 1
git diff --stat HEAD "$reviewed_commit"
# Check the diff contains only the five reviewed utility/test/doc files.
git merge --ff-only "$reviewed_commit" || exit 1
.venv/bin/python -m unittest discover -s tests -p test_telephone_acceptance.py -v
.venv/bin/python -m unittest discover -s tests -p test_asterisk_readiness.py -v
```

### 3. Validate startup, then execute acceptance

Have the administrator review the new utility and runbook and make the reviewed
files available in the existing checkout through the normal source-update process.
Do not overwrite local diagnostic edits. Nothing below installs packages or units.
Run during an authorized internal test window with **no other gateway sessions or
pending admission tickets**. The utility refuses a busy gateway; it never revokes
someone else's ticket. Do not mint a ticket manually first.

```bash
cd /opt/medicare-lab/voicebot
git status --short
git rev-parse HEAD
sudo -u medicare-gateway test -x /usr/sbin/asterisk
sudo -u medicare-gateway /usr/sbin/asterisk -V
# Expected: Asterisk 18.10.0. -V prints version; it does not contact the PBX.
sudo -u medicare-gateway .venv/bin/python deploy/internal-gateway/control.py health
sudo ss -ltnp '( sport = :8380 or sport = :9021 or sport = :9022 or sport = :9023 or sport = :9024 )'

module_dir=/usr/lib/x86_64-linux-gnu/asterisk/modules
run_stamp=$(date -u +%Y%m%dT%H%M%S%NZ)
# Full private startup and cleanup, no admission, no cloud and no media call.
sudo -u medicare-gateway .venv/bin/python scripts/telephone_acceptance.py \
  --startup-only --module-dir "$module_dir" \
  --output "/var/lib/medicare-telephone-gateway/startup-$run_stamp" || { echo 'STOP: startup validation failed'; exit 1; }
# STOP unless exit code 0 and report status PASS_STARTUP_ONLY with cleanup PASS.
sudo -u medicare-gateway cat "/var/lib/medicare-telephone-gateway/startup-$run_stamp/report.json"
# Review startup_log_summary.warning_records if warnings_require_review is true;
# a readiness PASS does not explain all startup warnings.

# Real speech/native media acceptance. Each output directory must be NEW.
# Run individually and review each result before continuing.
sudo -u medicare-gateway .venv/bin/python scripts/telephone_acceptance.py \
  --authorized-synthetic --scenario greeting \
  --module-dir "$module_dir" \
  --output "/var/lib/medicare-telephone-gateway/accept-greeting-$run_stamp"

# For this readiness fix, stop here and inspect the greeting report/audio.
# The remaining individual scenarios below are available after greeting review;
# they are not a requirement to rerun historical simulation matrices.

sudo -u medicare-gateway .venv/bin/python scripts/telephone_acceptance.py \
  --authorized-synthetic --scenario refusal \
  --module-dir "$module_dir" \
  --output "/var/lib/medicare-telephone-gateway/accept-refusal-$run_stamp"

sudo -u medicare-gateway .venv/bin/python scripts/telephone_acceptance.py \
  --authorized-synthetic --scenario optout \
  --module-dir "$module_dir" \
  --output "/var/lib/medicare-telephone-gateway/accept-optout-$run_stamp"

sudo -u medicare-gateway .venv/bin/python scripts/telephone_acceptance.py \
  --authorized-synthetic --scenario interruption \
  --module-dir "$module_dir" \
  --output "/var/lib/medicare-telephone-gateway/accept-interruption-$run_stamp"
```

Run as the existing **non-root gateway account**, not root and not the production
Asterisk account. Its UID is already authorized by the private admission socket.
Do not weaken the socket permissions, add a control HTTP endpoint, copy the
Deepgram key or invoke the utility with `sudo` alone. Source files must be readable
by that account using the existing permissions; do not recursively chmod/chown.

The script validates and starts its private PBX before synthesizing the caller or
obtaining admission. It then inserts the fresh ticket into the private dialplan
and reloads **only that private process's dialplan**, verifying the loaded route
before originating its Local channel to 9024. The gateway supplies actual Nova-3
recognition and Emma playback through its existing credential mechanism. Tickets
are never printed or included in reports; the temporary ticket-bearing dialplan
and private console log are deleted on normal completion/failure.

For Bot-First tests, speech waits for observed outgoing PCM and a 1.2-second quiet
boundary. Interruption instead starts while output energy is still observed,
after at least 300 ms. Those measurements use the recorded PCM; they do not forge
playout completion or change gateway timing. MixMonitor buffering adds observation
delay, so interruption success must be confirmed by listening. User-First waits
for session admission plus two seconds; the current control protocol has no STT
readiness event. If initial words are lost, mark the test failed rather than
claiming readiness from the delay or increasing it until a test happens to pass.

The separate 25003 Local endpoint answers and emits an 880 Hz tone. This proves
only private endpoint/media reachability, **not native VICIdial transfer**.

## Results and manual pass/fail

Exit codes: `0` = startup-only or mock-contract checks passed (see report status);
`1` = failure; `2` = automatic native
media/cleanup checks passed but audio/semantic review remains pending. Do not treat
exit 2 as complete acceptance or suppress it with an unconditional success flag.

Each real run creates a private directory containing `report.json`, `incoming.wav`,
`outgoing.wav` and `closer.wav`. Audio is mono PCM16 8 kHz. The report contains no
ticket, raw CLI text, credentials or transcript. Recordings contain synthetic
speech only; use approved access/retention and delete after review. Listen with an
existing approved WAV player; no new server playback package is needed.

Failures retain `failed_stage`, structured `startup_error` (including module names,
missing library names, errno or child/CLI exit status when applicable), final child
exit code and an allowlisted `startup_log_summary` inside `report.json`. Arbitrary
console text, configuration, credentials and admission UUIDs are not copied.
The final child exit code may reflect cleanup's SIGTERM or SIGKILL; an early crash's original
exit status is also recorded in `startup_error.child_exit_code`. Fix the named
installation/access/dependency issue with the administrator; never auto-install,
change production permissions, or weaken sandboxing. Fresh timestamped output
directories are used; existing reports are never overwritten.

A failure before admission correctly expects no gateway session. After a ticket
but before origination, zero accepted sessions is valid cleanup. If origination
was attempted and then failed, zero or one is possible; a successful media run
still requires exactly one and zero gateway errors. Cleanup failures are recorded
separately and do not replace the original startup cause.

| Check | Pass | Fail / unresolved |
|---|---|---|
| Input | Entire fixed caller sentence is audible in incoming.wav, including initial words | Missing/clipped speech, silence or incorrect format |
| Recognition and reply | Outgoing reply clearly responds to the actual utterance, with expected Lisa voice/rate | Generic introduction alone is not STT proof; wrong/missing response fails |
| User-First | No unsolicited introduction before caller speech; appropriate answer follows | Premature introduction, lost opening words or no answer |
| Refusal | Lisa acknowledges lack of interest, does not continue qualification or request handoff | Continued sales/qualification or contradictory answer |
| Opt-out | Lisa acknowledges do-not-call and ends the interaction appropriately | Continues persuading/calling workflow, ignores opt-out |
| Withdrawal/interruption | Caller overlaps audible introduction; obsolete bot speech stops and withdrawal is acknowledged | No overlap, old speech continues, no acknowledgment, or new qualification/handoff |
| Final playback | Complete final response is audible before disconnect | Truncated last sentence or old-generation audio resumes |
| 25003 endpoint | Native tone energy check passes and private channels return to zero | Tone absent, wrong route or channel leak |
| Cleanup | Own ticket revoked, gateway idle, zero capacity reservations, accepted delta 1, error delta 0 | Any cleanup error or unaccounted session; keep result FAIL |
| Existing services | 8380 and 9021–9023 unchanged; gateway stays healthy without restart | Any service disruption is a stop condition |

The existing gateway health API does not expose per-session transcripts,
conversation outcome, DNC state or generation IDs. Thus these recordings permit
auditory review, but **cannot prove durable DNC enforcement, exact recognition
WER, internal final outcome or handoff completion**. No acceptance test should
mark those properties verified merely because audio energy or HTTP status exists.
Retain those as separate external blockers. No production DNC or disposition write
is attempted. Actual session safeguards continue to run in the shared engine.

After listening, record reviewer, UTC time, scenario, each criterion's pass/fail,
and observed response delay/interruption delay in a separate `review.json` beside
the untouched machine report. A failed semantic test overrides passing media
checks. No automatic retry masks failure. If a scenario cannot satisfy its
precondition, mark FAIL/NOT EXERCISED, never PASS.

## Deployed VICIdial contract review packet

Target: VICIdial **2.14-934a / build 250103-0843**, Asterisk **18.10.0**,
remote-agent architecture, intended ingress **79791**, intended closer **25003**.
Remote-agent range 15051–15099 is deployment metadata, not a claim that all are
available; automated fixtures continue using fictional `SIM_` identifiers.

`--contracts-only` tests accepted/rejected/unknown responses, rejection of duplicate
requests, wrong ownership, stale identity, 25002 and `val=RAXFER`. It uses the
existing explicitly fictional `lab_schema: 1`, never a network API. `status=RAXFER`
is a semantic disposition field, `value` is call identity, and `val` is **not** an
accepted alias. These fixtures do not establish the deployed request grammar.

Use [vicidial-contract-evidence.json](vicidial-contract-evidence.json) for the
administrator's read-only evidence packet. Supply sanitized source excerpts and
existing lab response samples; do not send production credentials or make live
API calls to collect them. Confirm:

1. Exact deployed handler/source hash for `ra_call_control`; stage support and
   parameters for remote agents versus logged-in agents. Compare with the
   [public Agent API documentation](https://vicidial.org/docs/AGENT_API.txt).
2. Whether this build uses `status`, `value`, or another explicit parameter at
   each stage. Resolve the historical `val=RAXFER` request from source; no aliasing.
3. Call ownership/correlation and reconnect rules: remote agent, native call,
   Asterisk unique/linked ID, campaign and conference; reject stale/foreign calls.
4. 25003's exact context/include ownership, target in-group/closer type and caller
   leg media topology. The existing wildcard does not establish transfer safety.
5. Sanitized wire bodies for accepted, rejected, busy, stale, duplicate, timeout
   and malformed responses. An acknowledgment must not count as connected.
6. Authoritative caller-to-closer bridge/answer evidence, failure/ambiguity
   reconciliation, consent withdrawal racing a request, and independent hangup.
7. Disposition authority/order, acknowledged-versus-committed writes, retry and
   idempotency rules, durable opt-out/DNC, licensing and isolated lab authorization.

All deployed parsers/native control remain disabled until reviewed evidence and
separate authorization exist. A private 25003 tone cannot resolve those contracts.

## Cleanup and rollback

The utility terminates only the child Asterisk PID it started, revokes only its
own admission, waits for gateway reservations to clear, and deletes its temporary
configuration/logs. Cleanup failure produces FAIL. Ctrl-C/SIGTERM use the same
cleanup path. If killed forcibly, unclaimed tickets expire under the existing
TTL and active sessions remain subject to existing idle/duration bounds; verify
health and inspect only the matching private process before declaring cleanup.
Do not revoke unknown tickets or use `killall asterisk` / `pkill asterisk`.

```bash
cd /opt/medicare-lab/voicebot
sudo -u medicare-gateway .venv/bin/python deploy/internal-gateway/control.py health
sudo systemctl show medicare-telephone-gateway.service -p ActiveState -p MainPID -p NRestarts
sudo ss -ltnp '( sport = :8380 or sport = :9021 or sport = :9022 or sport = :9023 or sport = :9024 )'
# Compare against the pre-test state. Do not restart any existing service.
```

Rollback is to stop the foreground runner with Ctrl-C and stop using the new
utility. There is no installed route, unit or gateway source change to restore.
Keep all failed reports. To restore only the utility source after stopping the
foreground runner, use the rollback revision recorded during update:

```bash
cd /opt/medicare-lab/voicebot
# Set this to the exact file printed during the update, not a wildcard.
update_note=/tmp/lisa-acceptance-update.REPLACE_WITH_PRINTED_SUFFIX
rollback_rev=$(cat "$update_note")
git status --short
test -z "$(git status --porcelain)" || { echo 'STOP: preserve subsequent edits'; exit 1; }
git restore --source="$rollback_rev" --worktree -- \
  scripts/telephone_acceptance.py telephony/asterisk_lab.py \
  tests/test_telephone_acceptance.py tests/test_asterisk_readiness.py \
  deploy/internal-gateway/telephone-acceptance.md
# This also removes the new readiness test if absent at the rollback revision.
# Do not reset the shared checkout or restart services.
git diff --stat
```

Do not delete the service state directory itself, touch shared assets, restart
Asterisk, or reload production configuration. No extension or port rollback is
needed because production routes/listeners were never modified.

## Verification performed in development

* Updated acceptance utility: **17 tests PASS** (shared startup-only/greeting transient
  response recovery, module paths/readability/dependencies,
  startup-before-admission, early exit diagnostics, zero-session cleanup, privacy,
  isolated generated config,
  energy/silence observation, deadlines, busy-gateway refusal and failure cleanup).
* New readiness regressions: **9 tests PASS**, including the exact Ubuntu version,
  transient replies, unavailable commands, CLI exit status, delayed modules,
  incompatible versions, deadline failure, signal attribution and warning privacy.
* Existing gateway suite: **9 PASS, 1 Linux-only skip** on Windows/Python 3.12.10.
* Browser transport parity: **6 PASS**. Python compile and `git diff --check` pass.
* Offline 25003 contract utility: **10 assertions PASS**, deployed verification false.
* Native Asterisk with real providers: **NOT RUN in this development session**.
  Local Docker did not answer a bounded availability check; no Docker/service
  restart was attempted. The authorized Ubuntu host has not been accessed here.
* No installation, systemd troubleshooting or historical simulation matrix rerun.

The commands above are the runnable remaining server acceptance, not a claim that
unobserved cloud/native results passed. A full acceptance sign-off requires those
reports and audio reviews, plus the separately unresolved deployed API evidence.
