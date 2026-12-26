"""Rebuild the Carbonio server from scratch on a new VM, from the interface.

Menu Reconstruction: the administrator gives the address of a freshly installed Ubuntu
VM, an account that can become root (root itself, or a sudoer) with its password, and the
repository key (``repository.key``). CarboRewind then, over SSH:

1. checks the system, sets the host name, installs Carbonio CE (Zextras and PostgreSQL
   repositories, packages, ``carbonio-bootstrap``, Service Discover, databases);
2. recreates the domains and the dedicated admin account of CarboRewind;
3. installs the agent with the restored repository key, mounts the NAS the way the agent
   does it (``storage apply``) and checks that the backups decrypt;
4. enrols the agent with the **standby** role: the standby replication recreates every
   account and writes its latest backup into it;
5. once every mailbox is replayed, the administrator switches over (Serveur de secours →
   Basculer), which makes the new server the primary one.

Safety:

- the password and the key are kept encrypted (CARBOREWIND_SECRET_KEY) only until the
  scheduler picks the rebuild up; then only in memory, and erased from the VM once used;
- the host key of the VM is shown at the check and must be confirmed: the rebuild refuses
  to talk to another machine;
- no command is built from what the administrator typed: each step uploads a script
  generated from validated values (host name, domains from the inventory, generated
  passwords; every value quoted) and runs a fixed command (``bash <work dir>/<step>.sh``);
- every step leaves a marker on the VM: a failed or interrupted rebuild resumes at the step
  that did not finish.

The installation of Carbonio CE follows the official single-server procedure (Ubuntu 22.04
and 24.04); its installer changes between versions: try it on a test VM first.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import shlex
import socket
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from . import audit, standby, storage_settings
from .config import Settings
from .db.models import (
    Account,
    AccountStatus,
    ActorType,
    Agent,
    AgentStatus,
    AppSetting,
    Domain,
    Job,
    JobKind,
    JobStatus,
    Outcome,
    Snapshot,
    SnapshotStatus,
    StandbyState,
)
from .notifications import SecretKeyError, decrypt, encrypt, notify
from .pki import token_digest

log = logging.getLogger(__name__)

KEY = "rebuild"
SECRETS_SETTING = "rebuild_secret"
# On the new VM: created 0700 by the SSH user, kept between attempts (step markers).
WORK = "/var/tmp/carborewind-rebuild"  # noqa: S108
AGENT_DEB_DIR = Path("/opt/carborewind/agent-dist")
LOG_LINES = 400
SECRET_TTL = timedelta(hours=2)
REPLAY_TIMEOUT = timedelta(hours=72)
HOSTNAME = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.){2,}[a-z]{2,63}$")
DOMAIN = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
USERNAME = re.compile(r"^[a-z_][a-z0-9_.-]{0,31}$")
PACKAGE = re.compile(r"^[a-z0-9][a-z0-9.+-]{1,80}$")
# Carbonio CE, single server (official procedure; adjust in the form for another version).
DEFAULT_PACKAGES = [
    "service-discover-server",
    "carbonio-directory-server",
    "carbonio-proxy",
    "carbonio-webui",
    "carbonio-files-ui",
    "carbonio-mta",
    "carbonio-appserver",
    "carbonio-user-management",
    "carbonio-files-ce",
    "carbonio-files-public-folder-ui",
    "carbonio-files-db",
    "carbonio-tasks-ce",
    "carbonio-tasks-db",
    "carbonio-tasks-ui",
    "carbonio-storages-ce",
    "carbonio-preview-ce",
    "carbonio-docs-connector-ce",
    "carbonio-docs-editor",
    "carbonio-admin-ui",
    "carbonio-admin-console-ui",
    "carbonio-admin-login-ui",
    "postgresql-16",
]

STEPS: list[tuple[str, str]] = [
    ("check", "Vérification du serveur"),
    ("system", "Nom d'hôte et mise à jour du système"),
    ("repo", "Dépôts Carbonio CE et PostgreSQL"),
    ("packages", "Installation des paquets Carbonio CE"),
    ("bootstrap", "Configuration initiale de Carbonio"),
    ("discover", "Service Discover"),
    ("databases", "Bases de données de Carbonio"),
    ("carbonio", "Contrôle des services Carbonio"),
    ("provision", "Domaines et compte de service CarboRewind"),
    ("agent", "Agent CarboRewind et clé du dépôt"),
    ("storage", "Montage du NAS et vérification des sauvegardes"),
    ("enroll", "Enrôlement de l'agent (rôle secours)"),
    ("replicate", "Recréation des boîtes depuis les sauvegardes"),
]
STEP_IDS = [s for s, _ in STEPS]
REMOTE_STEPS = STEP_IDS[1:-1]  # run as scripts on the VM


class RebuildError(Exception):
    pass


class _CancelledError(Exception):
    """The rebuild was cancelled from the interface between two steps."""


async def _status(factory: async_sessionmaker[AsyncSession]) -> str | None:
    async with factory() as db:
        value = (await load(db)).get("status")
        return str(value) if value else None


# --------------------------------------------------------------------------- validation


def check_ip(value: str) -> str:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError as exc:
        raise RebuildError(f"{value!r} is not an IP address") from exc


def check_hostname(value: str) -> str:
    name = value.strip().lower().rstrip(".")
    if not HOSTNAME.match(name):
        raise RebuildError(f"{value!r} is not a full host name (e.g. mail.example.org)")
    return name


def check_username(value: str) -> str:
    name = value.strip()
    if not USERNAME.match(name):
        raise RebuildError(f"{value!r} is not a valid user name")
    return name


def check_key(value: str) -> str:
    text = value.strip().splitlines()[0].strip() if value.strip() else ""
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise RebuildError("the repository key is not valid base64") from exc
    if len(raw) != 32:
        raise RebuildError("the repository key must hold 32 bytes (content of repository.key)")
    return text


def check_packages(values: list[str]) -> list[str]:
    out = []
    for value in values:
        name = value.strip()
        if not name:
            continue
        if not PACKAGE.match(name):
            raise RebuildError(f"invalid package name {value!r}")
        out.append(name)
    if not out:
        raise RebuildError("no package to install")
    return out


def fingerprint(key_bytes: bytes) -> str:
    """OpenSSH style: SHA256:<base64 without padding>."""
    return "SHA256:" + base64.b64encode(hashlib.sha256(key_bytes).digest()).decode().rstrip("=")


def new_secret(length: int = 24) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


# --------------------------------------------------------------------------- state


@dataclass
class Target:
    ip: str
    port: int
    username: str
    hostname: str
    api_ip: str | None
    fingerprint: str
    packages: list[str] = field(default_factory=lambda: list(DEFAULT_PACKAGES))


def _empty_steps() -> dict[str, dict[str, Any]]:
    return {s: {"status": "pending", "log": [], "error": None} for s in STEP_IDS}


async def load(db: AsyncSession) -> dict[str, Any]:
    row = await db.get(AppSetting, KEY)
    return dict(row.value) if row else {"status": "idle"}


async def save(db: AsyncSession, state: dict[str, Any], key: str = KEY) -> None:
    state = {**state, "updated_at": datetime.now(UTC).isoformat()}
    await db.execute(
        insert(AppSetting)
        .values(key=key, value=state, updated_at=func.now())
        .on_conflict_do_update(
            index_elements=["key"], set_={"value": state, "updated_at": func.now()}
        )
    )


async def drop_secrets(db: AsyncSession) -> None:
    await db.execute(delete(AppSetting).where(AppSetting.key == SECRETS_SETTING))


async def store_secrets(
    db: AsyncSession, settings: Settings, password: str, repository_key: str | None
) -> None:
    try:
        value = {
            "password": encrypt(settings, password),
            "key": encrypt(settings, repository_key) if repository_key else None,
            "at": datetime.now(UTC).isoformat(),
        }
    except SecretKeyError as exc:
        raise RebuildError(str(exc)) from exc
    await save(db, value, SECRETS_SETTING)


async def take_secrets(db: AsyncSession, settings: Settings) -> tuple[str, str | None] | None:
    """Decrypt and erase the secrets (the scheduler keeps them in memory only)."""
    row = await db.get(AppSetting, SECRETS_SETTING)
    if row is None:
        return None
    data = dict(row.value)
    await drop_secrets(db)
    if datetime.fromisoformat(data["at"]) < datetime.now(UTC) - SECRET_TTL:
        return None
    return decrypt(settings, data["password"]), (
        decrypt(settings, data["key"]) if data.get("key") else None
    )


async def defaults(db: AsyncSession, settings: Settings) -> dict[str, Any]:
    """What the form proposes: the host name and domains of the current server."""
    primary = await db.scalar(
        select(Agent)
        .where(Agent.role == standby.PRIMARY, Agent.status != AgentStatus.PENDING)
        .order_by(Agent.last_heartbeat_at.desc().nulls_last())
        .limit(1)
    )
    domains = sorted(await db.scalars(select(Domain.name)))
    api_host = server_name()
    api_ip = None
    if api_host:
        try:
            api_ip = socket.gethostbyname(api_host)
        except OSError:
            api_ip = None
    storage = await storage_settings.load(db)
    return {
        "hostname": primary.hostname if primary else None,
        "domains": domains,
        "api_host": api_host,
        "api_ip": api_ip,
        "packages": DEFAULT_PACKAGES,
        "agent_package": agent_package() is not None,
        "storage_ready": storage.revision > 0 and bool(storage.primary),
        "copy2": storage.copy is not None,
        "accounts": await db.scalar(
            select(func.count()).where(
                Account.status.in_([AccountStatus.ACTIVE, AccountStatus.LOCKED])
            )
        ),
    }


def server_name() -> str | None:
    value = os.environ.get("SERVER_NAME", "").strip().lower()
    return value if value and DOMAIN.match(value) else None


def agent_package(directory: Path | None = None) -> Path | None:
    directory = directory or AGENT_DEB_DIR
    debs = sorted(directory.glob("carborewind-agent_*_amd64.deb")) if directory.is_dir() else []
    return debs[-1] if debs else None


# --------------------------------------------------------------------------- SSH


class _Recorder:
    """paramiko host key policy: remember the key, accept it only if it is the expected one."""

    def __init__(self, expected: str | None) -> None:
        self.expected = expected
        self.seen: str | None = None
        self.kind: str | None = None

    def missing_host_key(self, client: Any, hostname: str, key: Any) -> None:
        self.seen = fingerprint(key.asbytes())
        self.kind = key.get_name()
        if self.expected is not None and self.seen != self.expected:
            raise RebuildError(
                f"the server's key changed ({self.seen}, expected {self.expected}): "
                "another machine answers at this address"
            )


class Remote:
    """One SSH session to the new VM (paramiko, blocking: run it in a thread)."""

    def __init__(
        self,
        ip: str,
        port: int,
        username: str,
        password: str,
        expected_fingerprint: str | None,
        connect_timeout: float = 15.0,
        key_filename: str | None = None,
    ) -> None:
        """``key_filename``: private key used when ``password`` is empty."""
        import paramiko

        self.username = username
        self._password = password
        self.policy = _Recorder(expected_fingerprint)
        self.client = paramiko.SSHClient()
        self.client.set_missing_host_key_policy(self.policy)  # type: ignore[arg-type]
        try:
            self.client.connect(
                ip,
                port=port,
                username=username,
                password=password or None,
                key_filename=key_filename if not password else None,
                look_for_keys=False,
                allow_agent=False,
                timeout=connect_timeout,
                auth_timeout=connect_timeout,
                banner_timeout=connect_timeout,
            )
        except RebuildError:
            raise
        except paramiko.AuthenticationException as exc:
            raise RebuildError(
                "SSH: user name or password refused"
                if password
                else "SSH: the key of CarboRewind is refused (not in /root/.ssh/authorized_keys)"
            ) from exc
        except (OSError, paramiko.SSHException) as exc:
            raise RebuildError(f"SSH: cannot connect to {ip}:{port} ({exc})") from exc
        transport = self.client.get_transport()
        if transport is not None:
            transport.set_keepalive(30)

    def close(self) -> None:
        self.client.close()

    def run(
        self,
        command: str,
        *,
        as_root: bool = True,
        on_line: Callable[[str], None] | None = None,
        timeout: float = 4 * 3600,
        keep: int = 200,
    ) -> tuple[int, str]:
        """Run a fixed command; with ``as_root`` through sudo when the user is not root (the
        password goes to sudo on stdin, never on a command line). Returns the exit code and
        the last ``keep`` lines of the output."""
        sudo = as_root and self.username != "root"
        # -k: sudo always reads the password, so it never falls through to the command.
        full = f"sudo -k -S -p '' {command}" if sudo else command
        transport = self.client.get_transport()
        if transport is None:
            raise RebuildError("SSH session closed")
        channel = transport.open_session()
        channel.set_combine_stderr(True)
        channel.exec_command(full)
        if sudo:
            channel.sendall((self._password + "\n").encode())
        channel.shutdown_write()
        output: list[str] = []
        buffer = b""
        deadline = time.monotonic() + timeout
        while True:
            if channel.recv_ready():
                buffer += channel.recv(65536)
                *lines, buffer = buffer.split(b"\n")
                for raw in lines:
                    line = raw.decode("utf-8", "replace").rstrip("\r")
                    output.append(line)
                    if on_line:
                        on_line(line)
            elif channel.exit_status_ready():
                if buffer:
                    line = buffer.decode("utf-8", "replace")
                    output.append(line)
                    if on_line:
                        on_line(line)
                break
            elif time.monotonic() > deadline:
                channel.close()
                raise RebuildError(f"timeout after {int(timeout)} s")
            else:
                time.sleep(0.2)
        return channel.recv_exit_status(), "\n".join(output[-keep:])

    def put(self, path: str, data: bytes, mode: int = 0o600) -> None:
        sftp = self.client.open_sftp()
        try:
            with sftp.open(path, "wb") as fh:
                fh.write(data)
            sftp.chmod(path, mode)
        finally:
            sftp.close()

    def put_file(self, path: str, source: Path) -> None:
        sftp = self.client.open_sftp()
        try:
            sftp.put(str(source), path)
            sftp.chmod(path, 0o600)
        finally:
            sftp.close()

    def workdir(self) -> None:
        sftp = self.client.open_sftp()
        try:
            try:
                sftp.stat(WORK)
            except OSError:
                sftp.mkdir(WORK, 0o700)
            sftp.chmod(WORK, 0o700)
        finally:
            sftp.close()


def probe(ip: str, port: int, username: str, password: str) -> dict[str, Any]:
    """The check of the form: host key, system, memory, disk, Carbonio already there."""
    remote = Remote(ip, port, username, password, None)
    try:
        _, os_release = remote.run("cat /etc/os-release", as_root=False)
        info = dict(line.split("=", 1) for line in os_release.splitlines() if "=" in line)
        code, whoami = remote.run("id -u", as_root=True)
        _, mem = remote.run("awk '/MemTotal/ {print $2}' /proc/meminfo", as_root=False)
        _, disk = remote.run("df -Pk / | awk 'NR==2 {print $4}'", as_root=False)
        installed, _ = remote.run("test -x /opt/zextras/bin/zmcontrol", as_root=False)
        _, hostname = remote.run("hostname -f", as_root=False)
    finally:
        remote.close()
    distro = info.get("ID", "").strip('"')
    version = info.get("VERSION_ID", "").strip('"')
    memory_gb = round(int(mem.strip() or 0) / 1024 / 1024, 1)
    disk_gb = round(int(disk.strip() or 0) / 1024 / 1024, 1)
    problems = []
    if distro != "ubuntu" or version not in ("22.04", "24.04"):
        problems.append(f"Ubuntu 22.04 or 24.04 expected, found {distro} {version}")
    if code != 0 or whoami.strip().splitlines()[-1:] != ["0"]:
        problems.append("this account cannot become root (sudo refused)")
    if memory_gb < 7.5:
        problems.append(f"{memory_gb} GB of memory: Carbonio needs at least 8 GB")
    if disk_gb < 40:
        problems.append(f"{disk_gb} GB free on /: Carbonio needs at least 40 GB")
    return {
        "fingerprint": remote.policy.seen,
        "key_type": remote.policy.kind,
        "system": f"{info.get('PRETTY_NAME', '').strip(chr(34))}",
        "memory_gb": memory_gb,
        "disk_gb": disk_gb,
        "carbonio_installed": installed == 0,
        "current_hostname": hostname.strip(),
        "problems": problems,
    }


# --------------------------------------------------------------------------- step scripts


@dataclass
class Plan:
    """Everything the scripts need, validated, plus the secrets generated for this run."""

    target: Target
    domains: list[str]
    api_host: str
    api_url: str
    api_ca: bytes
    admin_name: str
    storage_request: dict[str, Any] | None
    repository_key: str | None
    discover_secret: str = field(default_factory=new_secret)
    db_password: str = field(default_factory=new_secret)
    admin_password: str = field(default_factory=new_secret)
    enrol_token: str | None = None

    def secrets(self) -> list[str]:
        return [
            s
            for s in (
                self.discover_secret,
                self.db_password,
                self.admin_password,
                self.repository_key,
                self.enrol_token,
            )
            if s
        ]


PROLOGUE = f"""#!/bin/bash
# Generated by CarboRewind (menu Reconstruction).
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8
W={WORK}
"""


def _q(value: str) -> str:
    return shlex.quote(value)


def script(step: str, plan: Plan) -> tuple[str, dict[str, tuple[bytes, int]]]:
    """(bash script, files to upload into the work directory) of one remote step."""
    t = plan.target
    short = t.hostname.split(".", 1)[0]
    files: dict[str, tuple[bytes, int]] = {}
    body: str
    if step == "system":
        hosts = f"127.0.0.1 localhost\n{t.ip} {t.hostname} {short}\n"
        if t.api_ip:
            hosts += f"{t.api_ip} {plan.api_host}\n"
        hosts += "::1 localhost ip6-localhost ip6-loopback\n"
        files["hostname"] = (f"{t.hostname}\n".encode(), 0o644)
        files["hosts"] = (hosts.encode(), 0o644)
        body = """install -m 0644 "$W/hostname" /etc/hostname
