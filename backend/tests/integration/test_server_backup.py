"""Encrypted backup of the CarboRewind server and its restoration into a new database."""

from __future__ import annotations

import io
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, func, select, update
from sqlalchemy.orm import Session

from carborewind_api import server_backup
from carborewind_api.config import Settings
from carborewind_api.db.models import (
    Agent,
    AgentStatus,
    AppSetting,
    AuditEvent,
    Job,
    JobKind,
    JobStatus,
    Notification,
    Role,
    User,
)
from carborewind_api.main import create_app
from carborewind_api.notifications import SmtpConfig
from carborewind_api.pki import init_ca

from .test_migrations import enroll, login
from .test_scheduler import run_tick

pytestmark = pytest.mark.integration


def test_encryption_round_trip_and_damage() -> None:
    private, public, key_id = server_backup.new_key()
    assert private.startswith("crsbk1_") and len(key_id) == 16
    writer = server_backup._Writer(public)
    big = bytes(range(256)) * 9000  # > 2 chunks once compressed? (2.3 MB, compressible)
    writer.entry("a.txt", b"hello")
    writer.entry("big", big)
    writer.close()
    data = writer.take()
    reader = server_backup._Reader(
        server_backup.decrypt(io.BytesIO(data), server_backup.parse_private(private))
    )
    got = {name: b"".join(blocks) for name, blocks in reader.entries()}
    assert got == {"a.txt": b"hello", "big": big}
    other, _, _ = server_backup.new_key()
    with pytest.raises(server_backup.ServerBackupError, match="another key"):
        list(server_backup.decrypt(io.BytesIO(data), server_backup.parse_private(other)))
    with pytest.raises(server_backup.ServerBackupError, match="truncated"):
        list(server_backup.decrypt(io.BytesIO(data[:-10]), server_backup.parse_private(private)))
    flipped = bytearray(data)
    flipped[200] ^= 1
    with pytest.raises(server_backup.ServerBackupError, match="damaged"):
        list(
            server_backup.decrypt(io.BytesIO(bytes(flipped)), server_backup.parse_private(private))
        )
    with pytest.raises(server_backup.ServerBackupError):
        server_backup.parse_private("not-a-key")


@pytest.fixture
def state(tmp_path: Path) -> Path:
    root = tmp_path / "server-state"
    (root / "tls").mkdir(parents=True)
    (root / "env").write_text("CARBOREWIND_SECRET_KEY=abc\nPOSTGRES_PASSWORD=pw\n")
    (root / "tls" / "server.crt").write_text("CERT")
    return root


@pytest.fixture
def api(migrated: str, tmp_path: Path, state: Path, engine: Engine) -> Iterator[TestClient]:
    init_ca(tmp_path / "pki")
    settings = Settings(  # type: ignore[call-arg]
        environment="test",
        database_url=migrated,
        pki_dir=tmp_path / "pki",
        agent_proxy_ips=["testclient"],
        secret_key="s" * 40,
        server_state_dir=state,
    )
    with Session(engine) as s, s.begin():
        s.execute(delete(AppSetting).where(AppSetting.key == server_backup.KEY))
        s.execute(
            update(Job)
            .where(Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]))
            .values(status=JobStatus.CANCELLED, lease_expires_at=None)
        )
        s.execute(delete(AppSetting).where(AppSetting.key == "smtp"))
        s.add(
            AppSetting(
                key="smtp",
                value=SmtpConfig(
                    enabled=True, host="smtp.test", sender="cr@x.io", recipients=["o@x.io"]
                ).to_json(),
            )
        )
    with TestClient(create_app(settings), base_url="https://testserver") as client:
        yield client
    with Session(engine) as s, s.begin():  # leave no extra agent behind
        s.execute(
            update(Agent)
            .where(Agent.status == AgentStatus.ACTIVE)
            .values(status=AgentStatus.REVOKED)
        )


