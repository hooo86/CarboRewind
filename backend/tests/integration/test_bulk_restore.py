"""Restore many mailboxes in one action: one job per mailbox, one summary alert."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from carborewind_api.db.models import (
    Account,
    Agent,
    AgentStatus,
    BackupType,
    Job,
    JobKind,
    JobStatus,
    Notification,
    Snapshot,
    SnapshotStatus,
)

from .test_mail_traffic import accounts, api  # noqa: F401 - fixture
from .test_migrations import enroll, login
from .test_scheduler import run_tick

pytestmark = pytest.mark.integration


def test_bulk_restore(api: TestClient, engine: Engine, migrated: str) -> None:  # noqa: F811
    h = login(api, engine)
    agent = enroll(api, h)
    emails = accounts(agent, "bulkrestore")
    now = datetime.now(UTC)
    with Session(engine) as s:
        ids = {
            a.email: a.id
            for a in s.scalars(select(Account).where(Account.email.in_(emails.values())))
        }

        def snap(email: str, seq: int, days: int, st: SnapshotStatus) -> Snapshot:
            out = Snapshot(
                account_id=ids[email],
                seq=seq,
                backup_type=BackupType.FULL,
                status=st,
                taken_at=now - timedelta(days=days),
                manifest_ref=f"m/{seq}",
            )
            s.add(out)
            return out

        ana_old = snap(emails["ana"], 1, 10, SnapshotStatus.COMPLETE)
        ana_new = snap(emails["ana"], 2, 1, SnapshotStatus.PARTIAL)
        snap(emails["ben"], 1, 2, SnapshotStatus.COMPLETE)
        snap(emails["ben"], 2, 0, SnapshotStatus.EXPIRED)  # never used
        s.commit()
        old_id, new_id = str(ana_old.id), str(ana_new.id)

    url = "/api/restores/bulk"
    assert api.post(url, json={}, headers=h).status_code == 422
    # « before »: the latest snapshot at that time; ben had none yet.
    body = {"emails": list(emails.values()), "before": (now - timedelta(days=5)).isoformat()}
    r = api.post(url, json={**body, "dry_run": True}, headers=h)
    assert r.status_code == 202, r.text
    assert (r.json()["queued"], r.json()["no_snapshot"]) == (1, 2)
    with Session(engine) as s:
        dry = s.scalars(select(Job).where(Job.params["run"].astext == r.json()["run"])).one()
        assert dry.params["snapshot_id"] == old_id and dry.params["mode"] == "original"
        assert dry.params["dry_run"] is True
        s.execute(update(Job).where(Job.id == dry.id).values(status=JobStatus.CANCELLED))
        s.commit()

    # Latest usable snapshot of each mailbox; news has none.
    r = api.post(url, json={"account_ids": [str(i) for i in ids.values()]}, headers=h).json()
    assert (r["queued"], r["no_snapshot"], r["busy"], r["refused"]) == (2, 1, 0, 0)
    with Session(engine) as s:
        jobs = {
            j.params["source_email"]: j
            for j in s.scalars(select(Job).where(Job.params["run"].astext == r["run"]))
        }
        assert set(jobs) == {emails["ana"], emails["ben"]}
        assert jobs[emails["ana"]].params["snapshot_id"] == new_id
        assert all(j.kind is JobKind.RESTORE for j in jobs.values())
    again = api.post(url, json={"emails": [emails["ana"], "x@nowhere.test"]}, headers=h).json()
    assert (again["queued"], again["busy"], again["unknown"]) == (0, 1, ["x@nowhere.test"])

    # One mailbox incomplete, one failed: no alert per mailbox, one summary.
    first = agent.post("/jobs/claim").json()
    result = {
        "dry_run": False,
        "mode": "original",
        "selected": 3,
        "restored": 2,
        "present": 0,
        "unsupported": 0,
        "failed": {"7": "mail.MESSAGE_TOO_BIG"},
    }
    assert agent.post(f"/jobs/{first['job_id']}/restore-complete", result).status_code == 204
    second = agent.post("/jobs/claim").json()
    failed = {"error": "service.AUTH_EXPIRED", "retryable": False}
    assert agent.post(f"/jobs/{second['job_id']}/fail", failed).status_code == 204
    with Session(engine) as s:
        events = {n.event for n in s.scalars(select(Notification))}
        assert not events & {"restore_failed", "job_failed"}
    run_tick(migrated, datetime.now(UTC), retention=False)
    run_tick(migrated, datetime.now(UTC), retention=False)  # never twice
    with Session(engine) as s:
        sent = s.scalars(select(Notification).where(Notification.event == "restore_run")).all()
        assert len(sent) == 1
        assert "1 échec(s), 1 incomplète(s) sur 2 boîte(s)" in sent[0].subject
        assert "service.AUTH_EXPIRED" in sent[0].body and "(1)" in sent[0].body
        s.execute(update(Agent).values(status=AgentStatus.REVOKED))
        s.commit()
