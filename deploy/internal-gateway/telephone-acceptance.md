# Medicare Lisa: isolated telephone acceptance

Baseline: `dda5b6d`. Server-reported gateway startup, 9024 listener, admission,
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
sudo -u medicare-gateway test -r /usr/lib/asterisk/modules/app_audiosocket.so
sudo -u medicare-gateway test -r /usr/lib/asterisk/modules/res_audiosocket.so
sudo -u medicare-gateway .venv/bin/python deploy/internal-gateway/control.py health
sudo ss -ltnp '( sport = :8380 or sport = :9021 or sport = :9022 or sport = :9023 or sport = :9024 )'

# Offline contract check. No provider or dialer access.
.venv/bin/python scripts/telephone_acceptance.py --contracts-only

# Real speech/native media acceptance. Each output directory must be NEW.
# Run individually and review each result before continuing.
sudo -u medicare-gateway .venv/bin/python scripts/telephone_acceptance.py \
  --authorized-synthetic --scenario greeting \
  --output /var/lib/medicare-telephone-gateway/accept-greeting

sudo -u medicare-gateway .venv/bin/python scripts/telephone_acceptance.py \
  --authorized-synthetic --scenario refusal \
  --output /var/lib/medicare-telephone-gateway/accept-refusal

sudo -u medicare-gateway .venv/bin/python scripts/telephone_acceptance.py \
  --authorized-synthetic --scenario optout \
  --output /var/lib/medicare-telephone-gateway/accept-optout

sudo -u medicare-gateway .venv/bin/python scripts/telephone_acceptance.py \
  --authorized-synthetic --scenario interruption \
  --output /var/lib/medicare-telephone-gateway/accept-interruption
```

Run as the existing **non-root gateway account**, not root and not the production
Asterisk account. Its UID is already authorized by the private admission socket.
Do not weaken the socket permissions, add a control HTTP endpoint, copy the
Deepgram key or invoke the utility with `sudo` alone. Source files must be readable
by that account using the existing permissions; do not recursively chmod/chown.

The script synthesizes the caller before obtaining its short-lived admission,
starts its private PBX, verifies the target version and AudioSocket modules, then
connects to the existing loopback 9024 listener. The gateway supplies actual Nova-3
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

Exit codes: `0` = mock contracts passed only; `1` = failure; `2` = automatic native
media/cleanup checks passed but audio/semantic review remains pending. Do not treat
exit 2 as complete acceptance or suppress it with an unconditional success flag.

Each real run creates a private directory containing `report.json`, `incoming.wav`,
`outgoing.wav` and `closer.wav`. Audio is mono PCM16 8 kHz. The report contains no
ticket, raw CLI text, credentials or transcript. Recordings contain synthetic
speech only; use approved access/retention and delete after review. Listen with an
existing approved WAV player; no new server playback package is needed.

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
After approved retention, remove only the named result directories:

```bash
sudo -u medicare-gateway rm -r -- \
  /var/lib/medicare-telephone-gateway/accept-greeting \
  /var/lib/medicare-telephone-gateway/accept-refusal \
  /var/lib/medicare-telephone-gateway/accept-optout \
  /var/lib/medicare-telephone-gateway/accept-interruption
```

Do not delete the service state directory itself, touch shared assets, restart
Asterisk, or reload production configuration. No extension or port rollback is
needed because production routes/listeners were never modified.

## Verification performed in development

* New acceptance utility: **8 tests PASS** (privacy, isolated generated config,
  energy/silence observation, deadlines, busy-gateway refusal and failure cleanup).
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
