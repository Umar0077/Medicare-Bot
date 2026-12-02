# Isolated synthetic lab acceptance plan

PLAN ONLY. Nothing below authorizes network adapters, telephony activation,
calls, API submissions or deployment in this review. The current build cannot
enable production call control. A separately approved implementation and lab
scope must precede stages that interact with Asterisk/VICIdial.

## Entry gates

1. Administrator evidence checklist is reviewed; exact modules, target API
   handler, media topology, available-agent subset, native route/context and
   outcome ownership are resolved. Unknowns affecting safety block progression.
2. Written scope names an isolated clone/lab, synthetic accounts, allowed
   operations/destinations, test owner, observation method and stop authority.
   Production dialers, customer routes and PSTN trunks are unreachable. Any
   external provider access requires separately approved synthetic data/licensing.
3. Calling authorization, voice/provider entitlement, privacy/security and durable
   DNC requirements are resolved for the proposed scope, or an explicitly signed
   lab-only restriction replaces the relevant production capability. No implied
   exception permits real traffic.
4. Network adapters are separately implemented/reviewed with authenticated ingress,
   least privilege, fixed allowlists, no generic commands, idempotency and
   reconciliation. The current disabled adapter is not bypassed.
5. Linux clean-build gate below passes using approved artifacts. Baseline browser
   source/settings remain unchanged and rollback artifacts are available locally.

For every case record test ID, fixture/hash, versions, configuration hash,
correlation IDs, monotonic event/dispatch timeline, expected and actual outcome,
resource counters, observer and pass/fail. Synthetic recordings require retention
approval. Never label a socket write or drain as caller audibility.

## Pass/fail matrix

