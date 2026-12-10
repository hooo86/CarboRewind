"""Update Carbonio CE on one server, from the interface, over a root SSH access.

Menu Mise à jour Carbonio: the administrator gives the address of the Carbonio server
(the primary or the standby), its root password, checks the host key and the updates on
offer, then starts. The scheduler carries out, over SSH, the procedure of
``docs/carbonio-update.md``:

1. **check**: Carbonio installed, cluster (Mesh) password readable, free space;
2. **replication**: the standby replication is suspended (restored at the end);
3. **backup**: configuration of Carbonio and Postfix saved in ``/root/avant-maj-<date>``
   (``conf.tgz``, ``postconf -n`` / ``-M``, versions, APT sources);
4. **stop**: ``zmcontrol stop``;
5. **upgrade**: ``apt-get update`` then ``full-upgrade``, keeping the modified
   configuration files (``--force-confold``: the answer « N » of the manual procedure);
6. **pending**: ``pending-setups -a``. It wants the cluster password typed in a terminal:
   CarboRewind opens a pseudo-terminal and answers the prompt with the password read from
   ``/var/lib/service-discover/password``, never on a command line; then checks that
   nothing is pending any more;
7. **postfix**: an update that overwrote ``master.cf`` (no ``smtp-amavis``: sending
   blocked) gets the saved one back;
8. **agent**: the CarboRewind agent package published by this server is reinstalled;
9. **custom**: each customisation package of ``deploy/carbonio/<name>/install.sh`` (LNHC
   branding) is uploaded and installed (the APT trigger of the branding is put back);
10. **reboot**: the server restarts; CarboRewind waits for SSH (same host key) and for
    ``zmcontrol status``;
11. **verify**: version, services, ``carbonio-*`` units, antivirus circuit, ports 25 / 465 /
    587 / 10025, cbpolicyd (disabled when Postfix asks for it while it is not running),
    branding, agent service; then the agent reports to CarboRewind again;
12. **mailtest**: real messages, found again in the Postfix log of the server:

    - *internal*: from the test mailbox to itself, through Postfix and the antivirus, down
      to the mailbox (``lmtp … status=sent``);
    - *outgoing*: from the test mailbox to the address of the fallback SMTP server of the
      notifications (an outside mailbox): accepted by the remote server
      (``smtp … status=sent``);
    - *incoming*: CarboRewind sends, through that fallback SMTP server, a message to the
      test mailbox: it comes back by the MX, down to the mailbox. Only on the primary
      (the MX does not point to the standby);

13. **rollback**: when a mail test fails, the configuration saved at step 3 is put back
    (``conf.tgz``; the configuration in place is kept in ``/root/apres-maj-<date>``),
    Carbonio restarted and the tests run again. Packages stay updated: the snapshot of
    the VM is the complete way back;
14. **resume**: the standby replication is turned back on.

Safety (same rules as the Reconstruction): the password is kept encrypted only until the
scheduler takes it, then in memory; the host key confirmed at the check is required at each
connection (the reboot included); no command contains what the administrator typed: each
step uploads a fixed script and runs ``bash <work dir>/<step>.sh``; the output is masked
for the secrets. A failed run resumes at the step that did not finish.

A snapshot of the VM before starting stays the only complete way back: CarboRewind cannot
take it (hypervisor), the form asks for it to be confirmed.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import formatdate
from functools import partial
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from . import agent_update, standby
from .config import Settings
from .db.models import (
    Account,
    AccountStatus,
    Agent,
    AgentStatus,
    AppSetting,
    Domain,
    Snapshot,
)
from .notifications import (
    SecretKeyError,
    SmtpConfig,
    SmtpError,
    decrypt,
    encrypt,
    load_config,
    notify,
    send_mail,
)
from .rebuild import RebuildError, Remote, _Buffer, check_ip

log = logging.getLogger(__name__)

KEY = "carbonio_upgrade"
SECRETS_SETTING = "carbonio_upgrade_secret"
# Key of CarboRewind for the root access (install-server.sh): used when no password is given.
SSH_KEY = "carbonio-ssh.key"
WORK = "/var/tmp/carborewind-upgrade"  # noqa: S108 - created 0700 by root, fixed name
CUSTOM_DIR = Path("/opt/carborewind/carbonio")  # deploy/carbonio, mounted read-only
CUSTOM_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
CUSTOM_FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")
MAX_CUSTOM_BYTES = 30 * 1024 * 1024
LOG_LINES = 400
SECRET_TTL = timedelta(hours=2)
MESH_PASSWORD = "/var/lib/service-discover/password"  # noqa: S105 - a path

STEPS: list[tuple[str, str]] = [
    ("check", "Connexion et vérification du serveur"),
    ("replication", "Suspension de la réplication vers le secours"),
    ("backup", "Sauvegarde de la configuration Carbonio et Postfix"),
    ("stop", "Arrêt de Carbonio"),
    ("upgrade", "Mise à jour des paquets (apt full-upgrade)"),
    ("pending", "Fin de configuration (pending-setups)"),
    ("postfix", "Contrôle de Postfix (master.cf, circuit antivirus)"),
    ("agent", "Réinstallation de l'agent CarboRewind"),
    ("custom", "Scripts de personnalisation"),
    ("reboot", "Redémarrage du serveur"),
    ("verify", "Vérifications après mise à jour"),
    ("mailtest", "Tests d'envoi et de réception (interne et externe)"),
    ("rollback", "Restauration de la configuration si les tests échouent"),
    ("resume", "Reprise de la réplication"),
]
STEP_IDS = [s for s, _ in STEPS]
SCRIPT_STEPS = (
    "backup",
    "stop",
    "upgrade",
    "postfix",
    "agent",
    "custom",
    "verify",
    "rollback",
    "mailsend",
    "mailcheck",
)
EMAIL = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,24}$"
)
TOKEN = re.compile(r"^crw-[0-9a-f]{12}-[a-z]{2,8}$")
MAIL_WAIT_POLLS = 30  # every 20 s: 10 minutes for the messages to arrive


class UpgradeError(Exception):
    pass


class _CancelledError(Exception):
    pass


# --------------------------------------------------------------------------- state


@dataclass
class Target:
    ip: str
    port: int
    fingerprint: str
    agent_id: str | None = None  # the CarboRewind agent of this server
    reboot: bool = True
    agent: bool = True
    custom: bool = True
    username: str = "root"
    # Mail tests after the update (step mailtest), and the rollback when they fail.
    mailtest: bool = True
    rollback: bool = True
    test_mailbox: str | None = None  # a mailbox of this server
    external: str | None = None  # the address of the fallback SMTP server (outside)
    inbound: bool = False  # the MX points here (primary): test the incoming mail


def _empty_steps() -> dict[str, dict[str, Any]]:
    return {s: {"status": "pending", "log": [], "error": None} for s in STEP_IDS}


async def load(db: AsyncSession) -> dict[str, Any]:
    row = await db.get(AppSetting, KEY)
    return dict(row.value) if row else {"status": "idle"}


async def save(db: AsyncSession, state: dict[str, Any], key: str = KEY) -> None:
    state = {**state, "updated_at": _now()}
    await db.execute(
        insert(AppSetting)
        .values(key=key, value=state, updated_at=func.now())
        .on_conflict_do_update(
            index_elements=["key"], set_={"value": state, "updated_at": func.now()}
        )
    )


async def drop_secrets(db: AsyncSession) -> None:
    await db.execute(delete(AppSetting).where(AppSetting.key == SECRETS_SETTING))


async def store_secret(db: AsyncSession, settings: Settings, password: str) -> None:
    try:
        value = {"password": encrypt(settings, password), "at": _now()}
    except SecretKeyError as exc:
        raise UpgradeError(str(exc)) from exc
    await save(db, value, SECRETS_SETTING)


async def take_secret(db: AsyncSession, settings: Settings) -> str | None:
    row = await db.get(AppSetting, SECRETS_SETTING)
    if row is None:
        return None
    data = dict(row.value)
    await drop_secrets(db)
    if datetime.fromisoformat(data["at"]) < datetime.now(UTC) - SECRET_TTL:
        return None
    return decrypt(settings, data["password"])


def initial_state(target: Target, created_by: str) -> dict[str, Any]:
    return {
        "status": "queued",
        "id": secrets.token_hex(4),
        "target": asdict(target),
        "steps": _empty_steps(),
        "current": None,
        "error": None,
        "created_by": created_by,
        "created_at": _now(),
    }


def _now() -> str:
    return datetime.now(UTC).isoformat()


# --------------------------------------------------------------------------- SSH


# The servers may speak French (« pouvant être mis à jour depuis », « Candidat : »): every
# command runs in English, whose output is the one parsed.
ENGLISH = "env LANGUAGE= LC_ALL=C.UTF-8 "


class UpgradeRemote(Remote):
    """The SSH session of :mod:`rebuild`, plus commands that need a terminal. Every command
    runs with an English locale."""

    def run(
        self,
        command: str,
        *,
        as_root: bool = True,
        on_line: Callable[[str], None] | None = None,
        timeout: float = 4 * 3600,
        keep: int = 200,
    ) -> tuple[int, str]:
        return super().run(
            ENGLISH + command, as_root=as_root, on_line=on_line, timeout=timeout, keep=keep
        )

    def run_pty(
        self,
        command: str,
        answer: str,
        *,
        prompt: re.Pattern[str],
        on_line: Callable[[str], None] | None = None,
        timeout: float = 3600,
    ) -> tuple[int, str]:
        """Run ``command`` in a pseudo-terminal; type ``answer`` at each ``prompt`` (at most
        ten times). The answer never appears on a command line. An account other than root
        goes through sudo, whose password is typed first."""
        transport = self.client.get_transport()
        if transport is None:
            raise RebuildError("SSH session closed")
        sudo = self.username != "root"
        channel = transport.open_session()
        channel.get_pty(term="dumb", width=200, height=50)
        command = ENGLISH + command
        channel.exec_command(f"sudo -k -S -p '' {command}" if sudo else command)
        if sudo:
            channel.sendall((self._password + "\n").encode())
        output: list[str] = []
        partial_line = ""
        answered = 0
        deadline = time.monotonic() + timeout
        while True:
            if channel.recv_ready():
                partial_line += channel.recv(65536).decode("utf-8", "replace")
                *lines, partial_line = re.split(r"\r?\n", partial_line)
                for line in lines:
                    line = line.replace("\r", "")
                    output.append(line)
                    if on_line:
                        on_line(line)
                if partial_line and prompt.search(partial_line) and answered < 10:
                    if on_line:
                        on_line(partial_line.replace("\r", "") + " ********")
                    output.append(partial_line)
                    partial_line = ""
                    channel.sendall((answer + "\n").encode())
                    answered += 1
            elif channel.exit_status_ready():
                if partial_line:
                    output.append(partial_line)
                    if on_line:
                        on_line(partial_line)
                break
            elif time.monotonic() > deadline:
                channel.close()
                raise RebuildError(f"timeout after {int(timeout)} s")
            else:
                time.sleep(0.2)
        return channel.recv_exit_status(), "\n".join(output[-200:])

    def mkdirs(self, path: str) -> None:
        sftp = self.client.open_sftp()
        try:
            current = ""
            for part in path.strip("/").split("/"):
                current += "/" + part
                try:
                    sftp.stat(current)
                except OSError:
                    sftp.mkdir(current, 0o700)
        finally:
            sftp.close()

    def workdir(self) -> None:
        self.mkdirs(WORK)
        sftp = self.client.open_sftp()
        try:
            sftp.chmod(WORK, 0o700)
        finally:
            sftp.close()


def ssh_key(settings: Settings) -> Path | None:
    path = settings.server_state_dir / SSH_KEY
    return path if path.is_file() else None


def ssh_public_key(settings: Settings) -> str | None:
    path = settings.server_state_dir / f"{SSH_KEY}.pub"
    try:
        text = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text if text.startswith("ssh-ed25519 ") and len(text) < 300 else None


def probe(
    ip: str, port: int, password: str, key: Path | None = None, username: str = "root"
) -> dict[str, Any]:
    """The check of the form: host key, Carbonio version, updates on offer, readiness.

    Without ``password``, the key of CarboRewind (``key``) is used. An account other than
    root (a sudoer, such as hb86) runs every command through sudo with its password."""
    remote = UpgradeRemote(
        ip, port, username, password, None, key_filename=str(key) if key else None
    )
    try:
        code, uid = remote.run("id -u")
        installed, _ = remote.run("test -x /opt/zextras/bin/zmcontrol")
        _, version = remote.run("su - zextras -c 'zmcontrol -v'")
        _, hostname = remote.run("hostname -f")
        mesh, _ = remote.run(f"test -s {MESH_PASSWORD}")
        remote.run("apt-get update -q", timeout=600)
        _, upgradable = remote.run("apt list --upgradable", timeout=300, keep=20000)
        # Same comparison as the agent (widget of the dashboard): installed version and APT
        # candidate of each Carbonio package. Fixed command; the names come from dpkg.
        _, carbonio = remote.run(CARBONIO_CANDIDATES, timeout=300, keep=20000)
        _, free = remote.run("df -Pk /opt | awk 'NR==2 {print $4}'")
        branding, _ = remote.run("test -x /usr/local/sbin/lnhc-branding.sh")
        _, agent_version = remote.run("dpkg-query -W -f='${Version}' carborewind-agent")
    finally:
        remote.close()
    packages = []
    for line in upgradable.splitlines():
        # carbonio-appserver/jammy 4.20.1 amd64 [upgradable from: 4.19.0]
        m = re.match(r"^([a-z0-9][a-z0-9.+-]*)/\S+ (\S+) \S+ \[upgradable from: ([^\]]+)\]", line)
        if m:
            packages.append({"name": m.group(1), "to": m.group(2), "from": m.group(3)})
    packages = merge_candidates(packages, carbonio)
    free_gb = round(int((free.strip() or "0").splitlines()[-1] or 0) / 1024 / 1024, 1)
    problems = []
    if code != 0 or uid.strip().splitlines()[-1:] != ["0"]:
        problems.append(f"{username} cannot become root (sudo refused)")
    if installed != 0:
        problems.append("Carbonio is not installed on this server")
    if mesh != 0:
        problems.append(f"{MESH_PASSWORD} is missing: pending-setups cannot be completed")
    if free_gb < 5:
        problems.append(f"{free_gb} GB free on /opt: at least 5 GB are needed")
    return {
        "fingerprint": remote.policy.seen,
        "key_type": remote.policy.kind,
        "hostname": hostname.strip(),
        "version": version.strip().splitlines()[-1] if version.strip() else None,
        "packages": packages,
        "carbonio_packages": sum(1 for p in packages if "carbonio" in p["name"]),
        "free_gb": free_gb,
        "branding": branding == 0,
        "agent_version": agent_version.strip() or None,
        "problems": problems,
    }


# Each installed carbonio* package whose APT candidate differs from the installed version:
# « name installed candidate ». Only double quotes inside: it runs as bash -c '…'.
CARBONIO_CANDIDATES = (
    "bash -c '"
    'for p in $(dpkg-query -W -f="\\${db:Status-Abbrev} \\${Package}\\n" "carbonio*" 2>/dev/null'
    ' | sed -n "s/^ii *//p"); do'
    ' i=$(dpkg-query -W -f="\\${Version}" "$p");'
    ' c=$(apt-cache policy "$p" | sed -n "s/^ *Candidate: *//p");'
    ' if [ -n "$c" ] && [ "$c" != "(none)" ] && [ "$c" != "$i" ]; then echo "CAND $p $i $c"; fi;'
    " done'"
)
_CANDIDATE = re.compile(r"^CAND ([a-z0-9][a-z0-9.+-]*) (\S+) (\S+)$")


def merge_candidates(packages: list[dict[str, str]], carbonio: str) -> list[dict[str, str]]:
    """``apt list --upgradable`` plus the Carbonio packages it left out but whose candidate
    differs (what the dashboard counts)."""
    known = {p["name"] for p in packages}
    out = list(packages)
    for line in carbonio.splitlines():
        m = _CANDIDATE.match(line.strip())
        if m and m.group(1) not in known:
            out.append({"name": m.group(1), "to": m.group(3), "from": m.group(2)})
            known.add(m.group(1))
    return sorted(out, key=lambda p: p["name"])


# --------------------------------------------------------------------------- scripts

PROLOGUE = f"""#!/bin/bash
# Generated by CarboRewind (menu Mise à jour Carbonio).
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 NEEDRESTART_MODE=a
unset LANGUAGE
W={WORK}
Z() {{ su - zextras -c "$1"; }}
amavis() {{ Z "postconf -M" | grep -cE "smtp-amavis|:10025" || true; }}
"""


def custom_packages(directory: Path | None = None) -> list[tuple[str, list[Path]]]:
    """(name, files) of each customisation package: a directory with an ``install.sh``."""
    directory = directory or CUSTOM_DIR
    if not directory.is_dir():
        return []
    out = []
    for sub in sorted(p for p in directory.iterdir() if p.is_dir()):
        if not CUSTOM_NAME.match(sub.name) or not (sub / "install.sh").is_file():
            continue
        files = sorted(
            f
            for f in sub.iterdir()
            if f.is_file() and not f.is_symlink() and CUSTOM_FILE.match(f.name)
        )
        if sum(f.stat().st_size for f in files) <= MAX_CUSTOM_BYTES:
            out.append((sub.name, files))
    return out


def script(step: str, custom: list[str] | None = None) -> str:
    """The bash script of one remote step (fixed text: nothing typed by the administrator)."""
    if step == "backup":
        body = """D=/root/avant-maj-$(date +%Y%m%d-%H%M)