install -m 0644 "$W/hosts" /etc/hosts
hostname -F /etc/hostname
echo "host name: $(hostname -f)"
apt-get update -q
apt-get -y -q -o Dpkg::Options::=--force-confold upgrade
apt-get -y -q install wget curl ca-certificates gnupg lsb-release
"""
    elif step == "repo":
        body = """wget -qO- https://repo.zextras.io/inst_repo_ubuntu.sh | bash
apt-get -y -q install postgresql-common
/usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y
apt-get update -q
"""
    elif step == "packages":
        body = "apt-get -y -q install " + " ".join(_q(p) for p in t.packages) + "\n"
    elif step == "bootstrap":
        # carbonio-bootstrap asks for confirmations: answered "y" from a file.
        files["bootstrap.answers"] = (b"y\n" * 20, 0o600)
        body = """configured() {
    [ -s /opt/zextras/conf/localconfig.xml ] && su - zextras -c "zmcontrol status" >/dev/null 2>&1
}
if configured; then
    echo "Carbonio already configured"
else
    carbonio-bootstrap < "$W/bootstrap.answers"
fi
"""
    elif step == "discover":
        secret = plan.discover_secret
        files["discover.answers"] = (f"\n{secret}\n{secret}\n".encode(), 0o600)
        files["pending.answers"] = (f"{secret}\n".encode() * 5, 0o600)
        body = """service-discover setup-wizard < "$W/discover.answers"
