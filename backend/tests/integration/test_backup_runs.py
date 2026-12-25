"""One alert per backup run (several mailboxes at once), not one per mailbox."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from carborewind_api.db.models import Account, Agent, AgentStatus, Job, JobStatus, Notification

from .test_mail_traffic import accounts, api  # noqa: F401 - fixture
from .test_migrations import enroll, login
from .test_scheduler import run_tick

pytestmark = pytest.mark.integration


def test_one_summary_for_a_run(api: TestClient, engine: Engine, migrated: str) -> None:  # noqa: F811
    h = login(api, engine)
    agent = enroll(api, h)
    emails = accounts(agent, "run")
    with Session(engine) as s:
        ids = {
            a.email: str(a.id)
            for a in s.scalars(select(Account).where(Account.email.in_(emails.values())))
        }
    r = api.post("/api/backups/bulk", json={"account_ids": list(ids.values())}, headers=h)
    assert r.status_code == 202 and r.json()["queued"] == 3
    with Session(engine) as s:
        jobs = list(s.scalars(select(Job).where(Job.status == JobStatus.QUEUED)))
        runs = {j.params.get("run") for j in jobs}
        assert len(jobs) == 3 and len(runs) == 1 and None not in runs
        mine = Notification.dedup_key == f"backup_run:{runs.pop()}"

    # Two mailboxes fail with the same error: no alert per mailbox.
    for _ in range(2):
        claimed = agent.post("/jobs/claim").json()
        failed = {
            "error": "service.AUTH_EXPIRED: auth credentials have expired",
            "retryable": False,
        }
        assert agent.post(f"/jobs/{claimed['job_id']}/fail", failed).status_code == 204

    def per_mailbox() -> list[str]:  # job_failed alerts about these mailboxes
        with Session(engine) as s:
            return [
                n.subject
                for n in s.scalars(select(Notification).where(Notification.event == "job_failed"))
                if any(e in n.subject for e in emails.values())
            ]

    assert per_mailbox() == []
    run_tick(migrated, datetime.now(UTC), retention=False)
    with Session(engine) as s:  # one still queued: the run is not over
        assert not s.scalars(select(Notification).where(mine)).all()
        s.execute(
            update(Job)
            .where(Job.status == JobStatus.QUEUED)
            .values(status=JobStatus.SUCCEEDED, finished_at=datetime.now(UTC))
        )
        s.commit()
    run_tick(migrated, datetime.now(UTC), retention=False)
    run_tick(migrated, datetime.now(UTC), retention=False)  # never twice
    with Session(engine) as s:
        sent = s.scalars(select(Notification).where(mine)).all()
        assert len(sent) == 1
        assert "2 échec(s)" in sent[0].subject and "sur 3 boîte(s)" in sent[0].subject
        body = sent[0].body
        assert body.count("auth credentials have expired") == 1  # grouped by error
        assert "Réussies : 1" in body
        s.execute(update(Agent).values(status=AgentStatus.REVOKED))
        s.commit()

    # A single mailbox backed up by hand keeps its own alert.
    agent = enroll(api, h)
    one = api.post("/api/backups", json={"account_id": ids[emails["ana"]]}, headers=h)
    assert one.status_code == 202
    claimed = agent.post("/jobs/claim").json()
    agent.post(f"/jobs/{claimed['job_id']}/fail", {"error": "boom", "retryable": False})
    assert per_mailbox() == [f"[CarboRewind] Échec : sauvegarde de {emails['ana']}"]
    with Session(engine) as s:
        s.execute(update(Agent).values(status=AgentStatus.REVOKED))
        s.commit()
