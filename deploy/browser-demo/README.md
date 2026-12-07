# voicebot: one source repository, isolated browser runtime

Lisa is the bot; Helena is its selected voice. This package preserves release
`59110c2` and adds deployment isolation only. No conversation, TTS, microphone,
STT, telephony or recovered gateway source is changed.

| Path | Role |
| --- | --- |
| `/opt/medicare-lab/source/voicebot` | The **only maintained server Git repository**; all future source updates go here. |
| `/opt/medicare-lab/runtime/voicebot-browser-demo/releases/<revision>-<timestamp>` | Read-only source export, independent venv and model assets; no Git repository. |
| `/opt/medicare-lab/runtime/voicebot-browser-demo/current` | Selected browser release. |
| `/opt/medicare-lab/voicebot` | Frozen existing gateway runtime, including its recovered source, credentials and venv. Never pull, edit or delete it during this procedure. |
| `/opt/medicare-lab/helena-demo-59110c2` | Frozen reviewed reference/rollback artifact, not a second maintained development repository. |
| `/etc/voicebot-browser-demo/credentials` | Root-only copies of approved demo credentials; original credentials remain untouched. |

The live gateway and internal gateway import `voicebot.session`, `voicebot.tts`,
`voicebot.stt`, configuration, models and telephony lifecycle modules from their
original project tree. Updating that tree can change later calls without a
service restart. Therefore this procedure does not consolidate by moving or
overwriting that tree. Existing frozen Git metadata is retained for recovery.

The new launcher imports the same `main:app` and shared engine from its own
release. It selects the existing browser demo profile: Aura-2 Helena, 1.15x,
Nova-3, streaming, 80 ms initial playback cushion, listening improvements,
diagnostics and AI disclosure. `scripts.run_helena_demo` remains a compatibility
alias. The project name and maintained source are `voicebot`.

## Reviewed local publication (manual)

These commands intentionally require an administrator to publish the reviewed
change. No commit, push or server deployment has been executed by the assistant.
Run from the Windows repository after reviewing the diff:

```powershell
git diff -- scripts/run_helena_demo.py
git add -- scripts/run_helena_demo.py scripts/run_browser_demo.py deploy/browser-demo/README.md deploy/browser-demo/voicebot-browser-demo.service deploy/browser-demo/healthcheck.py tests/test_browser_demo_bootstrap.py
git diff --cached --stat
git diff --cached --check
git commit -m "Prepare isolated voicebot browser runtime with one canonical source"
New-Item -ItemType Directory -Force scratch | Out-Null
git bundle create scratch/voicebot-browser-release.bundle HEAD
git bundle verify scratch/voicebot-browser-release.bundle
git rev-parse HEAD
scp scratch/voicebot-browser-release.bundle root@65.108.15.117:/root/voicebot-browser-release.bundle
```

The bundle contains committed source/history, not `.env`, venvs, models,
recordings or untracked localhost changes. Before committing, include any newly
reviewed runtime changes in the **same** repository; do not leave required files
untracked. Optional upstream publication is a separate administrator action:
`git push origin HEAD`. This procedure also works with the bundle alone.

## Single Ubuntu deployment procedure

Use an authorized root shell. This is a first-install procedure; it fails if the
new source/runtime/credential paths or service already exist. It neither updates
nor restarts existing telephone/browser services. Reserve localhost **8381** for
this new browser demo. If it is occupied, identify its owner and stop here; do
not kill it or stop an unidentified service. Leave ports 8380 and 9021–9025 alone.

First set the two approved **file paths** below. Each file must contain only its
API key. The same source file can be used for both if the approved key permits
STT and TTS. Do not put key values in commands, Git, shell history or this file.
For credentials currently in a `.env`, an administrator must securely prepare
root-owned 0600 key-only files outside Git; do not copy the whole `.env` into the
new runtime. Existing credentials must not be edited or moved.

The protected-service inventory below automatically captures every currently
running systemd service, so no guessed gateway unit names are needed. Compare
the relevant telephone, browser, Asterisk and dialer units after activation;
unrelated timer-driven service changes can be reviewed separately.