| ID | Test | Pass criteria | Fail / stop criteria |
|---|---|---|---|
| L01 | Offline reproducibility on target Linux | Approved Python/environment rebuilt from pinned artifacts; pip check succeeds; required hashes match; entire existing regression set plus new tests passes | Missing/mismatched models, unresolved native libs or any regression |
| L02 | Disabled mode and network isolation | Imports start no listener; every external activation attempt remains rejected until separately reviewed; forbidden endpoints unreachable | Unexpected listener, external connection or routable production destination |
| L03 | Module/format validation | Installed app/resource modules match evidence; 8 kHz PCM16LE mono wire contract confirmed, 16 kHz/512-sample internal blocks | Merely inferring modules from major version; wrong rate/endian/channels |
| L04 | Framing/handshake | Every split/coalesced valid frame parses exactly once; malformed/oversize/duplicate/unmatched input rejected; expected identity authenticated | Cross-session binding, unbounded buffering, malformed media treated as speech |
| L05 | Admission and ownership | Only explicitly available fictional/lab agents admitted; one owner per call/agent; configured active/pending/provider/global queue limits enforced | Allocating all 49 by assumption, duplicate owners, stale cleanup releasing a replacement call |
| L06 | Initialization/idle deadlines | Default 5 s initialization and 30 s idle limits produce bounded failure; release follows independent cleanup, with scheduler tolerance documented (local target +250 ms) | Indefinite wait or false successful outcome; adjust limits only by reviewed measurement |
| L07 | Both conversation modes | Exactly one Bot-First intro after readiness; User-First silent until valid input; reset/stale readiness/reconnect match browser baseline | Duplicate intro, early speech, wrong consent progression or browser behavior change |
| L08 | Media conversion and decode | Reference fixture conversion matches; no unintended clipping; bounded decode/framing; corrupt, empty and fallback-chime output produces explicit technical failure | Chime/empty output counted as spoken disclosure/consent or decode error masked |
| L09 | Pacing/cancellation | 20 ms nominal frame schedule, bounded queue, no catch-up burst; one completion per generation; cancelled queued generations never reach dispatch | Duplicate completion, obsolete dispatch after cancellation check, capacity leak |
| L10 | Scheduler under lab load | Record real p50/p95/p99 delay and oldest queue age; proposed gate p95 lateness <=20 ms, p99 <=40 ms at 1/5/10 sessions | Exceeded agreed gate, catch-up bursts or unbounded age; virtual-clock numbers do not satisfy this test |
| L11 | Caller-only/mixed audio | Topology proves intended caller input; bot/closer/background speech cannot positively confirm consent; mixed/ambiguous audio pauses progression | Positive consent inferred from unknown speaker or bot echo; no guessed speaker identity |
| L12 | Withdrawal races | Before request, during announcement and during delayed handoff: pending audio/actions cancel, consent latches off and no new transfer starts | Later ack/event clears withdrawal/DNC or causes new action |
| L13 | Native contract fields | Version-matched value/status/val behavior demonstrated with synthetic lab data; request binds current PBX/native call/agent and allowed route | Silent alias substitution, wrong call, transcript-derived destination or superseded closer |
| L14 | Handoff acknowledgment/evidence | Ack stays pending; only correlated intended closer answer AND caller connection for same attempt verifies handoff | Success from ack, bridge entry alone, wrong/old event, media EOF or cleanup |
| L15 | Handoff failures/gaps | Reject/failed => explicit failure; timeout/gap => unknown; default 5 s timeout and no blind retry; reconciliation required | Unknown converted to success, duplicate action, missing events ignored |
| L16 | Native disposition | Approved exact codes, writer and timing; duplicate idempotency; conflict handled explicitly; DNC cannot be erased | RAXFER interpreted as completion, conflicting last-writer-wins or real disposition submission outside scope |
| L17 | Termination ownership | Bot/auxiliary hangup does not invent caller hangup; actual caller event ends intended leg; AI cleanup preserves call ownership until supervisor release | Wrong leg/call ended, orphaned ownership, EOF overwriting stronger caller evidence |
| L18 | Independent cleanup faults | Fail/timeout each STT/TTS/task/decoder/resampler/media/queue/control/registry/journal close in turn; remaining closes attempted within configured 1 s each (+250 ms scheduling target); cleanup failure reported separately | One failure suppresses other cleanup, stale task holds completed ownership or cleanup rewrites verified outcome |
| L19 | Concurrency and soak | 1 then 5 then 10 explicitly available lab sessions; repeat 100 lifecycle cycles; zero owner/provider/queue reservations after every cycle; no cross-session data | Leak, collision, changed Stable behavior or increased admission based only on inventory |
| L20 | Durable DNC | Synthetic opt-out persists across process restart/retry and prevents subsequent admission through the approved authority | Bounded in-memory/JSONL journal used as sole suppression authority |
| L21 | Browser physical acceptance | Actual /test rendered; correct device verified; audible intro, quiet/slow speech, interruption, reset, opt-out and both modes pass with synthetic speech | Visual/device/audibility failure or relying only on DOM mocks / playback ack |
| L22 | Safe stop/recovery | Operator stop blocks new admission and closes owned resources; partial operations reconcile as unknown; verified history/DNC retained | Automatic replay of unresolved transfer/disposition or uncontrolled restart traffic |

L10 thresholds are proposed lab gates, not measured guarantees. Agree stricter
requirements before running; changing a threshold after a failure requires
explicitly documented review. For L19, measure RSS after warmup and final cleanup;
proposed bound is <=10% growth across 100 cycles with no monotonic residual trend.
Native model/cache retention must be distinguished from leaks.

## Sequence and stop conditions

Run L01–L09 with fake providers and isolated media first. Validate authentication,
observation and correlation before enabling any separately approved native lab
operation. Run failure/withdrawal cases before success demonstrations. Scale
1 -> 5 -> 10 only after the previous level passes; inventory size is not capacity.

Immediately stop on real participant data, unexpected external traffic, wrong
destination/call ownership, consent/DNC failure or unbounded resources. Preserve
sanitized evidence, block new admission and reconcile uncertain outcomes. Do not
retry a native operation just because a response was lost. Restart testing only
after the defect and evidence are reviewed.

Completion requires signed case results, remaining limitations, rollback/stop
verification and explicit approval of the next scope. Passing the isolated lab
does not authorize production calling.