@pytest.fixture
def restore_db(migrated: str) -> Iterator[str]:
    name = f"crrestore_{uuid.uuid4().hex[:8]}"
    admin = migrated.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    base = migrated.rsplit("/", 1)[0]
    try:
        yield f"{base}/{name}"
    finally:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def test_backup_through_the_agent_and_restore(
    api: TestClient, engine: Engine, tmp_path: Path, restore_db: str, migrated: str
) -> None:
    h = login(api, engine)
    agent = enroll(api, h)
    assert api.post("/api/server-backup/run", headers=h).status_code == 409  # no key yet
    r = api.put("/api/server-backup", json={"enabled": True}, headers=h)
    assert r.status_code == 409
    key = api.post("/api/server-backup/key", headers=h).json()
    private = key["private_key"]
    with Session(engine) as s:
        stored = s.get(AppSetting, server_backup.KEY)
        assert stored is not None and private not in str(stored.value)
    r = api.put(
        "/api/server-backup",
        json={"enabled": True, "schedule": "20 2 * * *", "timezone": "Africa/Algiers", "keep": 7},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["key_set"] and r.json()["next_run"]
    run = api.post("/api/server-backup/run", headers=h)
    assert run.status_code == 202
    assert api.post("/api/server-backup/run", headers=h).status_code == 409  # already queued

    claimed = agent.post("/jobs/claim").json()
    assert claimed["kind"] == "server_backup" and claimed["params"]["keep"] == 7
    job_id = claimed["job_id"]
    stream = api.get(f"/api/agent/jobs/{job_id}/server-backup", headers=agent.headers)
    assert stream.status_code == 200 and stream.content.startswith(b"CRSB1\n")
    archive = tmp_path / "carborewind.crsb"
    archive.write_bytes(stream.content)
    assert b"CARBOREWIND_SECRET_KEY" not in stream.content  # encrypted

    # Restore into an empty database.
    unpacked = tmp_path / "unpacked"
    manifest = server_backup.unpack(archive, private, unpacked)
    assert manifest["revision"] == "0030"
    assert (unpacked / "env").read_text().startswith("CARBOREWIND_SECRET_KEY=abc")
    assert (unpacked / "tls" / "server.crt").read_text() == "CERT"
    assert (unpacked / "pki" / "ca.key").is_file()
    pki = tmp_path / "restored-pki"
    counts = server_backup.load(unpacked, restore_db, pki, log=lambda _: None)
    with Session(engine) as s:
        users = s.scalar(select(func.count()).select_from(User))
        audits = s.scalar(select(func.count()).select_from(AuditEvent))
    assert counts["users"] == users and counts["audit_events"] >= 1
    assert (pki / "ca.key").read_bytes() == (tmp_path / "pki" / "ca.key").read_bytes()
    plain = restore_db.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(plain) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == ("0030",)
        assert conn.execute("SELECT count(*) FROM audit_events").fetchone()[0] <= audits  # type: ignore[index]
        # Identity continues after the restored rows.
        last = conn.execute("SELECT max(id) FROM audit_events").fetchone()[0]  # type: ignore[index]
        conn.execute(
            "INSERT INTO audit_events (actor_type, action, outcome, prev_hash, hash) "
            "SELECT actor_type, 'x', outcome, hash, encode(sha256(random()::text::bytea), 'hex') "
            "FROM audit_events ORDER BY id DESC LIMIT 1"
        )
        assert conn.execute("SELECT max(id) FROM audit_events").fetchone()[0] > last  # type: ignore[index]
    # Not into a database that already has data.
    with pytest.raises(server_backup.ServerBackupError, match="not empty"):
        server_backup.load(unpacked, migrated, pki, log=lambda _: None)

    done = agent.post(
        f"/jobs/{job_id}/server-backup-complete",
        {
            "file": "carborewind-20261130-022000.crsb",
            "bytes": len(stream.content),
            "sha256": "a" * 64,
            "location": "/var/lib/carborewind/repository/server",
            "kept": 1,
            "deleted": [],
        },
    )
    assert done.status_code == 204
    out = api.get("/api/server-backup", headers=h).json()
    assert out["last"]["status"] == "succeeded" and out["runs"][0]["status"] == "succeeded"
    assert out["runs"][0]["manual"] is True

    # A failure is recorded and notified.
    api.post("/api/server-backup/run", headers=h)
    failing = agent.post("/jobs/claim").json()
    agent.post(f"/jobs/{failing['job_id']}/fail", {"error": "NAS full", "retryable": False})
    out = api.get("/api/server-backup", headers=h).json()
    assert out["last"]["status"] == "failed" and out["last"]["error"] == "NAS full"
    with Session(engine) as s:
        sent = s.scalars(select(Notification).where(Notification.event == "job_failed")).all()
        assert any("server_backup" in n.subject + n.body for n in sent)

    viewer = login(api, engine, Role.VIEWER)
    assert api.get("/api/server-backup", headers=viewer).status_code == 403


def test_schedule_and_stale_job(api: TestClient, engine: Engine, migrated: str) -> None:
    h = login(api, engine)
    api.post("/api/server-backup/key", headers=h)
    api.put("/api/server-backup", json={"enabled": True, "schedule": "20 2 * * *"}, headers=h)
    now = datetime(2026, 12, 1, 1, 0, tzinfo=UTC)
    run_tick(migrated, now, retention=False)  # first tick after enabling: waits

    def jobs() -> list[Job]:
        with Session(engine) as s:
            return list(
                s.scalars(
                    select(Job).where(
                        Job.kind == JobKind.SERVER_BACKUP, Job.status == JobStatus.QUEUED
                    )
                )
            )

    assert jobs() == []
    run_tick(migrated, now + timedelta(hours=2), retention=False)  # 03:00 > 02:20
    queued = jobs()
    assert len(queued) == 1
    with Session(engine) as s, s.begin():  # the test clock is ahead of the database's
        s.execute(update(Job).where(Job.id == queued[0].id).values(created_at=now))
    run_tick(migrated, now + timedelta(hours=3), retention=False)
    assert len(jobs()) == 1  # same slot: not queued twice
    # Nobody takes it for 6 hours: failed and notified.
    with Session(engine) as s, s.begin():
        s.execute(
            update(Job)
            .where(Job.id == queued[0].id)
            .values(created_at=datetime.now(UTC) - timedelta(hours=7))
        )
    run_tick(migrated, datetime.now(UTC), retention=False)
    with Session(engine) as s:
        job = s.get(Job, queued[0].id)
        assert job is not None and job.status is JobStatus.FAILED
        assert "no agent" in (job.error or "")
