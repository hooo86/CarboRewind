"""Administrative command line: ``python -m carborewind_api.cli``.

Used to bootstrap the first super-admin (local account). The password is read from the
terminal (or stdin when not a TTY), never from the command line, so it does not end up in the
shell history or the process list.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import secrets
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from . import audit
from .auth.service import normalise_username
from .config import get_settings
from .db.models import (
    Account,
    AccountStatus,
    ActorType,
    Agent,
    AgentStatus,
    AuthSource,
    BackupType,
    Job,
    JobKind,
    JobStatus,
    Outcome,
    Role,
    RoleAssignment,
    User,
    UserSession,
)
from .db.session import make_engine
from .migration_tools import ImportFileError, read_table
from .org_import import FileShapeError, Report, apply_rows
from .pki import PkiError, init_ca, token_digest
from .security.passwords import WeakPasswordError, hash_password


def _read_password() -> str:
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("Password: ")
    if getpass.getpass("Confirm: ") != first:
        raise SystemExit("passwords do not match")
    return first


class UserExistsError(Exception):
    pass


class UnknownUserError(Exception):
    pass


async def create_user(username: str, role: Role, password: str) -> None:
    settings = get_settings()
    if settings.database_url is None:
        raise SystemExit("CARBOREWIND_DATABASE_URL is not set")
    engine = make_engine(settings.database_url.get_secret_value())
    name = normalise_username(username)
    try:
        async with async_sessionmaker(engine)() as db, db.begin():
            if await db.scalar(select(User.id).where(User.username == name)) is not None:
                raise UserExistsError(name)
            user = User(
                username=name,
                auth_source=AuthSource.LOCAL,
                password_hash=hash_password(password),
                roles=[RoleAssignment(role=role)],
            )
            db.add(user)
            await db.flush()
            await audit.record(
                db,
                action="user.create",
                outcome=Outcome.SUCCESS,
                actor_type=ActorType.SYSTEM,
                actor_name="cli",
                target_type="user",
                target_id=str(user.id),
                details={"username": user.username, "role": role.value},
            )
    finally:
        await engine.dispose()


async def set_password(username: str, password: str) -> None:
    """Reset a local user's password, unlock it and revoke its open sessions."""
    engine, factory = _sessionmaker()
    name = normalise_username(username)
    now = datetime.now(UTC)
    try:
        async with factory() as db, db.begin():
            user = await db.scalar(select(User).where(User.username == name).with_for_update())
            if user is None or user.auth_source != AuthSource.LOCAL:
                raise UnknownUserError(name)
            user.password_hash = hash_password(password)
            user.failed_logins = 0
            user.locked_until = None
            await db.execute(
                update(UserSession)
                .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
                .values(revoked_at=now)
            )
            await audit.record(
                db,
                action="user.password_reset",
                outcome=Outcome.SUCCESS,
                actor_type=ActorType.SYSTEM,
                actor_name="cli",
                target_type="user",
                target_id=str(user.id),
                details={"username": user.username},
            )
    finally:
        await engine.dispose()


async def audit_verify() -> int:
    settings = get_settings()
    if settings.database_url is None:
        raise SystemExit("CARBOREWIND_DATABASE_URL is not set")
    engine = make_engine(settings.database_url.get_secret_value())
    try:
        async with async_sessionmaker(engine)() as db:
            result = await audit.verify_chain(db)
    finally:
        await engine.dispose()
    if result.ok:
        print(f"audit chain OK: {result.checked} events, head {result.head_id} {result.head_hash}")
        return 0
    print(f"audit chain BROKEN at event {result.broken_id}: {result.reason}", file=sys.stderr)
    return 1