pending-setups -a < "$W/pending.answers"
rm -f "$W/discover.answers" "$W/pending.answers"
"""
    elif step == "databases":
        pw = plan.db_password
        files["db.env"] = (f"DB_PW={_q(pw)}\n".encode(), 0o600)
        body = """. "$W/db.env"
sql() { su - postgres -c "psql -tAc \\"$1\\""; }
if ! sql "SELECT 1 FROM pg_roles WHERE rolname='carbonio_adm'" | grep -q 1; then
    sql "CREATE ROLE carbonio_adm WITH LOGIN SUPERUSER ENCRYPTED PASSWORD '$DB_PW';"
    sql "CREATE DATABASE carbonio_adm OWNER carbonio_adm;"
else
    sql "ALTER ROLE carbonio_adm WITH ENCRYPTED PASSWORD '$DB_PW';"
fi
for name in mailbox files tasks; do
    tool="carbonio-$name-db-bootstrap"
    if command -v "$tool" >/dev/null; then
        echo "== $tool"
        PGPASSWORD="$DB_PW" "$tool" carbonio_adm 127.0.0.1
    fi
done
rm -f "$W/db.env"
pending-setups -a < /dev/null || true
su - zextras -c "zmcontrol restart"
"""
    elif step == "carbonio":
        body = """su - zextras -c "zmcontrol status"
