# Helena internal-demo release audit — December 8, 2026

Base: `362f3aa`. This is the authoritative packaging review for the current local
working tree. The other four Helena documents retain historical measurements and
physical acceptance instructions; their older test counts are not this release's
verification result.

## Findings and fixes

`362f3aa` committed ten existing files but omitted all 15 new Helena files.
In particular, `main.py` conditionally imports `voicebot.demo_tts`, and three
committed test modules import `ws_test_support`. Those imports fail on a checkout
containing only that commit. Include all 15 files, not just the launcher.

Disclosure had also been removed from greetings, identity/purpose answers,
recovery and demo normalization. Restored transparent disclosure: the established
non-demo templates say "an automated assistant"; Helena says "your AI assistant".
The current demo introduction is:

> Hi, this is Lisa, your AI assistant with Low Insurance Cost Medicare. How are you today?

Conversation state/permission fixes, short acknowledgments, refusal/withdrawal/
opt-out precedence, Nova-3, Helena 1.15x, continuous streaming, 80 ms initial
lookahead, cancellation and numeric diagnostics are retained. No acceptance
assertions or recorded protocol snapshots were weakened or rewritten.

## File and import review

- Runtime: `voicebot/demo_tts.py` supplies configuration, streaming WAV output,
  provider connection reuse, speed-aware caching, bounded errors/cancellation and
  optional pre-audio Edge fallback. Credentials are supplied server-side.
- Launcher: `scripts/run_helena_demo.py` sets the demo opt-in before importing the
  app and binds only to `127.0.0.1:8381`, with reload disabled.
- Tools: the two preview/benchmark modules use fictional text, existing server-side
  configuration and ignored scratch output. They do not execute on import.
- Tests: three Python Helena modules, the bounded WebSocket helper/deadline module
  and two JavaScript harnesses are included. Existing fixture/helper imports are
  tracked already; all tests are discovered with `-s tests`.
- Documentation: all four historical Helena reports were reviewed; this file
  supplies the current release verdict and exact staging manifest.

A fresh local Git export of `362f3aa`, overlaid only with the 18 reviewed source/
test/documentation files, successfully imported the app, demo provider, launcher
and both tools, and discovered all 500 Python tests. It used fictional environment
keys and did not connect to providers or start a server. This validates source
import closure, not full execution without separately provisioned dependencies,
model assets or server-side credentials. These remain external to Git as intended.
No new package installation was needed; httpx/uvicorn/FastAPI and their existing
dependencies cover the new modules.

## Publishing safety

The original 15 files plus the three disclosure corrections were reviewed, along
with all ten files in `362f3aa` (25 distinct paths before this report). The final
manifest below contains source, tests and Markdown only. No recordings, model
files, raw diagnostic reports, `.env`, credential files or private key files are
included. Literal fixture keys are fictional. Numeric timings in the documents
are explicitly synthetic test evidence, not participant recordings or raw logs.

Local configured secret-value matching and private-key/API-token pattern checks
found no embedded secrets in the reviewed release scope. `.env`, scratch reports,
recordings and generated WAV/MP3 previews are ignored. This is a review of this
release and its preceding commit, not a certification of every historical Git
object. Avoid `git add .`, `git add -A` and force-adding ignored output.

No telephony/deploy files changed. Recovered gateway SHA256 remains
`03072d29c16c3cacd4e199066c0953bf3baddca5208dfa967b5a84d3c4fbc0a5`.
No production service, route, admission, AMI, transfer or disposition changes.

## Exact staging and commit procedure

Run these commands yourself from the repository root after reviewing the diff.
Nothing has been staged, committed, pushed or deployed by this audit.
The list is **15 formerly omitted files + 3 tracked disclosure corrections + this report**.

```powershell
$releaseFiles = @(
  'voicebot/config.py'
  'voicebot/response_generator.py'
  'voicebot/state_machine.py'
  'voicebot/demo_tts.py'
  'scripts/run_helena_demo.py'
  'scripts/preview_helena.py'
  'scripts/benchmark_helena_speed.py'
  'tests/test_helena_conversation.py'
  'tests/test_helena_demo.py'
  'tests/test_helena_listening.py'
  'tests/test_ws_deadlines.py'
  'tests/ws_test_support.py'
  'tests/helena_jitter_ui.cjs'
  'tests/helena_listening_ui.cjs'
  'docs/helena-internal-demo.md'
  'docs/helena-listening-review.md'
  'docs/helena-performance-review.md'
  'docs/helena-final-acceptance.md'
  'docs/helena-release-audit.md'
)
$unexpected = @(git diff --cached --name-only | Where-Object { $_ -notin $releaseFiles })
if ($unexpected.Count) { throw 'Unrelated staged files exist. Review them before committing.' }
git add -- $releaseFiles
if ($LASTEXITCODE -ne 0) { throw 'Staging failed.' }
$staged = @(git diff --cached --name-only)
if (Compare-Object ($releaseFiles | Sort-Object) ($staged | Sort-Object)) {
  throw 'Staged files differ from the reviewed manifest.'
}
git diff --cached --check
if ($LASTEXITCODE -ne 0) { throw 'Staged whitespace check failed.' }
git diff --cached --stat
git diff --cached -- $releaseFiles
# After reviewing the displayed diff:
git commit -m "Complete Helena internal demo release and restore AI disclosure"
```

Do not add the generated matrix-result JSON files or anything under scratch.
The corrected shared source restores established identity wording; it does not
activate the demo for other services. Ordinary starts retain their existing voice.

## Local verification and limitations

Current working-tree results:

- Python syntax: all 144 tracked/new Python files parsed successfully.
- Full Python regression: **500 tests in 263.441 seconds; 499 passed, one skipped**.
  The skip is the existing Linux-only private UNIX control-socket test on Windows.
  No excluded tests, hangs or failures.
- All eight JavaScript suites passed, including the 80 ms jitter/cancellation
  checks and microphone diagnostics tests.
- All 21 Helena-focused Python tests passed separately.
- Fresh Git export plus reviewed source additions: app/tool imports and all 500
  test discoveries passed with fictional keys, without copying the local `.env`.
- Final manifest: 19 text files; no credentials, personal recordings or private
  raw diagnostics found. Generated reports remain outside the manifest.

The ignored log is `scratch/helena-release-regression.txt`. Intentional simulated
failure-report fixtures print `FAIL` after the successful unittest summary; those
are tested failure cases, not regression failures. Historical performance numbers
in the other documents were not remeasured during this packaging audit.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v -s tests
Get-ChildItem tests/*.cjs | ForEach-Object { node $_.FullName }
.\.venv\Scripts\python.exe -m scripts.run_helena_demo
```

Open http://127.0.0.1:8381/test only for authorized fictional internal testing.
See [the consolidated physical procedure](helena-final-acceptance.md) for matched
Stable/Quiet testing and review/PTT use around competing speakers. Physical noise
acceptance, reliable hands-free speaker discrimination and real-customer readiness
are not implied by release packaging. Stop only the demo terminal with Ctrl+C.
No deployment or external provider tests were required for this packaging audit.