def _sessionmaker() -> tuple[Any, async_sessionmaker[Any]]:
    settings = get_settings()
    if settings.database_url is None:
        raise SystemExit("CARBOREWIND_DATABASE_URL is not set")
    engine = make_engine(settings.database_url.get_secret_value())
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def agent_create(name: str, hostname: str, role: str = "primary") -> tuple[str, str]:
    """Register an agent, or re-issue the token of one not enrolled yet.

    Returns (agent id, one-time enrolment token). Refuses to touch an agent that is
    already enrolled (revoke it first) so that a typo cannot hijack a working agent.
    """
    settings = get_settings()
    engine, factory = _sessionmaker()
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(minutes=settings.agent_enrollment_minutes)
    try:
        async with factory() as db, db.begin():
            agent = await db.scalar(select(Agent).where(Agent.name == name).with_for_update())
            if agent is not None and agent.status is AgentStatus.ACTIVE:
                raise SystemExit(
                    f"agent {name!r} is enrolled: choose another name, or give it a new "
                    "enrolment token (Serveur de secours page, « Nouveau jeton »)"
                )
            action = "agent.token.reissue" if agent is not None else "agent.create"
            if agent is None:
                agent = Agent(name=name, hostname=hostname, status=AgentStatus.PENDING, role=role)
                db.add(agent)
            else:  # never enrolled, or revoked: same id, history kept
                agent.status = AgentStatus.PENDING
                agent.cert_fingerprint = None
                agent.role = role
            agent.hostname = hostname
            agent.enrollment_token_hash = token_digest(token)
            agent.enrollment_expires_at = expires
            await db.flush()
            await audit.record(
                db,
                action=action,
                outcome=Outcome.SUCCESS,
                actor_type=ActorType.SYSTEM,
                actor_name="cli",
                target_type="agent",
                target_id=str(agent.id),
                details={"name": name, "hostname": hostname},
            )
            return str(agent.id), token
    finally:
        await engine.dispose()


async def backup_request(email: str, full: bool) -> str:
    """Queue a backup of one account (same job as POST /api/backups)."""
    engine, factory = _sessionmaker()
    try:
        async with factory() as db, db.begin():
            account = await db.scalar(
                select(Account).where(
                    func.lower(Account.email) == email.lower(),
                    Account.status != AccountStatus.DELETED,
                )
            )
            if account is None:
                raise SystemExit(f"unknown account {email} (has the agent synced the inventory?)")
            backup_type = BackupType.FULL if full else BackupType.INCREMENTAL
            pending = await db.scalar(
                select(Job.id).where(
                    Job.kind == JobKind.BACKUP,
                    Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
                    Job.account_id == account.id,
                )
            )
            if pending is not None:
                raise SystemExit(f"a backup of {email} is already queued or running ({pending})")
            job = Job(
                kind=JobKind.BACKUP,
                status=JobStatus.QUEUED,
                account_id=account.id,
                priority=50,
                params={"backup_type": backup_type.value},
            )
            db.add(job)
            await db.flush()
            await audit.record(
                db,
                action="backup.request",
                outcome=Outcome.SUCCESS,
                actor_type=ActorType.SYSTEM,
                actor_name="cli",
                target_type="account",
                target_id=account.email,
                domain_id=account.domain_id,
                details={"job": str(job.id), "type": backup_type.value},
            )
            return str(job.id)
    finally:
        await engine.dispose()


async def run_scheduler(interval: float, once: bool) -> int:
    import signal

    from .logging import configure_logging
    from .scheduler import log as scheduler_log
    from .scheduler import run_forever, tick

    settings = get_settings()
    configure_logging(
        settings.log_level,
        settings.redis_url.get_secret_value() if settings.redis_url else None,
        "scheduler",
    )
    engine, factory = _sessionmaker()
    try:
        if once:
            async with factory() as db, db.begin():
                report = await tick(db, datetime.now(UTC))
            print(
                f"{report.jobs_queued} job(s) queued, {report.snapshots_expired} snapshot(s) "
                f"expired, purge job: {report.purge_job or '-'}"
            )
            for error in report.errors:
                print(f"error: {error}", file=sys.stderr)
            return 1 if report.errors else 0
        stop = asyncio.Event()  # pragma: no cover - long-running service
        loop = asyncio.get_running_loop()  # pragma: no cover
        for sig in (signal.SIGTERM, signal.SIGINT):  # pragma: no cover
            loop.add_signal_handler(sig, stop.set)
        scheduler_log.info("scheduler started")  # pragma: no cover
        await run_forever(factory, get_settings(), interval=interval, stop=stop)  # pragma: no cover
        return 0  # pragma: no cover
    finally:
        await engine.dispose()


