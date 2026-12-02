# Persistent isolated Ubuntu browser lab — manual deployment only

Prepared for `/opt/medicare-lab/voicebot`, baseline commit `1b7ef3b`, Ubuntu
22.04.5 / Python 3.12.14, port **8380**. Nothing here installs, enables or starts
a service automatically. Review these files and commands before executing them
on the authorized test host. No Asterisk/VICIdial service or configuration is touched.

The application runs as dedicated non-login user `medicare-lab`, bound to
**127.0.0.1:8380**, one worker. Stable remains the default; Quiet Speech remains
opt-in. Browser protocol, voice/rate and conversation behavior are unchanged.
This is a browser lab service, not a telephony gateway or public web deployment.

## Configuration and security model

- The unit reads non-secret settings from `/etc/medicare-voicebot-lab/application.env`.
  Secrets are root-owned files delivered using systemd 249 `LoadCredential=`.
  Deepgram and campaign-admin credentials are required; the OpenRouter file may
  be empty to leave optional LLM calls unconfigured. Supply the previously approved
  OpenRouter credential only if required for the existing lab behavior.
- The launcher transfers credential values into the process environment because
  the current application consumes environment variables. This is not an encrypted
  application secret store: root and processes with the same service identity can
  inspect process memory/environment. Use this identity for no other application.
  No secrets appear in the unit, command line, template or health output.
- A project `.env` is deliberately rejected. Archive it securely and migrate only
  reviewed settings; never blindly source it as shell code. Root owns application,
  environment and unit files; the service can read but cannot modify the project.
- The launcher validates locked provider/voice and disabled telephony settings,
  required credentials, exact Silero and GTCRN checksums/inference, and local Vosk
  loading before importing `main`. Normal startup then performs the application's
  existing TTS prewarming, which **does contact the TTS provider**. Browser speech
  testing contacts Deepgram. Health probes never test provider connectivity.
- `ProtectSystem=strict`, no capabilities, private temporary/device namespaces,
  no privilege escalation or core dumps. Only the systemd state/runtime directories
  are writable. ONNX executable-memory restrictions are deliberately not added.
- CPU quota 200%, memory high/max 1536 MiB/2 GiB, 128 tasks, 4096 descriptors and
  16 Uvicorn concurrent connections are initial **lab limits**, not capacity claims.
  They assume the small Vosk model. Review available RAM/CPU and other production
  workloads first; a large Vosk model may need a separately approved memory budget.
- Localhost is not authentication against other server users. Browser/WebSocket
  testing endpoints are not a public multi-user boundary. Restrict server/SSH access
  to authorized testers; do not expose this port through a proxy, firewall rule or
  public bind. Campaign updates require the configured admin token.

## Stage files and back up before changing this test application

From the review workstation, transfer **only the reviewed deployment directory**:

```bash
scp -r deploy/systemd LAB_USER@LAB_HOST:/tmp/medicare-systemd-review
```

Use a fresh staging destination (it must not already exist), or choose a new name
and adjust the following paths. Confirm the expected unit is directly in that
directory before installing; do not merge an unknown stale staging tree.

On the server, using the authorized sudo-capable operator account:

```bash
cd /opt/medicare-lab/voicebot
test -f /tmp/medicare-systemd-review/medicare-voicebot-lab.service
git rev-parse --short HEAD                  # expected baseline: 1b7ef3b
git status --short                         # preserve any later local changes
.venv/bin/python --version                  # expected: Python 3.12.14
.venv/bin/python -m pip check
systemd --version                          # Ubuntu 22.04 systemd 249
sudo ss -ltnp 'sport = :8380'
df -h /opt /var/backups /var/lib
free -h
```

Port 8380 must be free before service start. If the known foreground lab instance
owns it, stop that instance deliberately (for example Ctrl-C in its terminal).
Do not kill an unknown PID, use broad `pkill`, or stop any production service.
Confirm that the unit/account/namespace names below are unused or already belong
to this lab. Never repurpose an unrelated service or account.

Create a protected full backup including models, venv, `.git`, `.env`, uncommitted
files and existing permissions. These commands can require substantial disk space:

```bash
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
BACKUP=/var/backups/medicare-voicebot-lab/$STAMP
sudo install -d -m 0700 -o root -g root "$BACKUP"
sudo tar --acls --xattrs -czpf "$BACKUP/project.tar.gz" -C /opt/medicare-lab voicebot
sudo sha256sum "$BACKUP/project.tar.gz" | sudo tee "$BACKUP/project.sha256" >/dev/null
for unit in medicare-voicebot-lab.service medicare-voicebot-lab-health.service medicare-voicebot-lab-health.timer; do
  if sudo test -e "/etc/systemd/system/$unit"; then
    sudo cp -a "/etc/systemd/system/$unit" "$BACKUP/$unit"
  fi
  systemctl is-enabled "$unit" 2>/dev/null | sudo tee "$BACKUP/$unit.enabled" >/dev/null
done
if sudo test -d /etc/medicare-voicebot-lab; then
  sudo cp -a /etc/medicare-voicebot-lab "$BACKUP/config.previous"
fi
if sudo test -e /etc/systemd/journald@medicare-lab.conf; then
  sudo cp -a /etc/systemd/journald@medicare-lab.conf "$BACKUP/journal.previous"
fi
printf '%s\n' "$BACKUP"                     # retain this path for rollback
```

Do not use `set -e` around the `is-enabled` inventory: an absent/disabled unit is
normal here. Keep the backup root-only; it may contain secrets.

## Install reviewed files, account and configuration

```bash
getent passwd medicare-lab                  # inspect any existing account first
# Run useradd only if the account is absent:
sudo useradd --system --user-group --home-dir /var/lib/medicare-voicebot-lab --shell /usr/sbin/nologin medicare-lab
sudo install -d -m 0750 -o root -g medicare-lab /opt/medicare-lab/voicebot/deploy/systemd
sudo cp -a /tmp/medicare-systemd-review/. /opt/medicare-lab/voicebot/deploy/systemd/

# Prevent legacy application .env loading; backup already includes it.
if sudo test -e /opt/medicare-lab/voicebot/.env; then
  sudo mv /opt/medicare-lab/voicebot/.env "$BACKUP/legacy-project.env"
fi
sudo chown -R root:medicare-lab /opt/medicare-lab/voicebot
sudo chmod -R u=rwX,g=rX,o= /opt/medicare-lab/voicebot
sudo namei -l /opt/medicare-lab/voicebot/.venv/bin/python
sudo -u medicare-lab /opt/medicare-lab/voicebot/.venv/bin/python --version
```

These ownership changes are limited to the test project. Do not apply them to
`/opt`, `/etc`, Asterisk paths, shared model directories or the system interpreter.
Inspect symlink targets: models/venv must be service-readable and not writable by
the service or unrelated users. If an ancestor directory is not traversable, have
the administrator grant narrowly scoped traversal; do not globally relax permissions.
The venv interpreter/libraries must not depend on files under `/home` or `/root`,
which `ProtectHome=true` hides. If needed, recreate the lab venv using the approved
system Python 3.12.14 path; do not weaken the sandbox to expose a user's home.

```bash
sudo install -d -m 0700 -o root -g root /etc/medicare-voicebot-lab /etc/medicare-voicebot-lab/credentials
# First installation only; do not overwrite an existing reviewed configuration:
sudo install -m 0600 -o root -g root deploy/systemd/application.env.example /etc/medicare-voicebot-lab/application.env
sudoedit /etc/medicare-voicebot-lab/application.env
sudo install -m 0600 -o root -g root /dev/null /etc/medicare-voicebot-lab/credentials/deepgram
sudoedit /etc/medicare-voicebot-lab/credentials/deepgram
sudo install -m 0600 -o root -g root /dev/null /etc/medicare-voicebot-lab/credentials/openrouter
# Leave openrouter empty unless the optional configured LLM is approved for this lab.
sudoedit /etc/medicare-voicebot-lab/credentials/openrouter
sudo sh -c 'umask 077; python3 -c "import secrets; print(secrets.token_urlsafe(48))" > /etc/medicare-voicebot-lab/credentials/campaign_admin'
```

Each credential file contains only its value, no `KEY=` prefix or quotes. Never
put a key in shell history, Git, `Environment=`, tickets, screenshots or journal
queries. On upgrade, retain the existing credentials rather than truncating or
regenerating them. Keep all real telephony flags false.

```bash
sudo install -m 0644 deploy/systemd/medicare-voicebot-lab.service /etc/systemd/system/
sudo install -m 0644 deploy/systemd/medicare-voicebot-lab-health.service /etc/systemd/system/
sudo install -m 0644 deploy/systemd/medicare-voicebot-lab-health.timer /etc/systemd/system/
sudo install -m 0644 deploy/systemd/journald-medicare-lab.conf.example /etc/systemd/journald@medicare-lab.conf
sudo systemd-analyze verify /etc/systemd/system/medicare-voicebot-lab.service /etc/systemd/system/medicare-voicebot-lab-health.service /etc/systemd/system/medicare-voicebot-lab-health.timer
sudo systemctl daemon-reload
```