install -d -m 0700 "$D"
tar czf "$D/conf.tgz" /opt/zextras/common/conf /opt/zextras/conf 2>/dev/null || [ -s "$D/conf.tgz" ]
Z "postconf -n" > "$D/postconf-n.txt"
Z "postconf -M" > "$D/postconf-M.txt"
Z "zmcontrol -v" > "$D/version.txt" || true
dpkg-query -W 'carbonio*' 'service-discover*' > "$D/packages.txt" 2>/dev/null || true
cp -a /etc/apt/sources.list.d "$D/apt-sources" 2>/dev/null || true
n=$(grep -cE "smtp-amavis|:10025" "$D/postconf-M.txt" || true)
echo "$D" > "$W/backup.dir"
echo "$n" > "$W/amavis.count"
ls -l "$D"
echo "configuration saved in $D (antivirus circuit of Postfix: $n lines)"
"""
    elif step == "stop":
        body = """Z "zmcontrol stop" || true
Z "zmcontrol status" || true
"""
    elif step == "upgrade":
        body = """apt-get update -q
apt-get -y -q -o Dpkg::Options::=--force-confold -o Dpkg::Options::=--force-confdef \\
    full-upgrade
dpkg --audit || true
echo "now: $(Z 'zmcontrol -v' 2>/dev/null || echo '?')"
"""
    elif step == "postfix":
        body = """D=$(cat "$W/backup.dir")