```bash
set -euo pipefail
umask 077
export STT_KEY_FILE=/REPLACE/approved/key-only-file
export TTS_KEY_FILE=/REPLACE/approved/key-only-file
test "$(id -u)" = 0
REVIEWED=/opt/medicare-lab/helena-demo-59110c2
FROZEN=/opt/medicare-lab/voicebot
SOURCE=/opt/medicare-lab/source/voicebot
RUNTIME=/opt/medicare-lab/runtime/voicebot-browser-demo
CREDS=/etc/voicebot-browser-demo/credentials
UNIT=/etc/systemd/system/voicebot-browser-demo.service
BUNDLE=/root/voicebot-browser-release.bundle
STAMP=$(date -u +%Y%m%dT%H%M%S%NZ)
BACKUP=/var/backups/voicebot-consolidation/$STAMP
test -d "$REVIEWED" && test -d "$FROZEN" && test -f "$BUNDLE"
test ! -e "$SOURCE" && test ! -e "$RUNTIME"
test ! -e /etc/voicebot-browser-demo && test ! -e "$UNIT"
test -z "$(systemctl show voicebot-browser-demo.service -p FragmentPath --value)"
"$REVIEWED/.venv/bin/python" -c 'import sys; assert sys.version_info[:3] == (3,12,14)'
for keyfile in "$STT_KEY_FILE" "$TTS_KEY_FILE"; do
  test -f "$keyfile" && test ! -L "$keyfile"
  test "$(stat -c '%U:%G:%a' "$keyfile")" = root:root:600
done
"$REVIEWED/.venv/bin/python" - <<'PY'
import socket
with socket.socket() as s:
    s.bind(('127.0.0.1',8381))  # abort if occupied; never displace its owner
PY

# Check available storage for two complete backups, models and a new venv.
du -sh "$FROZEN" "$REVIEWED"
df -h /var/backups /opt/medicare-lab
install -d -m 0700 "$BACKUP"
systemctl list-units --type=service --state=running --no-legend --plain |
  awk '{print $1}' > "$BACKUP/protected-units.txt"
while read -r unit; do
  systemctl show "$unit" -p Id -p MainPID -p NRestarts
done < "$BACKUP/protected-units.txt" > "$BACKUP/services.before"
ss -ltnp > "$BACKUP/listeners.before"

# Full working trees, including ignored/uncommitted files and original secrets.
# Keep these archives root-only, outside Git. Do not upload them.
tar --acls --xattrs -cpf "$BACKUP/existing-trees.tar" -C /opt/medicare-lab voicebot helena-demo-59110c2
sha256sum "$BACKUP/existing-trees.tar" > "$BACKUP/existing-trees.sha256"
sha256sum -c "$BACKUP/existing-trees.sha256"
# A changing-file tar error is a STOP condition. Do not stop a gateway to work
# around it. This is a file backup, not a transactional database snapshot.

# One canonical source checkout, populated from the reviewed local commit.
install -d -m 0755 /opt/medicare-lab/source
git init "$SOURCE"
git -C "$SOURCE" bundle verify "$BUNDLE"
git -C "$SOURCE" fetch "$BUNDLE" HEAD
git -C "$SOURCE" checkout -b internal-browser-demo FETCH_HEAD
REV=$(git -C "$SOURCE" rev-parse HEAD)
test -z "$(git -C "$SOURCE" status --porcelain)"
test -f "$SOURCE/scripts/run_browser_demo.py"
# Retain the existing approved upstream without printing its URL.
if UPSTREAM=$(git -C "$REVIEWED" remote get-url origin 2>/dev/null); then
  git -C "$SOURCE" remote add origin "$UPSTREAM"
fi
printf '%s\n' "$REV" > "$BACKUP/source-revision.txt"

if getent passwd voicebot-demo >/dev/null; then
  echo 'STOP: voicebot-demo account already exists; review its ownership first' >&2
  exit 1
fi
useradd --system --user-group --home-dir /var/lib/voicebot-browser-demo --shell /usr/sbin/nologin voicebot-demo
install -d -m 0755 "$RUNTIME" "$RUNTIME/releases"
RELEASE="$RUNTIME/releases/$REV-$STAMP"
install -d -m 0755 "$RELEASE"
git -C "$SOURCE" archive "$REV" | tar -x -C "$RELEASE"
test ! -e "$RELEASE/.git" && test ! -e "$RELEASE/.env"

# Copy models, never link the new release to mutable gateway source/assets.
for model in assets/silero/silero_vad_v5.1.onnx assets/gtcrn/gtcrn_simple.onnx; do
  test -f "$REVIEWED/$model"
  install -D -m 0644 "$REVIEWED/$model" "$RELEASE/$model"
  cmp "$REVIEWED/$model" "$RELEASE/$model"
done
VOSK=''
for model in vosk-model-en-us-0.22 vosk-model-small-en-us-0.15; do
  if test -d "$REVIEWED/$model/am" && test -d "$REVIEWED/$model/conf" && test -d "$REVIEWED/$model/graph"; then
    VOSK="$model"; break
  fi
done
test -n "$VOSK"
cp -aL "$REVIEWED/$VOSK" "$RELEASE/$VOSK"

# Never copy a venv: its executable paths can still reference an old tree.
# Record installed package versions without exporting pip URLs or credentials.
"$REVIEWED/.venv/bin/python" - <<'PY' > "$BACKUP/packages.txt"
from importlib.metadata import distributions
import re
rows=set()
for d in distributions():
    name=d.metadata['Name']; version=d.version
    if not re.fullmatch(r'[A-Za-z0-9_.-]+',name or '') or not re.fullmatch(r'[A-Za-z0-9_.+!-]+',version):
        raise SystemExit('STOP: nonstandard distribution requires manual packaging review')
    if d.read_text('direct_url.json'):
        raise SystemExit('STOP: direct/editable dependency requires reviewed local wheel; do not guess an index equivalent')
    rows.add(f'{name}=={version}')
print('\n'.join(sorted(rows,key=str.lower)))
PY
"$REVIEWED/.venv/bin/python" -m venv "$RELEASE/.venv"
# Uses the administrator-approved package index/cache; no system packages change.
"$RELEASE/.venv/bin/python" -m pip install -r "$BACKUP/packages.txt"
"$RELEASE/.venv/bin/python" -m pip check
cp "$BACKUP/packages.txt" "$RELEASE/runtime-packages.txt"
chown -R root:voicebot-demo "$RELEASE"
chmod -R u=rwX,g=rX,o= "$RELEASE"
# Read/traverse the new tree only; never chmod the frozen gateways.
runuser -u voicebot-demo -- test -r "$RELEASE/main.py"
runuser -u voicebot-demo -- test -x "$RELEASE/.venv/bin/python"

install -d -m 0700 /etc/voicebot-browser-demo "$CREDS"
install -m 0600 -o root -g root "$STT_KEY_FILE" "$CREDS/deepgram"
install -m 0600 -o root -g root "$TTS_KEY_FILE" "$CREDS/deepgram_tts"
# A separate demo administration token; existing admin tokens remain unchanged.
"$RELEASE/.venv/bin/python" -c 'import secrets; print(secrets.token_urlsafe(48))' > "$CREDS/campaign_admin"
chmod 0600 "$CREDS/campaign_admin"

# Credential/asset/import preflight consumes credentials in ExecStart, compatible
# with systemd 249. It does not bind a port, synthesize speech or place a call.
systemd-run --unit="voicebot-demo-preflight-$STAMP" --wait --collect \
  -p User=voicebot-demo -p Group=voicebot-demo \
  -p "WorkingDirectory=$RELEASE" -p NoNewPrivileges=true -p ProtectSystem=strict \
  -p ProtectHome=true -p PrivateTmp=true -p PrivateDevices=true \
  -p Environment=PYTHONDONTWRITEBYTECODE=1 \
  -p "LoadCredential=deepgram:$CREDS/deepgram" \
  -p "LoadCredential=deepgram_tts:$CREDS/deepgram_tts" \
  -p "LoadCredential=campaign_admin:$CREDS/campaign_admin" \
  "$RELEASE/.venv/bin/python" -m scripts.run_browser_demo --service --check

ln -s "$RELEASE" "$RUNTIME/current"
systemd-analyze verify "$RELEASE/deploy/browser-demo/voicebot-browser-demo.service"
install -m 0644 "$RELEASE/deploy/browser-demo/voicebot-browser-demo.service" "$UNIT"
systemctl daemon-reload
systemctl enable --now voicebot-browser-demo.service
"$RELEASE/.venv/bin/python" "$RELEASE/deploy/browser-demo/healthcheck.py" --wait 90
systemctl show voicebot-browser-demo.service -p ActiveState -p SubState -p MainPID -p NRestarts
ss -ltnp 'sport = :8381'
while read -r unit; do
  systemctl show "$unit" -p Id -p MainPID -p NRestarts
done < "$BACKUP/protected-units.txt" > "$BACKUP/services.after"
diff -u "$BACKUP/services.before" "$BACKUP/services.after"
printf 'Release: %s\nBackup: %s\n' "$RELEASE" "$BACKUP"
```