`daemon-reload` reads unit definitions; it does not restart Asterisk or other
applications. No live dialplan or AMI configuration belongs in this installation.

## Explicit manual activation and verification

Only after reviewing the staged files, permissions, secrets, capacity and backup:

```bash
sudo systemctl start medicare-voicebot-lab.service
sudo systemctl status medicare-voicebot-lab.service --no-pager
sudo journalctl --namespace=medicare-lab -u medicare-voicebot-lab.service -n 80 --no-pager
sudo ss -ltnp 'sport = :8380'                 # must show 127.0.0.1:8380, not 0.0.0.0 or [::]
sudo systemctl show medicare-voicebot-lab.service -p MainPID -p User -p ActiveState -p SubState -p NRestarts -p MemoryCurrent -p TasksCurrent
sudo -u medicare-lab .venv/bin/python deploy/systemd/healthcheck.py
curl --fail --silent --show-error --max-time 3 http://127.0.0.1:8380/health
curl --fail --silent --show-error --max-time 3 http://127.0.0.1:8380/ready
sudo systemd-analyze security medicare-voicebot-lab.service
# Enable persistence only after the initial checks pass:
sudo systemctl enable medicare-voicebot-lab.service
sudo systemctl enable --now medicare-voicebot-lab-health.timer
sudo systemctl list-timers medicare-voicebot-lab-health.timer --no-pager
```

The launcher validates locally before serving; `ExecStartPost` waits for local
HTTP/model readiness. `/ready` returning `ready: true` alone is insufficient—the
checker also verifies service identity, requested provider/model, configured key
and Vosk availability. It does **not** prove key validity, network reachability,
Deepgram session success, TTS licensing or audible playback. The timer records
failures but intentionally does not restart the app or disconnect test sessions.
There is no claimed systemd watchdog or automated hang recovery.

For remote browser access, from the tester's workstation:

```bash
ssh -N -L 127.0.0.1:18380:127.0.0.1:8380 LAB_USER@LAB_HOST
```

Open `http://localhost:18380/test`. Verify Stable default, Bot-First and User-First,
actual Deepgram connection and playback with synthetic speech. End the session,
opt into Quiet Speech, compare, then return to Stable. Do not use customer data.
No public listener, reverse proxy, TLS termination or firewall opening is supplied.

## Restarts, logs and maintenance

An abnormal exit triggers restart after 10 seconds, with at most four starts per
five minutes. Configuration-validation exit 78 prevents normal main-process
restart loops. Startup HTTP failures remain subject to rate limiting. Fix the
underlying issue before `systemctl reset-failed medicare-voicebot-lab.service`
and a manual start. No timeout is used to conceal a missing model.

Graceful stop allows 30 seconds at Uvicorn and 45 seconds at systemd; a final
control-group kill bounds leaked workers. A stop/restart interrupts browser sessions
and loses in-memory campaigns, metrics and response caches. Schedule it between
tests. Never restart production services as part of lab maintenance.

```bash
sudo systemctl restart medicare-voicebot-lab.service   # planned lab-only restart
sudo journalctl --namespace=medicare-lab -u medicare-voicebot-lab.service --since '30 minutes ago' --no-pager
sudo journalctl --namespace=medicare-lab -u medicare-voicebot-lab-health.service -n 20 --no-pager
```

Logs use a **dedicated journal namespace**, capped at 100 MiB and seven days;
global journal policy is untouched. Retention is a limit, not guaranteed storage
duration. Uvicorn access logs and core dumps are disabled. Existing application/
provider warnings may contain diagnostic text: use synthetic sessions, restrict
journal access and redact before sharing. Do not dump environment/credentials.

## Rollback (lab service only)

Restore the recorded backup path explicitly—do not infer the newest directory.
Keep the same `BACKUP` variable from installation or set it to the recorded path.