before=$(cat "$W/amavis.count")
n=$(amavis)
echo "antivirus circuit of Postfix: $n lines (before the update: $before)"
if [ "$n" -lt 2 ] && [ "$before" -ge 2 ]; then
    echo "master.cf overwritten by the update: the saved one is put back"
    cp -a /opt/zextras/common/conf/master.cf /opt/zextras/common/conf/master.cf.casse
    (cd / && tar xzpf "$D/conf.tgz" opt/zextras/common/conf/master.cf)
    Z "postfix check"
    n=$(amavis)
    echo "antivirus circuit now: $n lines"
    [ "$n" -ge 2 ] || { echo "still missing: see docs/carbonio-update.md"; exit 1; }
    if Z "postfix status" >/dev/null 2>&1; then Z "postfix reload"; fi
fi
"""
    elif step == "agent":
        body = """dpkg -i --force-confold "$W/agent.deb"
rm -f "$W/agent.deb"
systemctl restart carborewind-agent || true
echo "agent: $(dpkg-query -W -f='${Version}' carborewind-agent)"
"""
    elif step == "custom":
        lines = []
        for name in custom or []:
            lines.append(
                f'echo "== {name}"\n(cd "$W/custom/{name}" && SUDO_USER=root bash ./install.sh)\n'
            )
        lines.append('rm -rf "$W/custom"\n')
        body = "".join(lines)
    elif step == "rollback":
        body = """D=$(cat "$W/backup.dir")