"""
    elif step == "provision":
        default = t.hostname.split(".", 1)[1]
        lines = [f"createDomain {d}" for d in plan.domains if d != default]
        lines += [
            f"createAccount {plan.admin_name} {plan.admin_password} zimbraIsAdminAccount TRUE "
            "displayName CarboRewind",
            f"setPassword {plan.admin_name} {plan.admin_password}",
        ]
        files["provision.zmp"] = (("\n".join(lines) + "\n").encode(), 0o600)
        body = f"""su - zextras -c "carbonio prov" < "$W/provision.zmp" || true
rm -f "$W/provision.zmp"
su - zextras -c "carbonio prov -l ga {_q(plan.admin_name)} zimbraId zimbraIsAdminAccount"
su - zextras -c "carbonio prov gad"
"""
    elif step == "agent":
        env = (
            "# Written by CarboRewind (Reconstruction).\n"
            f"CARBOREWIND_AGENT_API_URL={plan.api_url}\n"
            f"CARBOREWIND_AGENT_API_CA_FILE=/etc/carborewind/api-ca.crt\n"
            f"CARBOREWIND_AGENT_CARBONIO_ADMIN_NAME={plan.admin_name}\n"
            "CARBOREWIND_AGENT_CARBONIO_ADMIN_PASSWORD_FILE="
            "/etc/carborewind/carbonio-admin.password\n"
            "CARBOREWIND_AGENT_REPOSITORY_PATH=/var/lib/carborewind/repository\n"
            "CARBOREWIND_AGENT_REPOSITORY_KEY_FILE=/etc/carborewind/repository.key\n"
        )
        files["agent.env"] = (env.encode(), 0o600)
        files["admin.password"] = (plan.admin_password.encode(), 0o600)
        files["repository.key"] = (f"{plan.repository_key}\n".encode(), 0o600)
        files["api-ca.crt"] = (plan.api_ca, 0o644)
        body = """E=/etc/carborewind
