# systemd 249 credential startup repair

Scope: `c20563c`, Ubuntu 22.04.5, systemd 249.11, Python 3.12.14.
The single runtime change removes the gateway's redundant `ExecStartPre` line.
`run.py`, conversation code, provider settings, sandbox directives, credential
permissions, browser service and Asterisk configuration are unchanged.

## Cause

In upstream systemd v249.11, `service_enter_start()` passes
`EXEC_WRITE_CREDENTIALS`; `service_enter_start_pre()` does not.
`execute.c` uses that flag both to prepare credentials and to expose their path
in the execution mount namespace. A `CREDENTIALS_DIRECTORY` environment value
alone does not establish that the credentials have been prepared for that phase.

The root-owned source credential is read by the manager; the service should read
the manager-provided, read-only credential store. Granting the service account
access to the root-owned source, changing supplementary groups, or weakening
namespace restrictions is not the solution. The reported `EACCES` occurs while
the pre-start process attempts to traverse/open a credential path that is not
prepared/exposed by this phase. Source/model permissions are unrelated.

The successful `systemd-run ... run.py --check` launches the check as the
transient unit's **ExecStart**, explaining why it succeeds. It does not validate
the installed unit's **ExecStartPre** behavior, even with identical sandbox flags.

The existing main entry point checks account/Python, settings, credential,
Silero checksum and inference, and explicit activation before calling `serve()`.
Actual listener binding remains authoritative and fails closed if occupied.
Removing the redundant pre-start invocation does not bypass those checks.
Configuration errors returning 78 now occur in the main process, where
`RestartPreventExitStatus=78` applies, instead of a pre-start control process
that can trigger `Restart=on-failure` retries.

Primary evidence:

* [systemd v249.11 service.c](https://github.com/systemd/systemd/blob/v249.11/src/core/service.c): `service_enter_start`, `service_enter_start_pre`, `service_shall_restart`.
* [systemd v249.11 execute.c](https://github.com/systemd/systemd/blob/v249.11/src/core/execute.c): `setup_credentials`, `apply_mount_namespace`, `EXEC_WRITE_CREDENTIALS` guards.
* [systemd 249 service documentation](https://www.freedesktop.org/software/systemd/man/249/systemd.service.html): `RestartPreventExitStatus` main-process scope.

## Apply on Ubuntu — only this gateway

These commands are for the authorized administrator. They have **not** been
executed on the target server. They repair the installed unit directly; no pull,
source reset, credential copy, service-user change, or PBX reload is required.
Existing local diagnostic changes to `run.py` are preserved and backed up.

First inspect the effective configuration. Stop if a different unit path,
additional pre-start checks, or drop-in overrides are present: reconcile them
before applying the narrowly matched change. Do not print credential contents.

```bash
cd /opt/medicare-lab/voicebot
git status --short
git rev-parse HEAD
systemd --version | head -1
sudo systemctl show medicare-telephone-gateway.service \
  -p FragmentPath -p DropInPaths -p ExecStartPre -p ExecStart \
  -p User -p Group -p LoadCredential -p RestartPreventExitStatus
sudo systemctl cat medicare-telephone-gateway.service
```

Apply the exact one-line removal and save a rollback copy:

```bash
sudo bash <<'SH'
set -eu
unit=/etc/systemd/system/medicare-telephone-gateway.service
test "$(systemctl show medicare-telephone-gateway.service -p FragmentPath --value)" = "$unit"
test -z "$(systemctl show medicare-telephone-gateway.service -p DropInPaths --value)"
backup=$(mktemp -d /root/medicare-gateway-startup.XXXXXXXX)
chmod 0700 "$backup"
cp -a "$unit" "$backup/medicare-telephone-gateway.service"
cp -a /opt/medicare-lab/voicebot/deploy/internal-gateway/run.py "$backup/run.py.diagnostic"
printf 'Rollback directory: %s\n' "$backup"
# Refuse an unexpected pre-start command instead of deleting unrelated checks.
python3 - "$unit" "$backup/fixed.service" <<'PY'
import pathlib, sys
source = pathlib.Path(sys.argv[1]).read_text()
expected = 'ExecStartPre=/opt/medicare-lab/voicebot/.venv/bin/python /opt/medicare-lab/voicebot/deploy/internal-gateway/run.py --check'
pre = [line for line in source.splitlines() if line.strip().startswith('ExecStartPre=')]
if pre != [expected]:
    raise SystemExit('STOP: unexpected ExecStartPre configuration; nothing installed')
pathlib.Path(sys.argv[2]).write_text(source.replace(expected + '\n', '', 1))
PY
systemctl stop medicare-telephone-gateway.service
install -o root -g root -m 0644 "$backup/fixed.service" "$unit"
systemctl daemon-reload
systemctl reset-failed medicare-telephone-gateway.service
systemctl start medicare-telephone-gateway.service
SH
```

If start fails, inspect the gateway journal below; do not change permissions or
extend timeouts. Keep the printed rollback directory. The original source key
remains root-only and `LoadCredential` remains the only key handoff mechanism.
The repository unit includes this same removal for subsequent reviewed updates.
Do not pull over local diagnostic edits or hard-reset the shared checkout; this
repair does not require any Git change on the server.

## Verify without admitting a call

```bash
cd /opt/medicare-lab/voicebot
sudo systemctl show medicare-telephone-gateway.service \
  -p ActiveState -p SubState -p Result -p MainPID -p NRestarts \
  -p ExecMainStatus -p ExecStartPre -p LoadCredential
sudo .venv/bin/python deploy/internal-gateway/control.py health
sudo journalctl -u medicare-telephone-gateway.service --since '-5 min' --no-pager
# Wait longer than both RestartSec=10 and WatchdogSec=30.
sleep 35
sudo systemctl show medicare-telephone-gateway.service \
  -p ActiveState -p SubState -p MainPID -p NRestarts
sudo .venv/bin/python deploy/internal-gateway/control.py health
sudo ss -ltnp '( sport = :8380 or sport = :9021 or sport = :9022 or sport = :9023 or sport = :9024 )'
sudo stat -c '%U:%G %a %n' /run/medicare-telephone-gateway \
  /run/medicare-telephone-gateway/control.sock
```

Pass: active/running, unchanged nonzero main PID, zero restarts, empty
`ExecStartPre`, health `ready: true`, no sessions/reservations, listener only
127.0.0.1:9024, runtime directory 0700/socket 0600. Existing listeners retain their
owners. No admission ticket is minted and no provider/telephony operation is
triggered by these health checks. Do not deliberately corrupt a server key to
test failure handling; that belongs in a disposable isolated environment.

## Roll back only the gateway unit

Set `backup` to the exact printed directory. Restore the old unit but leave this
gateway stopped because the old pre-start failure is expected to return.

```bash
backup=/root/medicare-gateway-startup.REPLACE_WITH_PRINTED_SUFFIX
sudo test -f "$backup/medicare-telephone-gateway.service"
sudo systemctl stop medicare-telephone-gateway.service
sudo install -o root -g root -m 0644 "$backup/medicare-telephone-gateway.service" \
  /etc/systemd/system/medicare-telephone-gateway.service
sudo systemctl daemon-reload
sudo systemctl reset-failed medicare-telephone-gateway.service
sudo systemctl is-active medicare-telephone-gateway.service || true
sudo ss -ltnp '( sport = :9024 )'
```

No source file, credential, browser unit, Asterisk service or dialplan is changed
by repair or rollback. Preserve the diagnostic backup; no `run.py` restoration
is needed because this fix never changed it.

## Verification status

Five focused startup tests pass on local Python 3.12.10, including missing/empty
credentials, asset validation before serving, explicit activation and unit
configuration. Six browser transport parity tests pass. The existing gateway
suite reports nine passed and one Linux-only control-socket test skipped on
Windows (10 discovered). `git diff --check` passes. No simulation matrix was
repeated. The application startup is mocked in the new unit tests: they are not
proof of installed-unit credential namespace behavior.

An unprivileged, network-disabled QEMU reproduction using Ubuntu/systemd 249.11
and Python 3.12.14 was attempted, but guest disk creation failed with an I/O error
before boot amid local storage exhaustion. Thus exact installed-unit before/after
execution is **not locally verified**; the administrator commands above are the
remaining target acceptance step. The root-cause conclusion rests on the supplied
server evidence and the exact version's implementation, not a claimed VM pass.