[ -s "$D/conf.tgz" ] || { echo "no saved configuration in $D"; exit 1; }
A=/root/apres-maj-$(date +%Y%m%d-%H%M)
install -d -m 0700 "$A"
tar czf "$A/conf.tgz" /opt/zextras/common/conf /opt/zextras/conf 2>/dev/null || [ -s "$A/conf.tgz" ]
Z "postconf -M" > "$A/postconf-M.txt" 2>/dev/null || true
echo "configuration in place kept in $A"
Z "zmcontrol stop" || true
(cd / && tar xzpf "$D/conf.tgz")
echo "configuration of $D put back"
Z "postfix check" || true
Z "zmcontrol start" || true
"""
    elif step == "mailsend":
        # The addresses are in files written by CarboRewind (checked against EMAIL), never
        # in the text of the script.
        body = """S=/opt/zextras/common/sbin/sendmail
[ -x "$S" ] || S=/usr/sbin/sendmail
F=$(cat "$W/mail.from")
for f in "$W"/mail-*.eml; do
    [ -e "$f" ] || continue
    "$S" -f "$F" -t -oi < "$f"
    echo "handed to Postfix: $(basename "$f" .eml)"
done
rm -f "$W"/mail-*.eml "$W/mail.from"
"""
    elif step == "mailcheck":
        tokens = [x for x in custom or [] if TOKEN.match(x)]
        body = """L=""
for f in /var/log/carbonio.log /var/log/zimbra.log /var/log/mail.log; do
    if [ -s "$f" ]; then L=$f; break; fi
done
[ -n "$L" ] || { echo "no Postfix log found"; exit 1; }
for T in TOKENS; do
    ids=$({ grep -F "message-id=<$T@" "$L" || true; } \\
        | sed -nE 's/.*: ([0-9A-Za-z]+): message-id=.*/\\1/p' | sort -u)
    for id in $ids; do
        grep -E "postfix/(lmtp|smtp|local|virtual|error|bounce)\\[[0-9]+\\]: $id: to=<" "$L" \\
            | sed "s/^/$T /" || true
    done
done
""".replace("TOKENS", " ".join(tokens) or "none")
    elif step == "verify":
        body = """fail=0
bad() { echo "PROBLEM: $1"; fail=1; }
H=$(hostname -f)
echo "version: $(Z 'zmcontrol -v')"
# cbpolicyd asked by Postfix but not running: every sending refused. Disabled (the sending
# limits are handled by CarboRewind), as in docs/carbonio-update.md.
if [ "$(Z 'postconf' | grep -c 10031 || true)" -gt 0 ] \\
        && ! Z "zmcbpolicydctl status" >/dev/null 2>&1; then
    echo "cbpolicyd referenced by Postfix but not running: disabled"
    Z "zmprov ms $H -zimbraServiceEnabled cbpolicyd" || true
    Z "zmconfigdctl restart" || true
    sleep 20
    Z "zmmtactl restart" || true