```bash
BACKUP=/var/backups/medicare-voicebot-lab/REPLACE_WITH_RECORDED_STAMP
sudo sha256sum -c "$BACKUP/project.sha256"
sudo systemctl disable --now medicare-voicebot-lab-health.timer
sudo systemctl stop medicare-voicebot-lab-health.service
sudo systemctl disable --now medicare-voicebot-lab.service
FAILED=/opt/medicare-lab/voicebot.failed.$(date -u +%Y%m%dT%H%M%SZ)
sudo test ! -e "$FAILED" && sudo mv /opt/medicare-lab/voicebot "$FAILED"
sudo tar --acls --xattrs --same-owner --same-permissions -xzpf "$BACKUP/project.tar.gz" -C /opt/medicare-lab
for unit in medicare-voicebot-lab.service medicare-voicebot-lab-health.service medicare-voicebot-lab-health.timer; do
  sudo rm -f "/etc/systemd/system/$unit"
  if sudo test -e "$BACKUP/$unit" || sudo test -L "$BACKUP/$unit"; then sudo cp -a "$BACKUP/$unit" "/etc/systemd/system/$unit"; fi
done
if sudo test -d /etc/medicare-voicebot-lab; then
  sudo test ! -e "$BACKUP/config.failed" && sudo mv /etc/medicare-voicebot-lab "$BACKUP/config.failed"
fi
if sudo test -d "$BACKUP/config.previous"; then sudo cp -a "$BACKUP/config.previous" /etc/medicare-voicebot-lab; fi
sudo rm -f /etc/systemd/journald@medicare-lab.conf
if sudo test -f "$BACKUP/journal.previous"; then sudo cp -a "$BACKUP/journal.previous" /etc/systemd/journald@medicare-lab.conf; fi
sudo systemctl daemon-reload
# Restore only enablement that existed before this installation:
for unit in medicare-voicebot-lab.service medicare-voicebot-lab-health.timer; do
  if sudo grep -qx enabled "$BACKUP/$unit.enabled"; then sudo systemctl enable "$unit"; fi
done
```

Do not automatically start the restored application: first verify its previous
configuration and port ownership. For a first installation, leave the new units
absent/disabled and use the former documented foreground launch only if desired.
Retain the root-protected backup, failed release and journal for review. Do not
delete the service user or global journals as part of routine rollback. The
dedicated journal namespace may remain running until its normal idle shutdown;
no global journald restart is required.

## Native telephony requirements still pending administrator review

Confirmed targets are Asterisk **18 / chan_sip**, VICIdial **2.14-934a build
250103-0843**, inventory **15051–15099** (not 49 guaranteed available agents),
bot ingress **79791**, authorized closer **25003**. This browser service does not
activate any of those routes.

Before a separately approved native lab integration, the administrator must verify
installed/loaded AudioSocket/chan_sip/codec modules and exact patch levels; sanitized
peer/auth/ACL/NAT and port relationships; caller-only versus conference-mixed audio;
8 kHz PCM16LE framing/translation and UUID/channel propagation; AMI read permissions,
event correlation/reconnect semantics; native remote-agent `value` and disposition
`status` versus the unverified `val=RAXFER` requirement; closer ownership/context;
transfer acceptance versus answered/connected completion; independent hangup, cleanup
and disposition reconciliation. Calling authorization, provider licensing, durable
DNC and privacy/retention approvals remain outstanding.

Use the existing [administrator evidence checklist](../../docs/telephony-admin-evidence.md)
and [isolated lab acceptance plan](../../docs/telephony-isolated-lab-acceptance.md).
Do not connect to dialers or submit transfers/dispositions from this deployment.

## Sources and validation boundary

These settings target Ubuntu's systemd 249 semantics:
[service/restart behavior](https://manpages.ubuntu.com/manpages/jammy/man5/systemd.service.5.html),
[credentials and execution sandbox](https://www.freedesktop.org/software/systemd/man/249/systemd.exec.html).
The application still needs provider egress for authorized browser tests; localhost
binding is an inbound restriction, not an outbound firewall.

See `validation.json` for checks performed during preparation. Syntax/static checks
and container preflight are not proof of a boot-persistent systemd service on the
target host. Native startup, credential handoff, namespace restrictions, resource
pressure, restart limits, SSH/browser access and reboot persistence must be verified
manually after installation. No service was installed or started by this task.

Preparation results (December 3, 2026): all **280 Python tests** passed on Windows
(275 existing + 5 deployment tests), all **six JavaScript suites** passed, and
the five deployment tests also passed on Ubuntu 22.04.5/Python 3.12.14. Ubuntu
systemd 249.11 accepted all three units at installed mode 0644 with no diagnostics.
The offline startup validator passed as UID 10001 with synthetic credentials and
networking disabled, including Silero/GTCRN inference and Vosk loading. No actual
systemd service, cloud-provider connection or target-server deployment was used
for these checks. Existing source, tests and production templates are unchanged.