apt-get -y -q install "$W/agent.deb"
install -o root -g carborewind -m 0640 "$W/agent.env" "$E/agent.env"
install -o carborewind -g carborewind -m 0600 "$W/admin.password" "$E/carbonio-admin.password"
install -o carborewind -g carborewind -m 0600 "$W/repository.key" "$E/repository.key"
install -m 0644 "$W/api-ca.crt" "$E/api-ca.crt"
rm -f "$W/admin.password" "$W/repository.key" "$W/agent.env" "$W/agent.deb"
if ! curl -fs -o /dev/null https://localhost:7071/ 2>/dev/null; then
    for ca in /opt/zextras/conf/ca/ca.pem /opt/zextras/ssl/carbonio/ca/ca.pem; do
        if [ -r "$ca" ]; then
            install -m 0644 "$ca" "$E/carbonio-ca.crt"
            echo "CARBOREWIND_AGENT_CARBONIO_CA_FILE=$E/carbonio-ca.crt" >> "$E/agent.env"
            break
        fi
    done
fi
install -d -o carborewind -g carborewind -m 0700 /var/lib/carborewind/repository
carborewind-agent check-config
"""
    elif step == "storage":
        files["request.json"] = (json.dumps(plan.storage_request).encode(), 0o600)
        body = """S=/var/lib/carborewind/storage