fi
status=$(Z "zmcontrol status" 2>&1 || true)
echo "$status"
if echo "$status" | grep -qiE "stopped|not running"; then bad "Carbonio services stopped"; fi
units=$(systemctl list-units 'carbonio-*' --all --no-legend | grep -vE ' running| exited' || true)
if [ -n "$units" ]; then echo "$units"; bad "carbonio-* units not running"; fi
n=$(amavis)
echo "antivirus circuit of Postfix: $n lines"
[ "$n" -ge 2 ] || bad "antivirus circuit missing (master.cf)"
for p in 25 465 587 10025; do
    ss -ltn | grep -q ":$p " && echo "port $p: listening" || bad "port $p not listening"
done
if [ -x /usr/local/sbin/lnhc-branding.sh ]; then
    /usr/local/sbin/lnhc-branding.sh --check || /usr/local/sbin/lnhc-branding.sh || true
    /usr/local/sbin/lnhc-branding.sh --check || bad "LNHC branding incomplete"
fi
if ! systemctl is-active --quiet carborewind-agent; then
    systemctl restart carborewind-agent || true
    sleep 5
    systemctl is-active --quiet carborewind-agent || bad "carborewind-agent not running"
fi
D=$(cat "$W/backup.dir" 2>/dev/null || true)
if [ -n "$D" ] && [ -f "$D/postconf-M.txt" ]; then
    echo "master.cf compared with the saved one:"
    diff <(cut -c1-60 "$D/postconf-M.txt") <(Z "postconf -M" | cut -c1-60) || true