def _restore_key() -> str:
    """The private key of the server backups: CARBOREWIND_RESTORE_KEY, else stdin (piped)
    or a hidden prompt. Never an argument: it would show in the process list."""
    value = os.environ.get("CARBOREWIND_RESTORE_KEY", "")
    if value:
        return value
    if sys.stdin.isatty():
        return getpass.getpass("Clé de restauration (crsbk1_…) : ")
    return sys.stdin.readline()


def _server_restore(step: str, path: Path, dest: Path | None) -> int:
    from . import server_backup

    try:
        if step == "load":
            settings = get_settings()
            if settings.database_url is None:
                print("error: CARBOREWIND_DATABASE_URL is not set", file=sys.stderr)
                return 1
            counts = server_backup.load(
                path, settings.database_url.get_secret_value(), settings.pki_dir
            )
            print(f"database restored: {sum(counts.values())} row(s) in {len(counts)} table(s)")
            return 0
        key = _restore_key()
        if step == "verify":
            private = server_backup.parse_private(key)
            with path.open("rb") as source:
                size = sum(len(c) for c in server_backup.decrypt(source, private))
            print(f"archive OK: {size} byte(s) of compressed content, key accepted")
            return 0
        if dest is None:
            print("error: unpack needs a destination directory", file=sys.stderr)
            return 2
        manifest = server_backup.unpack(path, key, dest)
        print(
            f"archive of {manifest['created_at']} (schema {manifest['revision']}) "
            f"unpacked into {dest}"
        )
        return 0
    except (server_backup.ServerBackupError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


async def org_units_update(
    rows: list[list[str]],
    *,
    apply: bool,
    create: bool,
    keep_tree: bool = False,
    ignore: Sequence[str] = (),
) -> Report:
    """Update the structures from a spreadsheet; rolled back unless ``apply``.

    Parents come from Parent, or Parent Unité / Parent DR / Parent DG (see org_import);
    ``keep_tree`` leaves every structure where it is."""
    engine, factory = _sessionmaker()
    try:
        async with factory() as db:
            await db.begin()
            report = await apply_rows(
                db, rows, create=create, parents=not keep_tree, ignore=frozenset(ignore)
            )
            if apply:
                await audit.record(
                    db,
                    action="org_unit.import",
                    outcome=Outcome.SUCCESS,
                    actor_type=ActorType.SYSTEM,
                    actor_name="cli",
                    target_type="org_unit",
                    details={
                        "created": len(report.created),
                        "updated": len(report.changes),
                        "errors": len(report.errors),
                        "source": "org-units-update",
                    },
                )
                await db.commit()
            else:
                await db.rollback()
            return report
    finally:
        await engine.dispose()


def _org_units_update(
    path: Path, apply: bool, create: bool, keep_tree: bool, ignore: Sequence[str]
) -> int:
    try:
        data = sys.stdin.buffer.read() if str(path) == "-" else path.read_bytes()
        rows = read_table(data)
        report = asyncio.run(
            org_units_update(rows, apply=apply, create=create, keep_tree=keep_tree, ignore=ignore)
        )
    except (OSError, ImportFileError, FileShapeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for code, changes in sorted(report.changes.items(), key=lambda c: (len(c[0]), c[0])):
        print(f"~ {code}")
        for change in changes:
            print(f"    {change}")
    for code in report.created:
        print(f"+ {code} (new structure)")
    for line in report.skipped:
        print(f"? {line}: unknown (code and name), not created (add --create)")
    for error in report.errors:
        print(f"! line {error.line}: {error.message}")
    verb = "updated" if apply else "would be updated"
    print(
        f"{len(report.changes)} structure(s) {verb}, {report.unchanged} unchanged, "
        f"{len(report.created)} created, {len(report.skipped)} unknown, "
        f"{len(report.errors)} error(s)"
    )
    if not apply:
        print("dry run: nothing saved. Run again with --apply to save.")
    return 1 if report.errors else 0


async def tls_agents_ready() -> int:
    """Exit 0 when every active agent trusts a Let's Encrypt certificate (1.1.0 or later):
    install-server.sh checks it before switching the server to Cloudflare."""
    from .server_cert import agents_not_ready

    engine, factory = _sessionmaker()
    try:
        async with factory() as db:
            late = await agents_not_ready(db)
    finally:
        await engine.dispose()
    for name, version in late:
        print(f"    agent {name}: version {version or 'unknown'} (1.1.0 or later needed)")
    return 1 if late else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="carborewind-api")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create-user", help="create a local user with a global role")
    create.add_argument("username")
    create.add_argument("--role", choices=[r.value for r in Role], default=Role.SUPER_ADMIN.value)
    passwd = sub.add_parser("set-password", help="reset a local user's password (also unlocks it)")
    passwd.add_argument("username")
    sched = sub.add_parser(
        "scheduler", help="run the scheduler (policies, retention, purge) until stopped"
    )
    sched.add_argument("--interval", type=float, default=60.0, help="seconds between ticks")
    sched.add_argument("--once", action="store_true", help="run a single tick and exit")
    sub.add_parser("audit-verify", help="recompute the audit hash chain (exit 1 if broken)")
    sub.add_parser("pki-init", help="create the agents' certificate authority")
    sub.add_parser(
        "tls-agents-ready",
        help="exit 1 if an agent would not trust a Let's Encrypt certificate yet",
    )
    agent = sub.add_parser("agent-create", help="register an agent, print its enrolment token")
    agent.add_argument("name")
    agent.add_argument("hostname")
    agent.add_argument(
        "--role",
        choices=("primary", "standby"),
        default="primary",
        help="standby: agent of the clone kept in line for a disaster (never backs up)",
    )
    restore = sub.add_parser(
        "server-restore", help="restore the CarboRewind server from an encrypted archive"
    )
    restore.add_argument("step", choices=("verify", "unpack", "load"))
    restore.add_argument("path", help="archive (verify, unpack) or unpacked directory (load)")
    restore.add_argument("dest", nargs="?", help="unpack: directory to create")
    backup = sub.add_parser("backup", help="queue a backup of one account")
    backup.add_argument("email")
    backup.add_argument("--full", action="store_true", help="force a full backup")
    org = sub.add_parser(
        "org-units-update",
        help="update the structures (names, types, contact details) from an .xlsx/.csv file",
    )
    org.add_argument("path", help="file with the columns Code, Nom, … (- = standard input)")
    org.add_argument("--apply", action="store_true", help="save (default: dry run)")
    org.add_argument("--create", action="store_true", help="also create the unknown codes")
    org.add_argument(
        "--keep-tree", action="store_true", help="do not change the parents (only names, contacts)"
    )
    org.add_argument(
        "--ignore",
        action="append",
        default=[],
        metavar="CODE_OR_NAME",
        help="leave this structure out (its line is skipped; as a parent: at the top)",
    )
    args = parser.parse_args(argv)
    if args.command == "org-units-update":
        return _org_units_update(
            Path(args.path), args.apply, args.create, args.keep_tree, args.ignore
        )
    if args.command == "agent-create":
        agent_id, token = asyncio.run(agent_create(args.name, args.hostname, args.role))
        print(
            f"agent {agent_id} registered; one-time enrolment token (valid "
            f"{get_settings().agent_enrollment_minutes} min):\n{token}"
        )
        return 0
    if args.command == "backup":
        print(f"backup job {asyncio.run(backup_request(args.email, args.full))} queued")
        return 0
    if args.command == "scheduler":
        return asyncio.run(run_scheduler(args.interval, args.once))
    if args.command == "tls-agents-ready":
        return asyncio.run(tls_agents_ready())
    if args.command == "audit-verify":
        return asyncio.run(audit_verify())
    if args.command == "server-restore":
        return _server_restore(args.step, Path(args.path), Path(args.dest) if args.dest else None)
    if args.command == "pki-init":
        directory = get_settings().pki_dir
        try:
            init_ca(directory)
        except PkiError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"CA created in {directory} — configure the proxy with {directory}/ca.crt")
        return 0
    name = normalise_username(args.username)
    try:
        if args.command == "set-password":
            asyncio.run(set_password(args.username, _read_password()))
            print(f"password of {name} changed; its sessions were closed")
        else:
            asyncio.run(create_user(args.username, Role(args.role), _read_password()))
            print(f"user {name} created")
    except WeakPasswordError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except UserExistsError:
        print(
            f"error: user {name} already exists — to change its password run: "
            f"carborewind-api set-password {name}",
            file=sys.stderr,
        )
        return 1
    except UnknownUserError:
        print(f"error: no local user named {name}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
