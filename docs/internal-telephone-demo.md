# Voicebot: isolated 90-second telephone demonstration

This is an opt-in composition of the existing ConversationSession, authenticated
AudioSocket gateway, call ownership registry, fictional suppression store and
independent call observer. It does not change the browser defaults, deployed
gateway, Asterisk, VICIdial, AMI, SIP peers, ports or extension configuration.
Lisa remains the bot; Helena is the voice. Customer calling is not enabled.

## Behavior

The internal profile discloses Lisa's AI identity and asks permission in one
brief introduction. After explicit permission it asks the existing Medicare A/B
question, then age, then explicit permission for a **simulated** handoff. Unclear
answers repeat or clarify the current question. A guessed age or volunteered
coverage/age before permission cannot skip a consent gate. Refusal, withdrawal
and opt-out retain precedence. Answers do not constitute eligibility findings.

`helena_services(server_side_key)` reuses Nova-3 and the existing streaming Helena
manager at 1.15x, with the existing Edge fallback. This factory does not connect
until used by an admitted session. No credentials are stored in these files.
The local acceptance utility instead uses scripted STT and synthetic tone TTS;
its output is explicitly not an acoustic recognition or voice-quality verdict.

The absolute monotonic deadline starts immediately after authenticated session
admission, before provider/session initialization. It includes introduction,
listening, generation, clarification and playout. Input or interruptions never
reset it. At 90 seconds the bot output gate closes, its AudioSocket writer closes,
generation is cancelled and independent resource cleanup runs. There is no
extra spoken farewell after the deadline. Cleanup has its own bounded waits;
these do not permit more bot audio. Caller disconnect also cancels pending work.
As with all asyncio timers, actual callback dispatch depends on OS scheduling;
the output gate independently refuses output once the deadline has elapsed.

## Handoff evidence and ownership

The stages are requested, accepted, connected, completed. Accepted is only the
mock adapter's acknowledgment. Connection requires independently normalized,
call/attempt-correlated answer events for both owned legs and simultaneous
membership in the same bridge. Unknown, late, wrong-owner or incomplete evidence
cannot authorize detachment. The bot remains listening while a handoff is pending,
so withdrawal can cancel it. Early connection observations are also handled when
they arrive before the terminal-response waiter starts.

Only after verified connection does the policy close **its own** media writer.
Completed additionally requires bot/provider and gateway resource cleanup.
It never submits a caller/closer hangup. Call ownership remains reserved until an
independently observed caller termination, or explicit unknown-outcome quarantine;
closing bot media is not evidence that the human call ended. Use the composition's
`release(call_id)` after observed termination, not a media-EOF assumption.

The existing same-origin dialer return destination is unchanged. The old private
SIP route leaves AudioSocket before dialing the return destination; that topology
does not prove connection-before-bot-detachment. This change deliberately uses
mocked call control and a separate loopback participant PCM bridge to verify the
new policy. It does **not** modify that SIP route or claim native PBX/VICIdial
success. A real deployment needs an administrator-approved, independently owned
bot media leg and correlated answer/bridge evidence before this policy can be
attached to a native adapter.

## Run local acceptance

From the repository root, using the already installed development environment:

```powershell
.\.venv\Scripts\python.exe -m scripts.verify_internal_telephone_demo --real-deadline
```

Equivalent command in an authorized isolated Ubuntu checkout:

```bash
.venv/bin/python -m scripts.verify_internal_telephone_demo --real-deadline
```

This opens only ephemeral loopback listeners. It uses fictional identities,
single-use AudioSocket admission, mocked control and a temporary fictional
suppression database. It does not contact speech providers, Asterisk or a dialer,
use deployment credentials, submit dispositions or restart services. No existing
database is reset. The test-owned temporary database is removed during cleanup.

Allow about two minutes with `--real-deadline`; omitting that flag skips the one
90-second wall-clock test and still exercises shortened deadline fault tests.
Every run writes a fresh timestamped JSON report under `scratch/`; `--report`
can select another **new** path. Existing reports are never overwritten. A failed
assertion produces a nonzero exit and cannot be labeled accepted. Reports contain
test names, timings and synthetic metrics, not provider keys or admission tokens.

Required passes:

- One AI disclosure, permission, coverage, age, explicit simulated-handoff consent.
- Unclear/conditional input cannot grant consent or skip a question.
- Refusal and durable fictional opt-out; withdrawal while waiting beats late proof.
- Provider initialization, generation and conversation work are cancelled at the
  same absolute deadline; caller hangup cancels work immediately.
- Acknowledgment alone does not disconnect Lisa; duplicate requests are rejected.
- Failed/unknown handoffs never become connected/completed.
- Independent two-way PCM payloads match before and after bot cleanup, with no
  additional bot frames/STT sends or caller/closer hangup requests.
- All bot capacity is released; independent call ownership is released only after
  observed caller termination. No live control or native verification claim.

## Limits and manual follow-up

Local verification for this patch:

- Full Python discovery: 525 tests, 523 passed and two skipped. These include all
  six browser transport parity tests. One skip is the Linux-only UNIX control
  socket test on this Windows host; the other is the opt-in 90-second test.
- A separate real-deadline acceptance run passed all 21 then-defined focused
  tests. Bot media stopped at **90.000 seconds**, generation was cancelled, all
  provider streams closed, and active/pending/provider/queue capacity was zero.
- The final focused run adds the terminal-waiter/deadline ordering regression:
  22 collected, 21 passed, with the separately verified 90-second test skipped.
- Eight JavaScript suites passed. Python syntax and diff whitespace checks passed.
- Independent loopback media matched byte-for-byte in both directions: three
  frames each before detachment and 30 each after detachment (8 kHz mono PCM16LE,
  320 bytes/frame). There were zero caller/closer hangup requests and no further
  bot output frames or STT sends. Bot session, playout, TTS, control and STT cleanup
  all completed. This is mocked-bridge evidence, not a native transfer result.

Reports are in `scratch/internal-demo-final-regression.log` and timestamped
`scratch/internal-telephone-demo-*.json`. Earlier failed development reports are
retained rather than overwritten. The final focused report is
`internal-telephone-demo-20261207T222528022744Z.json`; the complete wall-clock report
is `internal-telephone-demo-20261207T222258204045Z.json` (UTC filename timestamps).

The local harness uses actual loopback TCP, AudioSocket framing and paced PCM
playout but scripted recognition and a test-only PCM bridge, not SIP/RTP. It does
not establish live microphone intelligibility, provider latency, physical
interruption quality, native bridge continuity or actual VICIdial handoff.

For a separately authorized physical/native test, use only fictional dialogue and
reserved internal participants. Independently record answer/bridge/leave/hangup
events and directional media. Confirm both parties can hear alternating phrases
after Lisa stops, that Nova-3/TTS close, and that the human call outlives the bot's
90-second deadline. Test refusal, opt-out, ringing withdrawal, failed connection
and caller hangup. Stop on uncertain ownership, missing cleanup, event gaps or
unexpected routing. Do not substitute a transfer ACK or audio energy for semantic
and connection evidence. Do not attach this mock observer to production.

## Rollback

No running service is changed by this work. Stop the local acceptance process if
needed; its teardown closes only its own sockets, tasks and temporary store.
Keep reports for review. The new profile is off by default. Continue using the
existing browser/gateway launchers to retain their previous behavior. If removing
the implementation, revert only the reviewed patch for the eight files listed in
the implementation report; do not reset unrelated working-tree changes or any
server directory. No deployment, service restart, Git commit or push is automatic.