install -d -o carborewind -g carborewind -m 0700 "$S"
rm -f "$S/status.json"
install -o carborewind -g carborewind -m 0600 "$W/request.json" "$S/request.json"
rm -f "$W/request.json"
# The path unit of the package applies it; else apply it here.
for _ in $(seq 1 30); do [ -e "$S/request.json" ] || break; sleep 2; done
if [ -e "$S/request.json" ]; then carborewind-agent storage apply || true; fi
for _ in $(seq 1 60); do [ -e "$S/status.json" ] && break; sleep 2; done
cat "$S/status.json"; echo
grep -q '"ok": true' "$S/status.json"
findmnt -T /var/lib/carborewind/nas || true
sudo -u carborewind carborewind-agent repo verify --sample 0.01
"""
    elif step == "enroll":
        files["token"] = (f"{plan.enrol_token}\n".encode(), 0o600)
        body = """systemctl stop carborewind-agent 2>/dev/null || true
carborewind-agent enroll < "$W/token"
rm -f "$W/token"
systemctl enable --now carborewind-agent
sleep 5
systemctl is-active carborewind-agent
"""
    else:  # pragma: no cover - programming error
        raise RebuildError(f"unknown step {step}")
    return PROLOGUE + body + f'touch "$W/{step}.done"\necho "step {step}: done"\n', files


# --------------------------------------------------------------------------- the run


class _Buffer:
    """Lines written by the SSH thread, flushed to the database by the async loop."""

    def __init__(self, masked: list[str]) -> None:
        self.lock = threading.Lock()
        self.lines: list[str] = []
        self.masked = [m for m in masked if m]

    def add(self, line: str) -> None:
        for secret in self.masked:
            line = line.replace(secret, "********")
        with self.lock:
            self.lines.append(line[:500])

    def take(self) -> list[str]:
        with self.lock:
            out, self.lines = self.lines, []
        return out


async def _flush(
    factory: async_sessionmaker[AsyncSession], step: str, lines: list[str], **changes: Any
) -> dict[str, Any]:
    async with factory() as db, db.begin():
        state = await load(db)
        entry = state.setdefault("steps", _empty_steps()).setdefault(
            step, {"status": "pending", "log": [], "error": None}
        )
        entry["log"] = (entry.get("log", []) + lines)[-LOG_LINES:]
        entry.update(changes)
        if "status" in changes and changes["status"] == "running":
            state["current"] = step
        await save(db, state)
        return state


async def _set(factory: async_sessionmaker[AsyncSession], **changes: Any) -> None:
    async with factory() as db, db.begin():
        state = await load(db)
        state.update(changes)
        await save(db, state)


async def _plan(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    state: dict[str, Any],
    repository_key: str | None,
) -> Plan:
    target = Target(**state["target"])
    async with factory() as db:
        domains = [d for d in sorted(await db.scalars(select(Domain.name))) if DOMAIN.match(d)]
        storage = await storage_settings.load(db)
        request = storage.for_agent(settings) if storage.revision > 0 else None
    api_host = server_name()
    if not api_host:
        raise RebuildError("SERVER_NAME is not set in .env")
    ca_path = settings.server_state_dir / "tls" / "local-ca.crt"
    if not ca_path.is_file():
        ca_path = settings.server_state_dir / "tls" / "server.crt"
    if not ca_path.is_file():
        raise RebuildError(f"{settings.server_state_dir}/tls is missing: re-run install-server.sh")
    default_domain = target.hostname.split(".", 1)[1]
    return Plan(
        target=target,
        domains=domains,
        api_host=api_host,
        api_url=f"https://{api_host}",
        api_ca=ca_path.read_bytes(),
        admin_name=f"carborewind@{default_domain}",
        storage_request=request,
        repository_key=repository_key,
    )


async def _create_agent(factory: async_sessionmaker[AsyncSession], plan: Plan) -> str:
    token = secrets.token_urlsafe(32)
    name = f"reprise-{datetime.now(UTC):%Y%m%d-%H%M}"
    async with factory() as db, db.begin():
        # An earlier attempt that stopped before enrolling leaves a pending agent behind.
        await db.execute(
            delete(Agent).where(Agent.status == AgentStatus.PENDING, Agent.name.like("reprise-%"))
        )
        agent = Agent(
            name=name,
            hostname=plan.target.hostname,
            status=AgentStatus.PENDING,
            role=standby.STANDBY,
            enrollment_token_hash=token_digest(token),
            enrollment_expires_at=datetime.now(UTC) + timedelta(hours=2),
        )
        db.add(agent)
        await db.flush()
        await audit.record(
            db,
            action="rebuild.agent_create",
            outcome=Outcome.SUCCESS,
            actor_type=ActorType.SYSTEM,
            actor_name="rebuild",
            target_type="agent",
            target_id=str(agent.id),
            details={"name": name, "role": "standby"},
        )
        state = await load(db)
        state["agent_id"], state["agent_name"] = str(agent.id), name
        await save(db, state)
    plan.enrol_token = token
    return name


async def run(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    connect: Callable[..., Remote] = Remote,
    poll: float = 30.0,
) -> None:
    """Carry out (or resume) the queued rebuild. Started by the scheduler."""
    async with factory() as db, db.begin():
        state = await load(db)
        if state.get("status") != "queued":
            return
        taken = await take_secrets(db, settings)
        if taken is None:
            state["status"], state["error"] = "interrupted", "password expired: start again"
            await save(db, state)
            return
        state["status"], state["error"] = "running", None
        state.setdefault("steps", _empty_steps())
        await save(db, state)
    password, repository_key = taken
    try:
        plan = await _plan(factory, settings, state, repository_key)
        await _remote_steps(factory, settings, state, plan, password, connect)
        await _replicate(factory, poll)
    except _CancelledError:
        log.info("rebuild cancelled")
    except Exception as exc:  # keep a readable state whatever happens
        if await _status(factory) != "running":
            return  # cancelled meanwhile: keep that state
        error = str(exc) if isinstance(exc, RebuildError) else repr(exc)[:500]
        if not isinstance(exc, RebuildError):
            log.exception("rebuild failed")
        await _set(factory, status="failed", error=error)
        await _notify_failed(factory, error[:300])
    finally:
        password = ""
        repository_key = None


async def _notify_failed(factory: async_sessionmaker[AsyncSession], error: str) -> None:
    async with factory() as db, db.begin():
        await notify(
            db,
            "job_failed",
            kind="rebuild",
            account="Carbonio",
            error=error,
            job="reconstruction",
        )


async def _remote_steps(
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    state: dict[str, Any],
    plan: Plan,
    password: str,
    connect: Callable[..., Remote],
) -> None:
    t = plan.target
    buffer = _Buffer([password, *plan.secrets()])

    async def in_thread(fn: Callable[[], Any], step: str) -> Any:
        task = asyncio.create_task(asyncio.to_thread(fn))
        while not task.done():
            await asyncio.wait({task}, timeout=2)  # returns at once when the command ends
            lines = buffer.take()
            if lines:
                await _flush(factory, step, lines)
        lines = buffer.take()
        if lines:
            await _flush(factory, step, lines)
        return task.result()

    await _flush(factory, "check", [], status="running", started=_now())
    remote: Remote = await in_thread(
        partial(connect, t.ip, t.port, t.username, password, t.fingerprint), "check"
    )
    try:
        await in_thread(remote.workdir, "check")
        await _flush(
            factory,
            "check",
            [f"connected to {t.ip} ({t.fingerprint})"],
            status="done",
            finished=_now(),
        )
        for step in REMOTE_STEPS:
            if await _status(factory) != "running":
                raise _CancelledError
            done, _ = await in_thread(partial(remote.run, f"test -f {WORK}/{step}.done"), step)
            if done == 0:
                await _flush(factory, step, ["already done: skipped"], status="done")
                continue
            if step == "agent":
                deb = agent_package()
                if deb is None:
                    raise RebuildError(
                        "agent package missing on the CarboRewind server: re-run "
                        "install-server.sh (it builds it into deploy/agent-dist)"
                    )
                if not plan.repository_key:
                    raise RebuildError("the repository key is needed again: start over")
                await in_thread(partial(remote.put_file, f"{WORK}/agent.deb", deb), step)
            if step == "storage" and not plan.storage_request:
                raise RebuildError(
                    "the backups are not on a NAS (Paramètres → Stockage): a new server "
                    "cannot read a repository that was on the old server's disk"
                )
            if step == "enroll":
                name = await _create_agent(factory, plan)
                buffer.masked.append(plan.enrol_token or "")
                buffer.add(f"agent {name} registered (standby role)")
            text, files = script(step, plan)
            await _flush(factory, step, [], status="running", started=_now(), error=None)

            def upload(
                text: str = text, files: dict[str, tuple[bytes, int]] = files, s: str = step
            ) -> None:
                for name, (data, mode) in files.items():
                    remote.put(f"{WORK}/{name}", data, mode)
                remote.put(f"{WORK}/{s}.sh", text.encode(), 0o700)

            await in_thread(upload, step)
            code, _ = await in_thread(
                partial(remote.run, f"bash {WORK}/{step}.sh", on_line=buffer.add), step
            )
            if code != 0:
                await _flush(
                    factory, step, [], status="failed", error=f"exit code {code}", finished=_now()
                )
                raise RebuildError(f"step « {dict(STEPS)[step]} » failed (exit code {code})")
            await _flush(factory, step, [], status="done", finished=_now())
        # Nothing secret stays on the VM.
        await in_thread(partial(remote.run, f"rm -f {WORK}/*.sh {WORK}/*.answers"), "enroll")
    finally:
        remote.close()


async def _replicate(factory: async_sessionmaker[AsyncSession], poll: float) -> None:
    """Turn the standby replication on and wait until every mailbox is replayed."""
    step = "replicate"
    await _flush(
        factory,
        step,
        ["standby replication on (every 5 minutes)"],
        status="running",
        started=_now(),
    )
    async with factory() as db, db.begin():
        await db.execute(delete(StandbyState))  # a new server: nothing is on it yet
        await standby.save(db, standby.StandbyConfig(True, 5))
        await standby.enqueue_due(db, datetime.now(UTC), force=True)
    started = datetime.now(UTC)
    while True:
        async with factory() as db, db.begin():
            progress = await replay_progress(db)
            state = await load(db)
            if state.get("status") != "running":
                return  # cancelled from the interface
            state["progress"] = progress
            await save(db, state)
        if (
            progress["agent_active"]
            and progress["remaining"] == 0
            and progress["pending_jobs"] == 0
        ):
            await _flush(
                factory,
                step,
                [f"{progress['done']} mailbox(es) replayed, {progress['failed']} failed"],
                status="done",
                finished=_now(),
            )
            await _set(factory, status="ready")
            async with factory() as db, db.begin():
                await notify(
                    db,
                    "migration_done",
                    batch="Reconstruction de Carbonio",
                    done=progress["done"],
                    failed=progress["failed"],
                    copied=progress["done"],
                    errors=progress["failed"],
                    list="-",
                )
            return
        if datetime.now(UTC) - started > REPLAY_TIMEOUT:
            raise RebuildError("the mailboxes are still not all replayed after 72 hours")
        await asyncio.sleep(poll)


async def replay_progress(db: AsyncSession) -> dict[str, Any]:
    state = await load(db)
    agent = None
    if state.get("agent_id"):
        try:
            agent = await db.get(Agent, uuid.UUID(state["agent_id"]))
        except ValueError:
            agent = None
    live = select(Account.id).where(
        Account.status.in_([AccountStatus.ACTIVE, AccountStatus.LOCKED])
    )
    with_backup = (
        select(Snapshot.account_id)
        .where(Snapshot.status.in_([SnapshotStatus.COMPLETE, SnapshotStatus.PARTIAL]))
        .where(Snapshot.account_id.in_(live))
        .distinct()
    )
    total = await db.scalar(select(func.count()).select_from(with_backup.subquery())) or 0
    done = (
        await db.scalar(
            select(func.count()).where(
                StandbyState.account_id.in_(with_backup), StandbyState.status.in_(["ok", "partial"])
            )
        )
        or 0
    )
    failed = (
        await db.scalar(
            select(func.count()).where(
                StandbyState.account_id.in_(with_backup), StandbyState.status == "failed"
            )
        )
        or 0
    )
    pending = (
        await db.scalar(
            select(func.count()).where(
                Job.kind == JobKind.STANDBY_SYNC,
                Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
            )
        )
        or 0
    )
    return {
        "total": int(total),
        "done": int(done),
        "failed": int(failed),
        "pending_jobs": int(pending),
        "remaining": max(0, int(total) - int(done) - int(failed)),
        "agent_active": agent is not None and agent.status is AgentStatus.ACTIVE,
        "agent_name": agent.name if agent else None,
    }


def _now() -> str:
    return datetime.now(UTC).isoformat()


def initial_state(target: Target, created_by: str) -> dict[str, Any]:
    return {
        "status": "queued",
        "id": secrets.token_hex(4),
        "target": target.__dict__,
        "steps": _empty_steps(),
        "current": None,
        "error": None,
        "created_by": created_by,
        "created_at": _now(),
    }