fi
exit $fail
"""
    else:  # pragma: no cover - programming error
        raise UpgradeError(f"unknown step {step}")
    return PROLOGUE + body + f'echo "step {step}: done"\n'


# --------------------------------------------------------------------------- mail tests

MAIL_KINDS = {
    "int": "envoi et réception internes",
    "out": "envoi vers l'extérieur",
    "in": "réception depuis l'extérieur (SMTP de secours)",
}
_LOOPBACK_RELAY = re.compile(r"relay=[^,]*\[(127\.\d+\.\d+\.\d+|::1)\]")


async def external_address(db: AsyncSession, cfg: SmtpConfig | None = None) -> str | None:
    """The outside mailbox of the fallback SMTP server of the notifications: its sender, else
    its login when it is an address. None when there is none, or when it is a local domain
    (the message would not leave the server)."""
    cfg = cfg or await load_config(db)
    if not cfg.has_fallback:
        return None
    for candidate in (cfg.fallback_sender, cfg.fallback_username):
        address = (candidate or "").strip().lower()
        if EMAIL.match(address):
            local = await db.scalar(
                select(func.count()).where(Domain.name == address.rpartition("@")[2])
            )
            return None if local else address
    return None


async def local_mailbox(db: AsyncSession, address: str) -> str | None:
    """``address`` when it is a mailbox known to CarboRewind (not deleted), else None."""
    address = address.strip().lower()
    if not EMAIL.match(address):
        return None
    found = await db.scalar(
        select(Account.email).where(
            func.lower(Account.email) == address,
            Account.status.in_([AccountStatus.ACTIVE, AccountStatus.LOCKED]),
        )
    )
    return address if found else None


def mail_message(sender: str, recipient: str, token: str, kind: str) -> bytes:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = f"[CarboRewind] Test après mise à jour Carbonio : {MAIL_KINDS[kind]}"
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = f"<{token}@carborewind.local>"
    msg["Auto-Submitted"] = "auto-generated"
    msg.set_content(
        "Message de test envoyé par CarboRewind après la mise à jour de Carbonio.\n"
        "Il peut être supprimé.\n"
    )
    return msg.as_bytes()


def mail_result(out: str, token: str, kind: str) -> tuple[str, str]:
    """("sent" | "bounced" | "deferred" | "waiting", detail) of one test message, from the
    Postfix log lines printed by the ``mailcheck`` script."""
    lines = [line[len(token) + 1 :] for line in out.splitlines() if line.startswith(token + " ")]
    for line in lines:
        if "status=bounced" in line or "status=expired" in line:
            return "bounced", line.split("status=", 1)[1][:200]
    for line in lines:
        if "status=sent" not in line:
            continue
        if kind in ("int", "in") and "postfix/lmtp[" in line:
            return "sent", "delivered to the mailbox"
        if kind == "out" and "postfix/smtp[" in line and not _LOOPBACK_RELAY.search(line):
            relay = re.search(r"relay=([^,]*)", line)
            return "sent", f"accepted by {relay.group(1) if relay else '?'}"
    for line in reversed(lines):
        if "status=deferred" in line:
            return "deferred", line.split("status=", 1)[1][:200]
    return "waiting", ""


# --------------------------------------------------------------------------- the run


async def _flush(
    factory: async_sessionmaker[AsyncSession], step: str, lines: list[str], **changes: Any
) -> None:
    async with factory() as db, db.begin():
        state = await load(db)
        entry = state.setdefault("steps", _empty_steps()).setdefault(
            step, {"status": "pending", "log": [], "error": None}
        )
        entry["log"] = (entry.get("log", []) + lines)[-LOG_LINES:]
        entry.update(changes)
        if changes.get("status") == "running":
            state["current"] = step
        await save(db, state)


async def _set(factory: async_sessionmaker[AsyncSession], **changes: Any) -> None:
    async with factory() as db, db.begin():
        state = await load(db)
        state.update(changes)
        await save(db, state)


async def _status(factory: async_sessionmaker[AsyncSession]) -> str | None:
    async with factory() as db:
        return (await load(db)).get("status")


async def _step_done(factory: async_sessionmaker[AsyncSession], step: str) -> bool:
    async with factory() as db:
        state = await load(db)
    return bool(state.get("steps", {}).get(step, {}).get("status") == "done")


async def stale_accounts(db: AsyncSession, hours: int = 26) -> int:
    """Active mailboxes without a backup in the last ``hours`` (shown before starting)."""
    since = datetime.now(UTC) - timedelta(hours=hours)
    fresh = select(Snapshot.account_id).where(Snapshot.taken_at >= since)
    return int(
        await db.scalar(
            select(func.count()).where(
                Account.status.in_([AccountStatus.ACTIVE, AccountStatus.LOCKED]),
                Account.id.not_in(fresh),
            )
        )
        or 0
    )


async def set_replication(factory: async_sessionmaker[AsyncSession], pause: bool) -> str:
    """Suspend the standby replication (remembering it was on), or put it back."""
    async with factory() as db, db.begin():
        state = await load(db)
        cfg = await standby.load(db)
        if pause:
            if not cfg.enabled:
                return "standby replication already off"
            state["replication_paused"] = True
            await standby.save(db, standby.StandbyConfig(False, cfg.interval_minutes))
            await save(db, state)
            return "standby replication suspended"
        if not state.get("replication_paused"):
            return "standby replication was not suspended: nothing to do"
        await standby.save(db, standby.StandbyConfig(True, cfg.interval_minutes))
        state["replication_paused"] = False
        await save(db, state)
        return "standby replication turned back on"


async def run(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    connect: Callable[..., Any] | None = None,
    wait: float = 1.0,
) -> None:
    """Carry out (or resume) the queued update. Started by the scheduler.

    ``wait``: multiplier of the pauses (reboot, checks); tests pass 0."""
    if connect is None:
        key = ssh_key(settings)
        connect = partial(UpgradeRemote, key_filename=str(key) if key else None)
    async with factory() as db, db.begin():
        state = await load(db)
        if state.get("status") != "queued":
            return
        password = await take_secret(db, settings)
        if password is None:
            state["status"], state["error"] = "interrupted", "password expired: start again"
            await save(db, state)
            return
        state["status"], state["error"] = "running", None
        state.setdefault("steps", _empty_steps())
        await save(db, state)
    try:
        await _steps(factory, settings, Target(**state["target"]), password, connect, wait)
        await _set(factory, status="done", finished_at=_now())
        async with factory() as db, db.begin():
            final = await load(db)
            await notify(
                db,
                "carbonio_upgrade_done",
                server=final.get("hostname") or final["target"]["ip"],
                version=final.get("version_after") or "?",
                before=final.get("version_before") or "?",
            )
    except _CancelledError:
        log.info("carbonio upgrade cancelled")
    except Exception as exc:  # keep a readable state whatever happens
        if await _status(factory) != "running":
            return
        error = str(exc) if isinstance(exc, (UpgradeError, RebuildError)) else repr(exc)[:500]
        if not isinstance(exc, (UpgradeError, RebuildError)):
            log.exception("carbonio upgrade failed")
        await _set(factory, status="failed", error=error)
        async with factory() as db, db.begin():
            final = await load(db)
            await notify(
                db,
                "carbonio_upgrade_failed",
                server=final.get("hostname") or final["target"]["ip"],
                step=dict(STEPS).get(final.get("current") or "", "?"),
                error=error[:300],
                paused="oui" if final.get("replication_paused") else "non",
            )
    finally:
        password = ""


async def _steps(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    t: Target,
    password: str,
    connect: Callable[..., Any],
    wait: float,
) -> None:
    buffer = _Buffer([password])

    async def in_thread(fn: Callable[[], Any], step: str) -> Any:
        task = asyncio.create_task(asyncio.to_thread(fn))
        while not task.done():
            await asyncio.wait({task}, timeout=2)
            lines = buffer.take()
            if lines:
                await _flush(factory, step, lines)
        lines = buffer.take()
        if lines:
            await _flush(factory, step, lines)
        return task.result()

    def opener() -> Any:
        return connect(t.ip, t.port, t.username, password, t.fingerprint)

    async def start(step: str) -> bool:
        """False when the step is already done (resumed run)."""
        if await _status(factory) != "running":
            raise _CancelledError
        if await _step_done(factory, step):
            await _flush(factory, step, ["already done: skipped"])
            return False
        await _flush(factory, step, [], status="running", started=_now(), error=None)
        return True

    async def done(step: str, *lines: str) -> None:
        await _flush(factory, step, list(lines), status="done", finished=_now())

    async def failed(step: str, error: str) -> None:
        await _flush(factory, step, [], status="failed", error=error, finished=_now())
        raise UpgradeError(f"step « {dict(STEPS)[step]} » failed: {error}")

    async def run_script(
        remote: Any, step: str, extra: list[str] | None = None, log: str | None = None
    ) -> int:
        """Upload and run the script of ``step``; its output goes to the log of ``log``."""
        log = log or step
        text = script(step, extra)
        await in_thread(partial(remote.put, f"{WORK}/{step}.sh", text.encode(), 0o700), log)
        code, _ = await in_thread(
            partial(remote.run, f"bash {WORK}/{step}.sh", on_line=buffer.add), log
        )
        return int(code)

    # check
    await _flush(factory, "check", [], status="running", started=_now(), error=None)
    remote = await in_thread(opener, "check")
    try:
        await in_thread(remote.workdir, "check")
        _, hostname = await in_thread(partial(remote.run, "hostname -f"), "check")
        _, version = await in_thread(partial(remote.run, "su - zextras -c 'zmcontrol -v'"), "check")
        mesh, _ = await in_thread(partial(remote.run, f"test -s {MESH_PASSWORD}"), "check")
        if mesh != 0:
            await failed("check", f"{MESH_PASSWORD} missing: pending-setups would block")
        async with factory() as db, db.begin():
            state = await load(db)
            state["hostname"] = hostname.strip().splitlines()[-1] if hostname.strip() else t.ip
            if not state.get("version_before"):
                state["version_before"] = version.strip().splitlines()[-1] if version else None
            await save(db, state)
        await done("check", f"connected to {t.ip} ({t.fingerprint})", version.strip())

        if await start("replication"):
            await done("replication", await set_replication(factory, pause=True))

        for step in ("backup", "stop", "upgrade"):
            if await start(step):
                code = await run_script(remote, step)
                if code != 0:
                    await failed(step, f"exit code {code}")
                await done(step)

        if await start("pending"):
            _, mesh_password = await in_thread(
                partial(remote.run, f"cat {MESH_PASSWORD}"), "pending"
            )
            secret = mesh_password.strip().splitlines()[-1] if mesh_password.strip() else ""
            buffer.masked.append(secret)
            prompt = re.compile(r"(password|passphrase|secret|key)[^\n]*[:?]\s*$", re.I)
            clean = False
            for attempt in range(3):
                code, out = await in_thread(
                    partial(
                        remote.run_pty,
                        "pending-setups -a",
                        secret,
                        prompt=prompt,
                        on_line=buffer.add,
                    ),
                    "pending",
                )
                if "no pending-setups" in out.lower() or "no pending setups" in out.lower():
                    clean = True
                    break
                buffer.add(f"pending-setups: exit code {code}, run again ({attempt + 2}/3)")
            secret = ""
            if not clean:
                await failed("pending", "setups still pending after 3 runs")
            await done("pending")

        if await start("postfix"):
            code = await run_script(remote, "postfix")
            if code != 0:
                await failed("postfix", f"exit code {code}")
            await done("postfix")

        if await start("agent"):
            package = agent_update.published()
            if not t.agent:
                await done("agent", "not asked")
            elif package is None:
                await failed("agent", "no agent package on this server: re-run install-server.sh")
            else:
                await in_thread(
                    partial(remote.put_file, f"{WORK}/agent.deb", package["path"]), "agent"
                )
                code = await run_script(remote, "agent")
                if code != 0:
                    await failed("agent", f"exit code {code}")
                await done("agent", f"package {package['version']} installed")

        if await start("custom"):
            packages = custom_packages() if t.custom else []
            if not packages:
                await done("custom", "nothing to install" if t.custom else "not asked")
            else:
                for name, files in packages:
                    folder = f"{WORK}/custom/{name}"
                    await in_thread(partial(remote.mkdirs, folder), "custom")
                    for f in files:
                        mode = 0o700 if f.suffix == ".sh" else 0o600
                        await in_thread(
                            partial(remote.put, f"{folder}/{f.name}", f.read_bytes(), mode),
                            "custom",
                        )
                code = await run_script(remote, "custom", [n for n, _ in packages])
                if code != 0:
                    await failed("custom", f"exit code {code}")
                await done("custom", ", ".join(n for n, _ in packages))

        rebooted_at = datetime.now(UTC)
        if await start("reboot"):
            if t.reboot:
                await in_thread(
                    partial(remote.run, "systemd-run --on-active=5 /bin/systemctl reboot"),
                    "reboot",
                )
                buffer.add("reboot asked; waiting for the server")
                await in_thread(remote.close, "reboot")
                await asyncio.sleep(60 * wait)
                remote = await _reconnect(opener, in_thread, buffer, wait)
            else:
                await in_thread(
                    partial(remote.run, "su - zextras -c 'zmcontrol start'", on_line=buffer.add),
                    "reboot",
                )
            await _wait_carbonio(remote, in_thread, buffer, wait)
            await done("reboot")

        if await start("verify"):
            code = 1
            for attempt in range(4):
                code = await run_script(remote, "verify")
                if code == 0:
                    break
                buffer.add(f"checks not all good: again in 1 minute ({attempt + 2}/4)")
                await asyncio.sleep(60 * wait)
            if code != 0:
                await failed("verify", "see the problems above")
            _, version = await in_thread(
                partial(remote.run, "su - zextras -c 'zmcontrol -v'"), "verify"
            )
            await _set(factory, version_after=version.strip().splitlines()[-1] if version else None)
            if t.agent_id:
                await _wait_agent(factory, t.agent_id, rebooted_at, buffer, wait)
            await done("verify")

        async def mail_tests(step: str) -> list[str]:
            """Send the test messages and follow them in the Postfix log: the problems."""
            mailbox = t.test_mailbox or ""
            if not EMAIL.match(mailbox):
                return ["no test mailbox"]
            run_id = secrets.token_hex(6)
            tests = {"int": (f"crw-{run_id}-int", mailbox)}
            if t.external and EMAIL.match(t.external):
                tests["out"] = (f"crw-{run_id}-out", t.external)
                if t.inbound:
                    tests["in"] = (f"crw-{run_id}-in", mailbox)
                else:
                    buffer.add(
                        "réception depuis l'extérieur non testée : le MX pointe vers le "
                        "principal, pas vers ce serveur"
                    )
            else:
                buffer.add(
                    "tests externes non faits : pas d'adresse extérieure pour le SMTP de "
                    "secours (Paramètres → Notifications)"
                )
            for kind in ("int", "out"):
                if kind in tests:
                    token, recipient = tests[kind]
                    data = mail_message(mailbox, recipient, token, kind)
                    await in_thread(
                        partial(remote.put, f"{WORK}/mail-{kind}.eml", data, 0o600), step
                    )
            await in_thread(
                partial(remote.put, f"{WORK}/mail.from", f"{mailbox}\n".encode(), 0o600), step
            )
            problems: list[str] = []
            if await run_script(remote, "mailsend", log=step) != 0:
                problems.append("sendmail refused the test messages")
            if "in" in tests:
                token, recipient = tests["in"]
                async with factory() as db:
                    smtp = await load_config(db)
                fallback = smtp.fallback()
                fallback.sender = t.external or fallback.sender
                try:
                    await asyncio.to_thread(
                        send_mail,
                        settings,
                        fallback,
                        [recipient],
                        f"[CarboRewind] Test après mise à jour Carbonio : {MAIL_KINDS['in']}",
                        "Message de test envoyé par CarboRewind. Il peut être supprimé.\n",
                        f"<{token}@carborewind.local>",
                    )
                    buffer.add(f"envoyé par le SMTP de secours ({fallback.host}) à {recipient}")
                except (SmtpError, SecretKeyError) as exc:
                    problems.append(f"{MAIL_KINDS['in']} : SMTP de secours en échec ({exc})")
                    del tests["in"]
            tokens = [token for token, _ in tests.values()]
            results: dict[str, tuple[str, str]] = {}
            for _ in range(MAIL_WAIT_POLLS):
                await in_thread(
                    partial(
                        remote.put,
                        f"{WORK}/mailcheck.sh",
                        script("mailcheck", tokens).encode(),
                        0o700,
                    ),
                    step,
                )
                _, out = await in_thread(partial(remote.run, f"bash {WORK}/mailcheck.sh"), step)
                results = {k: mail_result(out, token, k) for k, (token, _) in tests.items()}
                if all(r[0] in ("sent", "bounced") for r in results.values()):
                    break
                await asyncio.sleep(20 * wait)
            for kind, (status, detail) in results.items():
                label = MAIL_KINDS[kind]
                if status == "sent":
                    buffer.add(f"OK {label} : {detail}")
                elif status == "bounced":
                    problems.append(f"{label} : rejeté ({detail})")
                elif status == "deferred":
                    problems.append(f"{label} : en attente au bout de 10 min ({detail})")
                else:
                    problems.append(f"{label} : message introuvable au bout de 10 min")
            for problem in problems:
                buffer.add(f"PROBLÈME : {problem}")
            lines = buffer.take()
            if lines:
                await _flush(factory, step, lines)
            return problems

        if await start("mailtest"):
            if not t.mailtest:
                await done("mailtest", "not asked")
            else:
                problems = await mail_tests("mailtest")
                if not problems:
                    await done("mailtest")
                else:
                    error = "; ".join(problems)
                    await _flush(
                        factory, "mailtest", [], status="failed", error=error, finished=_now()
                    )
                    if not t.rollback:
                        raise UpgradeError(
                            f"mail tests failed: {error} (configuration not restored: option off)"
                        )
                    if await start("rollback"):
                        code = await run_script(remote, "rollback")
                        if code != 0:
                            await failed("rollback", f"exit code {code}")
                        await _wait_carbonio(remote, in_thread, buffer, wait, "rollback")
                        again = await mail_tests("rollback")
                        await done(
                            "rollback",
                            "tests after the restore: "
                            + ("all good" if not again else "; ".join(again)),
                        )
                        raise UpgradeError(
                            f"mail tests failed: {error}; saved configuration put back "
                            "(the configuration of the update is in /root/apres-maj-<date>); "
                            "after the restore: "
                            + ("mail works" if not again else "; ".join(again))
                        )
                    raise UpgradeError(f"mail tests failed: {error}")
        if await start("rollback"):
            await done("rollback", "not needed")
        await in_thread(partial(remote.run, f"rm -f {WORK}/*.sh"), "verify")
    finally:
        remote.close()

    if await start("resume"):
        await done("resume", await set_replication(factory, pause=False))


async def _reconnect(
    opener: Callable[[], Any],
    in_thread: Callable[..., Any],
    buffer: _Buffer,
    wait: float,
) -> Any:
    """SSH again after the reboot (same host key), for up to 15 minutes."""
    deadline = time.monotonic() + 15 * 60 * max(wait, 0.001)
    while True:
        try:
            remote = await in_thread(opener, "reboot")
        except RebuildError as exc:
            if "key changed" in str(exc) or time.monotonic() > deadline:
                raise
            buffer.add("server not reachable yet")
            await asyncio.sleep(15 * wait)
            continue
        buffer.add("server back")
        return remote


async def _wait_carbonio(
    remote: Any,
    in_thread: Callable[..., Any],
    buffer: _Buffer,
    wait: float,
    step: str = "reboot",
) -> None:
    """``zmcontrol status`` without a stopped service, for up to 20 minutes."""
    for _ in range(60):
        code, out = await in_thread(partial(remote.run, "su - zextras -c 'zmcontrol status'"), step)
        if code == 0 and "stopped" not in out.lower():
            buffer.add("Carbonio services running")
            return
        buffer.add("Carbonio still starting")
        await asyncio.sleep(20 * wait)
    raise UpgradeError("Carbonio services still not all running 20 minutes after the start")


async def _wait_agent(
    factory: async_sessionmaker[AsyncSession],
    agent_id: str,
    since: datetime,
    buffer: _Buffer,
    wait: float,
) -> None:
    """The agent of this server reports to CarboRewind again (10 minutes at most)."""
    for _ in range(60):
        async with factory() as db:
            agent = await db.get(Agent, uuid.UUID(agent_id))
        if agent is None or agent.status is not AgentStatus.ACTIVE:
            buffer.add("agent unknown to CarboRewind: not waited for")
            return
        if agent.last_heartbeat_at and agent.last_heartbeat_at >= since:
            buffer.add(f"agent {agent.name} reports again (version {agent.version})")
            return
        await asyncio.sleep(10 * wait)
    raise UpgradeError("the CarboRewind agent did not report within 10 minutes")


def check_target_ip(value: str) -> str:
    try:
        return check_ip(value)
    except RebuildError as exc:
        raise UpgradeError(str(exc)) from exc
