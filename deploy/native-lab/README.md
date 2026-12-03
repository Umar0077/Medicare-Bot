# Private native Asterisk acceptance lab

This directory completes preparation against commit **405f3d0**. It is not a
production deployment or a replacement for the existing PBX, SIP or RTP stack.
Do not run these capacity tests on the active production PBX host.

## Confirmed routing conflict

The administrator's server inspection establishes:

* Lisa browser service: localhost **8380**, protected.
* Existing AudioSocket services: **9021, 9022, 9023**, protected.
* **79791 currently matches an existing wildcard ingress rule and reaches the
  previous bot at 77777.** It is not currently an isolated route for this bot.
* **25003** is the intended closer. A wildcard transfer context exists, but this
  does not establish native VICIdial transfer behavior.

See [routing-review.json](routing-review.json). Exact context names, wildcard
patterns and include chains have not been supplied; they are deliberately null.
No existing route, occupied port, include file, service or production setting is
overwritten. The lab never uses 77777. Production 79791 remains blocked pending
an explicit administrator migration design. Do not solve this collision by adding
an exact 79791 entry to a live context: exact matches can take precedence over
wildcards and silently redirect existing traffic. See the official
[pattern matching rules](https://docs.asterisk.org/Configuration/Dialplan/Pattern-Matching/).

## Implemented boundary

```mermaid
flowchart LR
  I[Disposable Asterisk Local channel with 660 Hz source] --> R[79791 at lab-ingress]
  R <-->|AudioSocket PCM8k, loopback ephemeral port| G[One-shot InternalTestGateway]
  G <--> C[Existing shared ConversationSession]
  C <--> S[Synthetic STT and WAV TTS; real Silero and resampling]
  C --> M[Mock VICIdial intent for 25003]
  P[Separate Local endpoint probe] --> T[25003 at lab-closer: 880 Hz tone]
```

`telephony/native_lab.py` reuses the existing transport, registry, lifecycle,
conversion, playout, services factory and conversation engine. The listener binds
only 127.0.0.1 on an OS-assigned ephemeral port, rejects 8380/9021/9022/9023, admits
one pre-registered random UUID and closes at the end. No environment-file loading,
production provider factory, dialer credentials or live call-control adapter is
present. The UUID is an admission/correlation check, not network authentication.

`scripts/verify_native_asterisk.py` requires a non-root Linux Docker container
with only the loopback interface and `MEDICARE_NATIVE_LAB=1`. It refuses a normal
server invocation. It starts a private Asterisk process with its own temporary
configuration, database, logs and UNIX control socket. Autoload is off; SIP/RTP
channel modules are not loaded; AMI and HTTP are disabled. Only Local channels
are originated. The runner addresses its own control socket through `-C`, never
the host socket. Source checkout is read-only; synthetic recordings and configs
are deleted with the temporary directory/container.

Generated dialplan contains only `lab-ingress` and `lab-closer`, no production
includes, trunk Dial(), wildcard routes or dialer integration. It implements:

* `79791@lab-ingress`: Answer → directional MixMonitor → AudioSocket(random UUID,
  127.0.0.1:ephemeral port) → StopMixMonitor → Hangup.
* `25003@lab-closer`: Answer → MixMonitor → Playback(synthetic 880 Hz) →
  StopMixMonitor → Hangup.

Native format uses PCM16LE mono 8 kHz; internal processing remains 16 kHz. These
choices follow the pinned Asterisk 18.10.0
[application](https://github.com/asterisk/asterisk/blob/18.10.0/apps/app_audiosocket.c)
and [resource](https://github.com/asterisk/asterisk/blob/18.10.0/res/res_audiosocket.c).
The private instance uses installed read-only XML runtime documentation and waits
for actual CLI readiness; mere presence of its control socket is insufficient.
This verifies the native Local-channel/AudioSocket path. It does not validate the
server's chan_sip/RTP/NAT, real conference media or existing wildcard contexts.

## Final-playout timing fix

The simulator previously advanced on `playout.completed`, which increments before
the completion input is delivered to and consumed by the core. A subsequent
synthetic utterance/withdrawal could overtake that input. After consumption, the
speech coroutine also needs to unwind and emit its actual listening transition.
The simulator now waits for both `completion_received` and the matching
`listening_generation` before advancing each scripted turn. The native gateway
uses the same boundary. No timeout, codec, microphone setting, browser
protocol or shared conversation behavior was changed; no acknowledgment is forged.

The new regression delays completion input delivery and the listening transition
independently by 80 ms each. On 405f3d0 it fails
with `script_advanced_before_core_consumed_playout_completion`; with the fix it
passes, including the terminal turn. This reproduces and repairs a concrete
ordering race. It is not a guarantee against arbitrarily stalled CPUs or sockets;
real deadlines still fail closed.

## Mocked VICIdial 25003 contract

`MockCloserEndpoint` accepts only a fictional owned agent/call, function
`ra_call_control`, stage `EXTENSIONTRANSFER` and destination **25003**. It maps
that deployment destination to the existing `SIM_CLOSER` semantic fixture.
`value` remains call identity; `status=RAXFER` remains a disposition field.
`val=RAXFER`, 25002, wrong ownership/stale calls, invalid status and duplicate
requests are rejected. Accepted/rejected/unknown outcomes are tested.

Responses use an explicitly fictional `lab_schema: 1`. They are NOT claimed to be
the deployed VICIdial wire grammar. Acceptance reports neither answered nor caller
connected. Handoff stays **pending**, and no live disposition is submitted. The
separate 25003 Local-channel probe proves only that the lab endpoint can answer
and emit audio; it is not a native VICIdial transfer or production route proof.
Existing refusal, withdrawal, ambiguous outcome, disposition and independent
cleanup regression tests remain in force.

## Exact isolated commands

The historical compiled container below explicitly uses its own verified
`/usr/lib/asterisk/modules` layout via `MEDICARE_LAB_MODULE_DIR`. This is not the
Ubuntu server layout. The persistent acceptance runner now defaults to the
administrator-confirmed `/usr/lib/x86_64-linux-gnu/asterisk/modules` and supports
an explicit reviewed `--module-dir`; neither runner searches alternate build
artifacts. Do not run or rebuild this historical matrix for the startup repair.

On the existing isolated development Docker host, from the checkout (not on the
production dialer), reuse the existing Python baseline image. Building installs
Asterisk only inside a new disposable image, never on the running server. If the
baseline image is unavailable, obtain the approved local image first; do not
substitute the active PBX as a test instance.

```bash
docker image inspect voicebot-linux-playout:py31214 >/dev/null
docker build -t medicare-native-lab:asterisk18.10 \
  -f deploy/native-lab/Dockerfile deploy/native-lab

docker run --rm --name medicare-native-acceptance \
  --network none --read-only --tmpfs /tmp:exec \
  --user 10001:10001 --cap-drop ALL --security-opt no-new-privileges \
  --cpus 2 --memory 2g --pids-limit 256 \
  --env MEDICARE_NATIVE_LAB=1 \
  --env MEDICARE_LAB_MODULE_DIR=/usr/lib/asterisk/modules \
  --mount "type=bind,source=$PWD,target=/app,readonly" \
  medicare-native-lab:asterisk18.10 \
  python3.12 scripts/verify_native_asterisk.py > native-acceptance.json

docker run --rm --network none --read-only --tmpfs /tmp \
  --mount "type=bind,source=$PWD,target=/app,readonly" \
  medicare-native-lab:asterisk18.10 \
  python3.12 -m unittest discover -s tests -p test_native_lab.py -v

docker run --rm --network none --read-only --tmpfs /tmp \
  --mount "type=bind,source=$PWD,target=/app,readonly" \
  medicare-native-lab:asterisk18.10 \
  python3.12 scripts/verify_audiosocket_interop.py > loopback-regression.json
```

No `-p`, host networking, host `/etc/asterisk`, host UNIX control socket, service
restart/reload or SIP credential mount is permitted. The archive is pinned to
SHA-256 `6bf59b8ef05c3c245c36d3e1916e843891d6af716e951a1c32453fc16e70eb12`.
The Python baseline image/dependency lock is reused, not reinstalled on the server.

## Manual acceptance gates

| Test | Pass | Fail / stop |
| --- | --- | --- |
| Isolation | Non-root, only lo, no host sockets/ports, private contexts | Any production include, SIP peer, external interface or protected port |
| Version/modules | Asterisk 18.10.0; app/res AudioSocket loaded in private instance | Different version or missing modules |
| 79791 | Private dialplan resolves to AudioSocket; UUID matches gateway | Any route to 77777 or an occupied service |
| Media input | Captured 8k mono PCM; 660 Hz energy >20%, RMS >30 | Missing/incorrect-rate/near-silent input |
| Media output | Captured 8k mono PCM; 440 Hz energy >20%, RMS >30; captured/transmitted PCM energy 0.98–1.02 | Missing/incorrect-rate/near-silent or truncated bot output |
| Final playback | Core consumes all expected completion inputs: 2 opt-out, 3 refusal, 6 handoff | Script overtakes completion or terminal audio is cut off |
| Stop/refusal | DO_NOT_CALL / NOT_INTERESTED; no handoff request | Consent inferred or handoff requested |
| 25003 endpoint | Private tone endpoint captured at 880 Hz, >20% energy, RMS >30 | Wrong endpoint or attempted trunk/customer connection |
| Mock transfer | 25003 accepted only with owned fictional call; acceptance stays pending | `val` alias assumed, wrong destination/owner accepted, invented completion |
| Cleanup | Zero active channels and capacity reservations; all resources completed | Leaked channel, task, model client, queue or ownership |

The script automatically enforces these media, isolation and cleanup checks; review
the JSON manually for the expected outcomes and completion counts. All synthetic
recordings are temporary. No natural-language recognition accuracy, human
audibility, actual-agent answer or real DNC persistence is implied.

## Administrator configuration review — no changes authorized

Before any separately authorized native server lab:

1. Supply sanitized **actual context names**, wildcard pattern/priority, includes,
   caller-ID matching and resolved execution chain for 79791→77777 and 25003.
   Use read-only `dialplan show 79791@ACTUAL_CONTEXT` and
   `dialplan show 25003@ACTUAL_TRANSFER_CONTEXT` after replacing placeholders.
   Do not paste SIP secrets, registration strings or API credentials.
2. Inventory the owners/processes behind 9021–9023 and reserve Lisa 8380. Review
   loopback/private media host placement; select a new endpoint only after checking
   availability. Ephemeral container ports are not production port allocations.
3. Approve a distinct test context with no inclusion from customer ingress or
   production transfer contexts. Define who supplies the UUID, answer state,
   ownership and lifetime. Prove caller-only media and bot echo isolation.
4. Decide the eventual 79791 migration explicitly: preserve existing wildcard and
   77777 routing until owner-approved cutover. Review exact-match precedence,
   include search order and fallthrough. A private lab success does not validate
   overriding the live wildcard. No ready-to-apply live override is supplied.
5. For VICIdial 2.14-934a build 250103-0843, obtain deployed API source/version and
   redacted response fixtures for transfer/hangup/disposition success, rejection,
   stale call, timeout-after-execution and duplication. Confirm `status` versus
   any build-specific `val` behavior rather than treating them as aliases.
6. Verify 25003 ownership, closer/in-group mapping, agent availability, native
   remote-agent call identity, answered/bridged evidence, consent revision,
   observation-gap reconciliation and disposition ordering/idempotency. Existing
   wildcard transfer context alone is insufficient. No independent SIP REFER is
   substituted for VICIdial-native transfer.
7. Approve lab isolation, resource budget, privacy, provider licensing, calling
   authorization, durable DNC and rollback. Production activation remains blocked.

## Rollback

The test runner closes its own process/tasks; `--rm` removes the disposable
container and tmpfs. If interrupted, stop only the explicitly named lab container:

```bash
docker inspect medicare-native-acceptance --format '{{.Config.Image}} {{.HostConfig.NetworkMode}}'
# Proceed only if this shows the lab image and network mode "none":
docker stop --time 10 medicare-native-acceptance
```

Do not run `pkill asterisk`, `systemctl restart asterisk`, a production `core stop`,
or dialplan reload. No server rollback is necessary because no server configuration
is changed. To remove local source changes after review, revert only the dedicated
lab change set once committed; do not reset the working tree or remove the
pre-existing untracked `tests/test_lab_service.py`. The earlier simulator remains
available; retain the completion-order fix even when excluding native lab files.

Exact results are recorded in [validation.json](validation.json).

Final verification on December 3, 2026:

* Windows: **291 Python tests passed**, 124.109 s; external DNS/connect blocked.
* Ubuntu 22.04.5 / Python 3.12.14: **291 Python tests passed**, 77.933 s,
  networking disabled. All 288 baseline tests plus three new tests retained.
* All **six JavaScript suites** and **six browser parity tests** passed.
* Actual isolated Asterisk 18.10.0: **three native scenarios passed**, with
  captured input/output audio and separate 25003 synthetic endpoint verification.
  Every run ended with zero active channels and zero capacity reservations.
* Final loopback matrix: **48 sessions passed** (opt-out/refusal/handoff at 1/5/10
  sessions) with both synchronization conditions required.

The report preserves intermediate failures: the old completion-ordering regression,
the consumption-only delayed-listening regression, and two Windows deadline
failures during an earlier simultaneous cross-platform run. Final sequential
regressions and resource-limited native/matrix verification passed after the
complete synchronization fix. No timeout was increased. These measurements do
not establish production capacity or native VICIdial transfer success.

## Changed files

| File | Purpose |
| --- | --- |
| telephony/session.py | Track the real listening generation; expose a consumed-completion plus listening predicate for test orchestration |
| telephony/simulator.py | Advance scripted turns only at that boundary |
| telephony/diagnostics.py | Include listening generation in failure evidence |
| telephony/native_lab.py | One-shot loopback gateway reusing existing services, plus explicit mocked 25003 contract |
| scripts/verify_native_asterisk.py | Guarded native instance, private routes, synthetic recordings, assertions and cleanup |
| tests/test_native_lab.py | Delayed completion/listening regression, UUID rejection/cleanup, 25003 contract checks |
| deploy/native-lab/Dockerfile | Disposable pinned Asterisk build; no host installation |
| deploy/native-lab/routing-review.json | Supplied routing collision and protected-port evidence, with missing details left unknown |
| deploy/native-lab/README.md | Architecture, manual acceptance, review and rollback |
| deploy/native-lab/validation.json | Exact measurements and verification boundaries |

No browser, shared conversation engine, voice, Stable/Quiet profile, systemd unit
or existing Asterisk template is modified.