Stop if any command fails, credentials/models are unavailable, 8381 is occupied,
HTTP readiness fails, the new service restarts, it listens beyond loopback, or
protected services unexpectedly change. Do not repair existing services as part
of this procedure. Inspect only the new unit with
`journalctl -u voicebot-browser-demo.service -n 80 --no-pager`; do not export raw
conversation logs. The package lock pins installed versions, not wheel hashes;
retain approved wheels/index provenance if byte-for-byte rebuilds are required.

Systemd's `active` status alone is not application readiness. The installed
ExecStart repeats credential/model checks under its full sandbox; the HTTP
health check is required after activation. A successful HTTP check proves
startup, model availability, demo identity and page delivery, not cloud speech
quality or physical microphone acceptance. Health checks do not use API credits.

## Internal browser verification

From Windows, forward only the browser port (use 18381 if local 8381 is occupied):

```powershell
ssh -N -L 127.0.0.1:18381:127.0.0.1:8381 root@65.108.15.117
```

Open `http://localhost:18381/test`. Use fictional dialogue only. Confirm one AI
disclosure, Helena 1.15x, uninterrupted streamed playback, a short answer after
playback, a genuine interruption, and immediate refusal/opt-out handling. Enable
existing diagnostics to observe microphone frames/VAD, STT, playback and latency.
Do not interpret HTTP 200 as noisy-room acceptance; physical noise performance
remains subject to the existing controlled browser acceptance procedure. No SIP,
AMI, telephone admission, customer records or dialer control is involved.

## Rollback and future releases

For a failed **first installation**, stop only the newly named service:

```bash
sudo systemctl disable --now voicebot-browser-demo.service
sudo systemctl show voicebot-browser-demo.service -p ActiveState -p MainPID
sudo ss -ltnp 'sport = :8381'
```

Leave its release, credentials, canonical repository and backup intact for
inspection. The original gateway and reviewed browser trees were not altered
and require no restoration or restart. Do not extract the archive over running
gateway trees. A failed rollout before service activation requires no service
rollback. Closing the SSH forwarding terminal removes browser access.

For subsequent reviewed releases, update **only** the canonical source repo,
export a new commit to a new timestamped release and recreate its venv/assets as
above. Never edit an existing release. Keep the same separate credentials.
Before changing `current`, record its resolved target and archive the new unit
and credential directory into a root-only timestamped backup. Run the preflight
against the new release first. Switch only the new browser unit:

```bash
# Set NEW to the newly validated immutable release, not a gateway directory.
RUNTIME=/opt/medicare-lab/runtime/voicebot-browser-demo
: "${NEW:?set the new validated release path}"
OLD=$(readlink -f "$RUNTIME/current")
case "$(readlink -f "$NEW")" in "$RUNTIME/releases/"*) ;; *) exit 1 ;; esac
test -f "$NEW/scripts/run_browser_demo.py"
sudo systemctl stop voicebot-browser-demo.service
sudo ln -s "$NEW" "$RUNTIME/current.next"
sudo mv -T "$RUNTIME/current.next" "$RUNTIME/current"
sudo systemctl start voicebot-browser-demo.service
if ! "$NEW/.venv/bin/python" "$NEW/deploy/browser-demo/healthcheck.py" --wait 90; then
  sudo systemctl stop voicebot-browser-demo.service
  sudo ln -s "$OLD" "$RUNTIME/current.rollback"
  sudo mv -T "$RUNTIME/current.rollback" "$RUNTIME/current"
  sudo systemctl reset-failed voicebot-browser-demo.service
  sudo systemctl start voicebot-browser-demo.service
  "$OLD/.venv/bin/python" "$OLD/deploy/browser-demo/healthcheck.py" --wait 90
  exit 1
fi
```

This update sequence assumes the service unit and credential schema are unchanged;
review and back up any future unit change separately. No automatic customer-call
activation, production service restart or telephone configuration change is part
of this deployment.

## Local verification of this package (2026-12-08)

- Four focused bootstrap tests passed:
  `.venv\Scripts\python.exe -m unittest tests.test_browser_demo_bootstrap -v`.
- All four new/updated Python entry point, health check and test files compiled.
- Started the canonical launcher as an owned child process on localhost 8381;
  the health checker passed `/health`, `/ready`, `/demo-runtime` and `/test`.
  Runtime identity reported `voicebot`, Lisa, `aura-2-helena-en`, speed `1.15`,
  and telephony disabled. Readiness checked Nova-3 configuration and local Vosk.
  The verification child was stopped afterward.
- All three Bash blocks passed `bash -n`; they were not executed on Ubuntu.
- Recovered `deploy/live-gateway/run.py` remained unchanged (SHA256
  `03072d29c16c3cacd4e199066c0953bf3baddca5208dfa967b5a84d3c4fbc0a5`).
- No full historical regression rerun, cloud synthesis, physical microphone
  test, server login, systemd installation or telephone operation was performed.
  Ubuntu sandbox/credential execution and server HTTP readiness remain the
  administrator-run deployment checks above.
