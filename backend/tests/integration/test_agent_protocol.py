"""Agent enrolment, mTLS-by-proxy authentication, inventory and the job protocol."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.orm import Session

from carborewind_api.config import Settings
from carborewind_api.db.models import (
    Account,
    AccountStatus,
    AuditEvent,
    AuthSource,
    Blob,
    Domain,
    ItemVersion,
    Job,
    JobKind,
    JobStatus,
    Role,
    RoleAssignment,
    Snapshot,
    SnapshotStatus,
    User,
)
from carborewind_api.main import create_app
from carborewind_api.pki import init_ca
from carborewind_api.security.passwords import hash_password

pytestmark = pytest.mark.integration

PASSWORD = "a-long-enough-password"


def _csr(key: Any = None) -> str:
    key = key or ec.generate_private_key(ec.SECP256R1())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ignored")]))
        .sign(key, hashes.SHA256())
    )
    return csr.public_bytes(serialization.Encoding.PEM).decode()


@pytest.fixture
def settings(migrated: str, tmp_path: Path) -> Settings:
    init_ca(tmp_path / "pki")
    return Settings(  # type: ignore[call-arg]
        environment="test",
        database_url=migrated,
        pki_dir=tmp_path / "pki",
        agent_proxy_ips=["testclient"],
        job_lease_seconds=60,
    )


@pytest.fixture
def api(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings), base_url="https://testserver") as client:
        yield client


@pytest.fixture
def admin(api: TestClient, engine: Engine) -> dict[str, str]:
    username = f"root{uuid.uuid4().hex[:8]}"
    with Session(engine) as s, s.begin():
        s.add(
            User(
                username=username,
                auth_source=AuthSource.LOCAL,
                password_hash=hash_password(PASSWORD),
                roles=[RoleAssignment(role=Role.SUPER_ADMIN)],
            )
        )
    r = api.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    return {"X-CSRF-Token": r.json()["csrf_token"]}


class AgentHandle:
    def __init__(self, api: TestClient, agent_id: str, cert_pem: str) -> None:
        self.api = api
        self.id = agent_id
        self.headers = {"X-Client-Verify": "SUCCESS", "X-Client-Cert": quote(cert_pem)}

    def post(self, path: str, json: Any = None) -> Any:
        return self.api.post(f"/api/agent{path}", json=json, headers=self.headers)


def _register(api: TestClient, admin: dict[str, str]) -> dict[str, Any]:
    r = api.post(
        "/api/agents",
        json={"name": f"mx-{uuid.uuid4().hex[:6]}", "hostname": "mail.example.test"},
        headers=admin,
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def agent(api: TestClient, admin: dict[str, str]) -> AgentHandle:
    created = _register(api, admin)
    r = api.post(
        "/api/agent/enroll",
        json={"token": created["enrollment_token"], "csr_pem": _csr(), "version": "0.0.0"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert "BEGIN CERTIFICATE" in body["ca_pem"]
    return AgentHandle(api, body["agent_id"], body["certificate_pem"])


def _inventory(agent: AgentHandle, *emails: str) -> dict[str, str]:
    """Push accounts; returns email -> carbonio id."""
    ids = {e: uuid.uuid4().hex for e in emails}
    r = agent.post(
        "/inventory",
        {"accounts": [{"carbonio_id": i, "email": e, "status": "active"} for e, i in ids.items()]},
    )
    assert r.status_code == 200, r.text
    return ids


def _account_id(engine: Engine, email: str) -> uuid.UUID:
    with Session(engine) as s:
        account = s.scalar(select(Account).where(Account.email == email))
        assert account is not None
        return account.id


def _item(blob_byte: str, subject: str, folder: int = 2) -> dict[str, Any]:
    return {
        "kind": "message",
        "folder": folder,
        "blob": blob_byte * 64,
        "meta_blob": "f" * 63 + blob_byte,
        "size": 100,
        "meta_size": 40,
        "subject": subject,
        "sender": "bob@example.test",
        "date": "2026-11-17T09:00:00+00:00",
    }


FOLDERS = [
    {"id": 2, "parent": 1, "path": "/Inbox", "view": "message"},
    {"id": 5, "parent": 1, "path": "/Sent", "view": "message"},
]


# ------------------------------------------------------------------ enrolment & authentication


def test_enrollment_token_is_single_use(api: TestClient, admin: dict[str, str]) -> None:
    created = _register(api, admin)
    body = {"token": created["enrollment_token"], "csr_pem": _csr()}
    assert api.post("/api/agent/enroll", json=body).status_code == 200
    assert api.post("/api/agent/enroll", json=body).status_code == 401


def test_enrollment_rejects_expired_token_bad_csr_and_rsa(
    api: TestClient, admin: dict[str, str], engine: Engine
) -> None:
    created = _register(api, admin)
    bad = api.post(
        "/api/agent/enroll", json={"token": created["enrollment_token"], "csr_pem": "garbage"}
    )
    assert bad.status_code == 422
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    rsa_csr = api.post(
        "/api/agent/enroll", json={"token": created["enrollment_token"], "csr_pem": _csr(rsa_key)}
    )
    assert rsa_csr.status_code == 422
    from carborewind_api.db.models import Agent

    with Session(engine) as s, s.begin():
        s.execute(
            update(Agent)
            .where(Agent.id == uuid.UUID(created["id"]))
            .values(enrollment_expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    expired = api.post(
        "/api/agent/enroll", json={"token": created["enrollment_token"], "csr_pem": _csr()}
    )
    assert expired.status_code == 401


def test_agent_authentication(
    api: TestClient, agent: AgentHandle, admin: dict[str, str], settings: Settings
) -> None:
    assert agent.post("/jobs/claim").status_code in (200, 204)
    # Missing verification header, or a certificate we never issued.
    assert (
        api.post(
            "/api/agent/jobs/claim", headers={"X-Client-Cert": agent.headers["X-Client-Cert"]}
        ).status_code
        == 401
    )
    other = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "rogue")])
    rogue = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(other.public_key())
        .serial_number(1)
        .not_valid_before(datetime.now(UTC))
        .not_valid_after(datetime.now(UTC) + timedelta(days=1))
        .sign(other, hashes.SHA256())
    )
    rogue_pem = rogue.public_bytes(serialization.Encoding.PEM).decode()
    assert (
        api.post(
            "/api/agent/jobs/claim",
            headers={"X-Client-Verify": "SUCCESS", "X-Client-Cert": quote(rogue_pem)},
        ).status_code
        == 401
    )
    # Revocation takes effect immediately.
    assert api.post(f"/api/agents/{agent.id}/revoke", headers=admin).status_code == 200
    assert agent.post("/jobs/claim").status_code == 401
    # A new token lets the VM enrol again under the same name (same id, history kept).
    r = api.post(f"/api/agents/{agent.id}/token", headers=admin)
    assert r.status_code == 200, r.text
    token = r.json()["enrollment_token"]
    r = api.post("/api/agent/enroll", json={"token": token, "csr_pem": _csr(), "version": "0"})
    assert r.status_code == 200, r.text
    assert r.json()["agent_id"] == agent.id
    again = AgentHandle(api, agent.id, r.json()["certificate_pem"])
    assert again.post("/jobs/claim").status_code in (200, 204)
    # The token is single-use.
    r = api.post("/api/agent/enroll", json={"token": token, "csr_pem": _csr(), "version": "0"})
    assert r.status_code == 401
    assert api.post(f"/api/agents/{uuid.uuid4()}/token", headers=admin).status_code == 404
    # An enrolled name is refused; a revoked one is taken again (same id).
    name = api.get("/api/agents", headers=admin).json()
    mine = next(a for a in name if a["id"] == agent.id)["name"]
    body = {"name": mine, "hostname": "mail.example.test"}
    assert api.post("/api/agents", json=body, headers=admin).status_code == 409
    assert api.post(f"/api/agents/{agent.id}/revoke", headers=admin).status_code == 200
    r = api.post("/api/agents", json={**body, "role": "standby"}, headers=admin)
    assert r.status_code == 201, r.text
    assert r.json()["id"] == agent.id and r.json()["status"] == "pending"
    assert r.json()["role"] == "standby"


def test_agent_headers_only_accepted_from_proxy(
    migrated: str, tmp_path: Path, agent: AgentHandle
) -> None:
    settings = Settings(
        environment="test",
        database_url=migrated,  # type: ignore[arg-type]
        pki_dir=tmp_path / "pki",
        agent_proxy_ips=["10.0.0.1"],
    )
    with TestClient(create_app(settings), base_url="https://testserver") as direct:
        r = direct.post("/api/agent/jobs/claim", headers=agent.headers)
    assert r.status_code == 403


def test_only_super_admin_manages_agents(api: TestClient, engine: Engine) -> None:
    username = f"v{uuid.uuid4().hex[:8]}"
    with Session(engine) as s, s.begin():
        s.add(
            User(
                username=username,
                auth_source=AuthSource.LOCAL,
                password_hash=hash_password(PASSWORD),
                roles=[RoleAssignment(role=Role.VIEWER)],
            )
        )
    csrf = api.post("/api/auth/login", json={"username": username, "password": PASSWORD}).json()[
        "csrf_token"
    ]
    assert api.get("/api/agents").status_code == 403
    assert (
        api.post(
            "/api/agents", json={"name": "x", "hostname": "h"}, headers={"X-CSRF-Token": csrf}
        ).status_code
        == 403
    )


# ------------------------------------------------------------------ inventory


def test_inventory_upsert_and_complete_sync(agent: AgentHandle, engine: Engine) -> None:
    domain = f"i{uuid.uuid4().hex[:6]}.test"
    ids = _inventory(agent, f"a@{domain}", f"b@{domain}")
    r = agent.post(
        "/inventory",
        {
            "accounts": [
                {"carbonio_id": ids[f"a@{domain}"], "email": f"a@{domain}", "status": "locked"}
            ],
            "complete": True,
        },
    )
    assert r.json()["accounts_updated"] == 1
    assert r.json()["accounts_deleted"] >= 1
    with Session(engine) as s:
        statuses = {
            a.email: a.status
            for a in s.scalars(select(Account).join(Domain).where(Domain.name == domain))
        }
    assert statuses == {f"a@{domain}": "locked", f"b@{domain}": "deleted"}


# ------------------------------------------------------------------ job protocol


def _drain(agent: AgentHandle) -> None:
    """Fail any job left over by other tests so each test starts from an empty queue."""
    while (r := agent.post("/jobs/claim")).status_code == 200:
        agent.post(f"/jobs/{r.json()['job_id']}/fail", {"error": "drain", "retryable": False})


def test_full_then_incremental_backup_updates_catalogue(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    _drain(agent)
    email = f"alice@{uuid.uuid4().hex[:6]}.test"
    _inventory(agent, email)
    account_id = _account_id(engine, email)

    # 1. A user requests a backup; the agent claims it.
    job = api.post("/api/backups", json={"account_id": str(account_id)}, headers=admin)
    assert job.status_code == 202, job.text
    claimed = agent.post("/jobs/claim").json()
    assert claimed["job_id"] == job.json()["id"]
    assert claimed["seq"] == 1 and claimed["previous"] is None
    assert claimed["account_email"] == email
    assert (
        agent.post(
            f"/jobs/{claimed['job_id']}/heartbeat",
            {"checkpoint": {"done": {}}, "progress": {"items": 2}},
        ).status_code
        == 204
    )
    full = {
        "backup_type": "full",
        "manifest_ref": "m/1",
        "token": "100",
        "item_count": 3,
        "size_bytes": 300,
        "new_bytes": 250,
        "folders": FOLDERS,
        "added": {
            "257": _item("a", "Facture 1"),
            "258": _item("b", "Facture 2"),
            "259": _item("c", "Réponse", 5),
        },
    }
    assert agent.post(f"/jobs/{claimed['job_id']}/complete", full).status_code == 204
    # Retried complete (lost answer) is idempotent.
    assert agent.post(f"/jobs/{claimed['job_id']}/complete", full).status_code == 204
    assert api.get(f"/api/jobs/{claimed['job_id']}").json()["status"] == "succeeded"

    # 2. Incremental: 257 modified, 258 deleted, 260 added.
    api.post("/api/backups", json={"account_id": str(account_id)}, headers=admin)
    second = agent.post("/jobs/claim").json()
    assert second["seq"] == 2
    assert second["previous"]["token"] == "100"
    incr = {
        "backup_type": "incremental",
        "manifest_ref": "m/2",
        "token": "120",
        "item_count": 3,
        "size_bytes": 300,
        "new_bytes": 40,
        "folders": FOLDERS,
        "removed": [257, 258],
        "added": {"257": _item("d", "Facture 1 (lue)"), "260": _item("e", "Nouveau")},
    }
    assert agent.post(f"/jobs/{second['job_id']}/complete", incr).status_code == 204

    with Session(engine) as s:

        def at(seq: int) -> dict[int, str | None]:
            rows = s.execute(
                select(ItemVersion.carbonio_item_id, ItemVersion.subject).where(
                    ItemVersion.account_id == account_id,
                    ItemVersion.from_seq <= seq,
                    (ItemVersion.to_seq.is_(None)) | (ItemVersion.to_seq > seq),
                )
            )
            return dict(rows.tuples().all())

        assert at(1) == {257: "Facture 1", 258: "Facture 2", 259: "Réponse"}
        assert at(2) == {257: "Facture 1 (lue)", 259: "Réponse", 260: "Nouveau"}
        snaps = s.scalars(
            select(Snapshot).where(Snapshot.account_id == account_id).order_by(Snapshot.seq)
        ).all()
        assert [(x.seq, x.backup_type, x.status, x.sync_token) for x in snaps] == [
            (1, "full", "complete", "100"),
            (2, "incremental", "complete", "120"),
        ]


def test_full_backup_without_base_replaces_the_catalogue(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    """The previous manifest is gone: the agent cannot tell what was deleted since."""
    _drain(agent)
    email = f"base@{uuid.uuid4().hex[:6]}.test"
    _inventory(agent, email)
    account_id = _account_id(engine, email)
    listed = (
        {"257": _item("a", "Gardé"), "258": _item("b", "Supprimé depuis")},
        {"257": _item("a", "Gardé"), "260": _item("e", "Nouveau")},
    )
    for added in listed:
        api.post("/api/backups", json={"account_id": str(account_id)}, headers=admin)
        claimed = agent.post("/jobs/claim").json()
        body = {
            "backup_type": "full",
            "manifest_ref": "m/x",
            "token": "1",
            "item_count": 2,
            "size_bytes": 200,
            "new_bytes": 0,
            "folders": FOLDERS,
            "added": added,
        }
        assert agent.post(f"/jobs/{claimed['job_id']}/complete", body).status_code == 204
    with Session(engine) as s:
        open_items = s.scalars(
            select(ItemVersion.carbonio_item_id).where(
                ItemVersion.account_id == account_id, ItemVersion.to_seq.is_(None)
            )
        ).all()
        assert sorted(open_items) == [257, 260]


def test_abandoned_job_is_resumed_with_its_checkpoint(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    _drain(agent)
    email = f"bob@{uuid.uuid4().hex[:6]}.test"
    _inventory(agent, email)
    job_id = api.post(
        "/api/backups", json={"account_id": str(_account_id(engine, email))}, headers=admin
    ).json()["id"]
    first = agent.post("/jobs/claim").json()
    agent.post(f"/jobs/{job_id}/heartbeat", {"checkpoint": {"done": {"257": {"x": 1}}}})
    # The agent dies: nothing happens until the lease expires.
    assert agent.post("/jobs/claim").status_code == 204
    with Session(engine) as s, s.begin():
        s.execute(
            update(Job)
            .where(Job.id == uuid.UUID(job_id))
            .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    resumed = agent.post("/jobs/claim").json()
    assert resumed["job_id"] == job_id
    assert resumed["attempt"] == 2
    assert resumed["checkpoint"] == {"done": {"257": {"x": 1}}}
    assert (resumed["snapshot_id"], resumed["seq"]) == (first["snapshot_id"], first["seq"])


def test_released_job_resumes_at_once_without_counting(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    _drain(agent)
    email = f"dan@{uuid.uuid4().hex[:6]}.test"
    _inventory(agent, email)
    job_id = api.post(
        "/api/backups", json={"account_id": str(_account_id(engine, email))}, headers=admin
    ).json()["id"]
    for _ in range(5):  # five agent updates in a row never exhaust the 3 attempts
        claimed = agent.post("/jobs/claim").json()
        assert claimed["job_id"] == job_id and claimed["attempt"] == 1
        agent.post(f"/jobs/{job_id}/heartbeat", {"checkpoint": {"done": {"2": {"x": 1}}}})
        assert agent.post(f"/jobs/{job_id}/release").status_code == 204
    resumed = agent.post("/jobs/claim").json()
    assert resumed["checkpoint"] == {"done": {"2": {"x": 1}}}
    assert agent.post(f"/jobs/{uuid.uuid4()}/release").status_code == 404


def test_lease_expiring_too_often_fails_the_job(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    _drain(agent)
    email = f"carl@{uuid.uuid4().hex[:6]}.test"
    _inventory(agent, email)
    job_id = api.post(
        "/api/backups", json={"account_id": str(_account_id(engine, email))}, headers=admin
    ).json()["id"]
    for _ in range(3):
        assert agent.post("/jobs/claim").status_code == 200
        with Session(engine) as s, s.begin():
            s.execute(
                update(Job)
                .where(Job.id == uuid.UUID(job_id))
                .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
    assert agent.post("/jobs/claim").status_code == 204
    status = api.get(f"/api/jobs/{job_id}").json()
    assert status["status"] == "failed"
    assert "lease expired" in status["error"]


def test_failure_is_retried_then_final(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    _drain(agent)
    email = f"dan@{uuid.uuid4().hex[:6]}.test"
    _inventory(agent, email)
    job_id = api.post(
        "/api/backups", json={"account_id": str(_account_id(engine, email))}, headers=admin
    ).json()["id"]
    agent.post("/jobs/claim")
    agent.post(f"/jobs/{job_id}/fail", {"error": "carbonio busy", "retryable": True})
    assert api.get(f"/api/jobs/{job_id}").json()["status"] == "queued"
    agent.post("/jobs/claim")
    agent.post(f"/jobs/{job_id}/fail", {"error": "account.NO_SUCH_ACCOUNT", "retryable": False})
    final = api.get(f"/api/jobs/{job_id}").json()
    assert final["status"] == "failed"
    # A finished job cannot be completed or heart-beaten any more.
    assert agent.post(f"/jobs/{job_id}/heartbeat", {}).status_code == 409


def test_jobs_of_other_agents_are_not_accessible(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    _drain(agent)
    email = f"eve@{uuid.uuid4().hex[:6]}.test"
    _inventory(agent, email)
    api.post("/api/backups", json={"account_id": str(_account_id(engine, email))}, headers=admin)
    job_id = agent.post("/jobs/claim").json()["job_id"]
    created = _register(api, admin)
    body = api.post(
        "/api/agent/enroll", json={"token": created["enrollment_token"], "csr_pem": _csr()}
    ).json()
    other = AgentHandle(api, body["agent_id"], body["certificate_pem"])
    assert other.post(f"/jobs/{job_id}/heartbeat", {}).status_code == 404
    assert other.post(f"/jobs/{uuid.uuid4()}/fail", {"error": "x"}).status_code == 404


def test_backup_request_rbac(api: TestClient, agent: AgentHandle, engine: Engine) -> None:
    email = f"fay@{uuid.uuid4().hex[:6]}.test"
    _inventory(agent, email)
    account_id = _account_id(engine, email)
    with Session(engine) as s:
        domain_id = s.scalar(select(Account.domain_id).where(Account.id == account_id))
        other_domain = Domain(name=f"o{uuid.uuid4().hex[:6]}.test")
        s.add(other_domain)
        s.commit()
        other_id = other_domain.id

    def login(role: Role, domain: uuid.UUID | None) -> dict[str, str]:
        name = f"r{uuid.uuid4().hex[:8]}"
        with Session(engine) as s, s.begin():
            s.add(
                User(
                    username=name,
                    auth_source=AuthSource.LOCAL,
                    password_hash=hash_password(PASSWORD),
                    roles=[RoleAssignment(role=role, domain_id=domain)],
                )
            )
        api.cookies.clear()
        r = api.post("/api/auth/login", json={"username": name, "password": PASSWORD})
        return {"X-CSRF-Token": r.json()["csrf_token"]}

    body = {"account_id": str(account_id)}
    assert (
        api.post("/api/backups", json=body, headers=login(Role.DOMAIN_ADMIN, other_id)).status_code
        == 403
    )
    assert api.post("/api/backups", json=body, headers=login(Role.VIEWER, None)).status_code == 403
    assert (
        api.post(
            "/api/backups",
            json={"account_id": str(uuid.uuid4())},
            headers=login(Role.DOMAIN_ADMIN, domain_id),
        ).status_code
        == 403
    )
    assert (
        api.post("/api/backups", json=body, headers=login(Role.DOMAIN_ADMIN, domain_id)).status_code
        == 202
    )


def test_pki_init_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from carborewind_api import cli
    from carborewind_api.config import get_settings

    monkeypatch.setenv("CARBOREWIND_PKI_DIR", str(tmp_path / "ca"))
    get_settings.cache_clear()
    try:
        assert cli.main(["pki-init"]) == 0
        assert (tmp_path / "ca" / "ca.key").stat().st_mode & 0o077 == 0
        assert cli.main(["pki-init"]) == 1  # never overwrites a CA
    finally:
        get_settings.cache_clear()


def test_proxy_recognised_by_shared_secret(
    migrated: str, tmp_path: Path, agent: AgentHandle
) -> None:
    settings = Settings(
        environment="test",
        database_url=migrated,  # type: ignore[arg-type]
        pki_dir=tmp_path / "pki",
        agent_proxy_ips=[],
        agent_proxy_secret="proxy-secret-for-tests",
    )
    with TestClient(create_app(settings), base_url="https://testserver") as api:
        assert api.post("/api/agent/jobs/claim", headers=agent.headers).status_code == 403
        wrong = {**agent.headers, "X-Proxy-Auth": "nope"}
        assert api.post("/api/agent/jobs/claim", headers=wrong).status_code == 403
        good = {**agent.headers, "X-Proxy-Auth": "proxy-secret-for-tests"}
        assert api.post("/api/agent/jobs/claim", headers=good).status_code in (200, 204)


def test_cli_agent_create_and_backup(
    api: TestClient,
    settings: Settings,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from carborewind_api import cli
    from carborewind_api.config import get_settings

    monkeypatch.setenv("CARBOREWIND_DATABASE_URL", str(settings.database_url.get_secret_value()))  # type: ignore[union-attr]
    get_settings.cache_clear()
    try:
        assert cli.main(["agent-create", f"cli-{uuid.uuid4().hex[:6]}", "mx.example.test"]) == 0
        token = capsys.readouterr().out.strip().splitlines()[-1]
        enrolled = api.post("/api/agent/enroll", json={"token": token, "csr_pem": _csr()})
        assert enrolled.status_code == 200
        body = enrolled.json()
        agent = AgentHandle(api, body["agent_id"], body["certificate_pem"])
        _drain(agent)
        email = f"cli@{uuid.uuid4().hex[:6]}.test"
        _inventory(agent, email)
        assert cli.main(["backup", email.upper(), "--full"]) == 0
        claimed = agent.post("/jobs/claim").json()
        assert claimed["account_email"] == email
        assert claimed["params"]["backup_type"] == "full"
        with pytest.raises(SystemExit, match="unknown account"):
            cli.main(["backup", "nobody@nowhere.test"])
    finally:
        get_settings.cache_clear()


def test_cli_agent_create_reissues_pending_token_and_protects_enrolled(
    api: TestClient,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from carborewind_api import cli
    from carborewind_api.config import get_settings

    monkeypatch.setenv("CARBOREWIND_DATABASE_URL", str(settings.database_url.get_secret_value()))  # type: ignore[union-attr]
    get_settings.cache_clear()
    name = f"re-{uuid.uuid4().hex[:6]}"
    try:
        assert cli.main(["agent-create", name, "mx.example.test"]) == 0
        first = capsys.readouterr().out.strip().splitlines()[-1]
        # Same name again while still pending: new token, the old one stops working.
        assert cli.main(["agent-create", name, "mx2.example.test"]) == 0
        second = capsys.readouterr().out.strip().splitlines()[-1]
        assert second != first
        assert (
            api.post("/api/agent/enroll", json={"token": first, "csr_pem": _csr()}).status_code
            == 401
        )
        assert (
            api.post("/api/agent/enroll", json={"token": second, "csr_pem": _csr()}).status_code
            == 200
        )
        # Once enrolled, the name is protected.
        with pytest.raises(SystemExit, match="is enrolled"):
            cli.main(["agent-create", name, "evil.example.test"])
    finally:
        get_settings.cache_clear()


# ------------------------------------------------------------------ restore


def _login_as(
    api: TestClient, engine: Engine, role: Role, domain: uuid.UUID | None
) -> dict[str, str]:
    name = f"r{uuid.uuid4().hex[:8]}"
    with Session(engine) as s, s.begin():
        s.add(
            User(
                username=name,
                auth_source=AuthSource.LOCAL,
                password_hash=hash_password(PASSWORD),
                roles=[RoleAssignment(role=role, domain_id=domain)],
            )
        )
    api.cookies.clear()
    r = api.post("/api/auth/login", json={"username": name, "password": PASSWORD})
    return {"X-CSRF-Token": r.json()["csrf_token"]}


def _two_snapshots(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine, email: str
) -> tuple[uuid.UUID, list[str]]:
    """Full backup (257, 258 in Inbox, 259 in Sent) then incremental (257 changed, 258 gone)."""
    _drain(agent)
    _inventory(agent, email)
    account_id = _account_id(engine, email)
    snapshots = []
    for body in (
        {
            "backup_type": "full",
            "manifest_ref": "m/1",
            "token": "100",
            "item_count": 3,
            "size_bytes": 300,
            "new_bytes": 300,
            "folders": FOLDERS,
            "added": {
                "257": _item("a", "Facture 1"),
                "258": _item("b", "Facture 2"),
                "259": _item("c", "Réponse", 5),
            },
        },
        {
            "backup_type": "incremental",
            "manifest_ref": "m/2",
            "token": "120",
            "item_count": 2,
            "size_bytes": 200,
            "new_bytes": 100,
            "folders": FOLDERS,
            "removed": [257, 258],
            "added": {"257": _item("d", "Facture 1 (lue)")},
        },
    ):
        r = api.post("/api/backups", json={"account_id": str(account_id)}, headers=admin)
        assert r.status_code == 202, r.text
        claimed = agent.post("/jobs/claim").json()
        assert agent.post(f"/jobs/{claimed['job_id']}/complete", body).status_code == 204
        snapshots.append(claimed["snapshot_id"])
    return account_id, snapshots


def test_snapshot_catalogue_is_point_in_time(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    account_id, (s1, s2) = _two_snapshots(
        api, admin, agent, engine, f"hugo@{uuid.uuid4().hex[:6]}.test"
    )
    base = f"/api/accounts/{account_id}/snapshots"
    folders = {f["path"]: f for f in api.get(f"{base}/{s1}/folders").json()}
    assert folders["/Inbox"]["item_count"] == 2 and folders["/Sent"]["item_count"] == 1
    assert folders["/Inbox"]["view"] == "message"
    assert api.get(f"{base}/{s2}/folders").json()[0]["item_count"] == 1

    def subjects(snap: str, **params: Any) -> list[str]:
        page = api.get(f"{base}/{snap}/items", params=params).json()
        return sorted(i["subject"] for i in page["items"])

    assert subjects(s1) == ["Facture 1", "Facture 2", "Réponse"]
    assert subjects(s2) == ["Facture 1 (lue)", "Réponse"]
    assert subjects(s1, q="FACTURE") == ["Facture 1", "Facture 2"]
    assert subjects(s1, q="%") == []  # wildcards are literal
    assert subjects(s1, folder_id=5) == ["Réponse"]
    page = api.get(f"{base}/{s1}/items", params={"limit": 1}).json()
    assert page["total"] == 3 and len(page["items"]) == 1
    # A snapshot of another account is refused like an unknown one.
    other, _ = _two_snapshots(api, admin, agent, engine, f"ines@{uuid.uuid4().hex[:6]}.test")
    assert api.get(f"/api/accounts/{other}/snapshots/{s1}/folders").status_code == 403
    assert api.get(f"{base}/{uuid.uuid4()}/items").status_code == 403


def test_restore_request_claim_and_result(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    email = f"jade@{uuid.uuid4().hex[:6]}.test"
    account_id, (s1, _) = _two_snapshots(api, admin, agent, engine, email)
    r = api.post(
        "/api/restores",
        json={"account_id": str(account_id), "snapshot_id": s1, "item_ids": [258, 258]},
        headers=admin,
    )
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["kind"] == "restore" and job["status"] == "queued"
    assert (job["restore_mode"], job["dry_run"], job["snapshot_seq"]) == ("new_folder", False, 1)
    assert job["source_email"] == job["account_email"] == email

    claimed = agent.post("/jobs/claim").json()
    assert claimed["job_id"] == job["id"] and claimed["kind"] == "restore"
    params = claimed["params"]
    assert params["item_ids"] == [258] and params["snapshot_id"] == s1
    assert params["label"].startswith("CarboRewind ") and params["label"].endswith(" UTC #1")
    assert "/" not in params["label"]
    assert claimed["carbonio_id"] == params["source_carbonio_id"]

    result = {
        "dry_run": False,
        "mode": "new_folder",
        "root": "/" + params["label"],
        "selected": 1,
        "restored": 0,
        "present": 0,
        "unsupported": 0,
        "failed": {"258": "mail.MESSAGE_TOO_BIG"},
        "by_kind": {},
        "folders_created": ["/" + params["label"], "/" + params["label"] + "/Inbox"],
    }
    assert agent.post(f"/jobs/{job['id']}/restore-complete", result).status_code == 204
    assert agent.post(f"/jobs/{job['id']}/restore-complete", result).status_code == 204
    done = api.get(f"/api/jobs/{job['id']}").json()
    assert done["status"] == "succeeded"
    assert done["error"] == "1 item(s) could not be restored"
    assert done["progress"]["failed_count"] == 1
    with Session(engine) as s:
        event = s.scalar(
            select(AuditEvent)
            .where(AuditEvent.action == "restore.complete")
            .order_by(AuditEvent.id.desc())
        )
        assert event is not None and event.outcome == "failure"
        assert event.details["source"] == email

    # A backup job cannot be completed as a restore.
    api.post("/api/backups", json={"account_id": str(account_id)}, headers=admin)
    backup = agent.post("/jobs/claim").json()
    assert agent.post(f"/jobs/{backup['job_id']}/restore-complete", result).status_code == 422


def test_restore_request_validation_and_rbac(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    email = f"kim@{uuid.uuid4().hex[:6]}.test"
    account_id, (s1, _) = _two_snapshots(api, admin, agent, engine, email)
    other_email = f"lea@{email.split('@')[1]}"
    _inventory(agent, other_email)
    other = _account_id(engine, other_email)
    base = {"account_id": str(account_id), "snapshot_id": s1}

    def post(body: dict[str, Any], headers: dict[str, str] = admin) -> int:
        return api.post("/api/restores", json=body, headers=headers).status_code

    assert post({**base, "target_account_id": str(other), "mode": "original"}) == 422
    assert post({**base, "folder_ids": [2], "item_ids": [257]}) == 422
    assert post({**base, "mode": "overwrite"}) == 422
    assert post({**base, "target_account_id": str(uuid.uuid4())}) == 403
    assert post({**base, "target_account_id": str(other), "dry_run": True}) == 202
    with Session(engine) as s, s.begin():
        s.execute(update(Account).where(Account.id == other).values(status=AccountStatus.DELETED))
    assert post({**base, "target_account_id": str(other)}) == 409
    with Session(engine) as s, s.begin():
        s.execute(
            update(Snapshot)
            .where(Snapshot.id == uuid.UUID(s1))
            .values(status=SnapshotStatus.EXPIRED)
        )
    assert post(base) == 410

    with Session(engine) as s:
        domain_id = s.scalar(select(Account.domain_id).where(Account.id == account_id))
    s2 = api.get(f"/api/accounts/{account_id}/snapshots").json()["items"][0]["id"]
    ok = {**base, "snapshot_id": s2, "dry_run": True}
    # Viewers see the folder tree but neither item subjects nor the restore button.
    viewer = _login_as(api, engine, Role.VIEWER, domain_id)
    assert api.get(f"/api/accounts/{account_id}/snapshots/{s2}/folders").status_code == 200
    assert api.get(f"/api/accounts/{account_id}/snapshots/{s2}/items").status_code == 403
    assert post(ok, viewer) == 403
    with Session(engine) as s, s.begin():
        elsewhere = Domain(name=f"x{uuid.uuid4().hex[:6]}.test")
        s.add(elsewhere)
        s.flush()
        elsewhere_id = elsewhere.id
    outsider = _login_as(api, engine, Role.RESTORE_OPERATOR, elsewhere_id)
    assert post(ok, outsider) == 403
    operator = _login_as(api, engine, Role.RESTORE_OPERATOR, domain_id)
    assert api.get(f"/api/accounts/{account_id}/snapshots/{s2}/items").status_code == 200
    assert post(ok, operator) == 202


def _idle(engine: Engine) -> None:
    """No job in progress: other tests leave some, and a purge waits for running backups."""
    with Session(engine) as s, s.begin():
        s.execute(
            update(Job)
            .where(Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]))
            .values(status=JobStatus.CANCELLED, lease_expires_at=None)
        )


def test_purge_job_plan_and_result(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    email = f"purge@{uuid.uuid4().hex[:6]}.test"
    account_id, (s1, s2) = _two_snapshots(api, admin, agent, engine, email)
    # Retention expired the first snapshot and pruned the versions only it needed; their
    # blobs (unique to this test: other tests share the "a"…"e" blobs) became orphans.
    gone = [uuid.uuid4().hex * 2, uuid.uuid4().hex * 2]
    _idle(engine)
    with Session(engine) as s, s.begin():
        s.execute(
            update(Snapshot)
            .where(Snapshot.id == uuid.UUID(s1))
            .values(status=SnapshotStatus.EXPIRED)
        )
        s.add_all(Blob(id=b, size=100, stored_size=100) for b in gone)
        s.add(Job(kind=JobKind.PURGE, status=JobStatus.QUEUED, priority=0))
    claimed = agent.post("/jobs/claim").json()
    assert claimed["kind"] == "purge"
    params = claimed["params"]
    assert {"account": _carbonio(engine, account_id), "snapshot": s1} in params["manifests"]
    assert set(gone) <= set(params["blobs"])
    assert "d" * 64 not in params["blobs"]  # still referenced by snapshot 2
    result = {
        "manifests_deleted": [s1, str(uuid.uuid4())],  # unplanned ids are ignored
        "blobs_deleted": [*gone, "d" * 64],
        "freed_bytes": 200,
    }
    assert agent.post(f"/jobs/{claimed['job_id']}/purge-complete", result).status_code == 204
    assert agent.post(f"/jobs/{claimed['job_id']}/purge-complete", result).status_code == 204
    with Session(engine) as s:
        assert s.get(Snapshot, uuid.UUID(s1)).purged_at is not None  # type: ignore[union-attr]
        assert s.get(Snapshot, uuid.UUID(s2)).purged_at is None  # type: ignore[union-attr]
        assert s.get(Blob, gone[0]) is None
        assert s.get(Blob, "d" * 64) is not None
        job = s.get(Job, uuid.UUID(claimed["job_id"]))
        assert job is not None and job.status == "succeeded"
        assert job.progress == {"manifests": 1, "blobs": 2, "freed_bytes": 200}
    # A restore job cannot be completed as a purge.
    api.post(
        "/api/restores",
        json={"account_id": str(account_id), "snapshot_id": s2, "dry_run": True},
        headers=admin,
    )
    restore = agent.post("/jobs/claim").json()
    assert agent.post(f"/jobs/{restore['job_id']}/purge-complete", result).status_code == 422


def test_purge_never_runs_beside_a_backup(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    _idle(engine)
    emails = [f"{n}@{uuid.uuid4().hex[:6]}.test" for n in ("p1", "p2")]
    for email in emails:
        _inventory(agent, email)
    accounts = [_account_id(engine, e) for e in emails]
    late = uuid.uuid4().hex * 2
    api.post("/api/backups", json={"account_id": str(accounts[0])}, headers=admin)
    backup = agent.post("/jobs/claim").json()
    assert backup["kind"] == "backup"
    with Session(engine) as s, s.begin():
        s.add(Job(kind=JobKind.PURGE, status=JobStatus.QUEUED, priority=0))
    # The second slot of the agent asks: the purge waits, another backup may start.
    assert agent.post("/jobs/claim").status_code == 204
    fail = {"error": "x", "retryable": False}
    assert agent.post(f"/jobs/{backup['job_id']}/fail", fail).status_code == 204
    purge = agent.post("/jobs/claim").json()
    assert purge["kind"] == "purge" and late not in purge["params"]["blobs"]
    api.post("/api/backups", json={"account_id": str(accounts[1])}, headers=admin)
    assert agent.post("/jobs/claim").status_code == 204  # the backup waits for the purge
    # Interrupted, then claimed again: planned again.
    with Session(engine) as s, s.begin():
        s.add(Blob(id=late, size=1, stored_size=1))
    assert agent.post(f"/jobs/{purge['job_id']}/release").status_code == 204
    again = agent.post("/jobs/claim").json()
    assert again["job_id"] == purge["job_id"] and late in again["params"]["blobs"]
    assert agent.post(f"/jobs/{again['job_id']}/purge-complete", {}).status_code == 204
    assert agent.post("/jobs/claim").json()["kind"] == "backup"
    _idle(engine)
    with Session(engine) as s, s.begin():
        s.execute(delete(Blob).where(Blob.id == late))


def test_proxy_replaces_the_address_sent_by_the_client() -> None:
    conf = Path(__file__).parents[3] / "deploy" / "nginx" / "carborewind-locations.inc"
    sent = [x.split()[-1] for x in conf.read_text().splitlines() if "X-Forwarded-For $" in x]
    assert sent and set(sent) == {"$remote_addr;"}


def _carbonio(engine: Engine, account_id: uuid.UUID) -> str:
    with Session(engine) as s:
        value = s.scalar(select(Account.carbonio_id).where(Account.id == account_id))
        assert value is not None
        return value


def test_inventory_moves_an_account_renamed_into_another_domain(
    agent: AgentHandle, engine: Engine
) -> None:
    entry = {"carbonio_id": uuid.uuid4().hex, "status": "active"}
    for _ in range(2):
        domain = f"m{uuid.uuid4().hex[:6]}.test"
        body = {"accounts": [{**entry, "email": f"Moved@{domain}"}]}
        assert agent.post("/inventory", body).status_code == 200
        with Session(engine) as s:
            account = s.scalar(select(Account).where(Account.carbonio_id == entry["carbonio_id"]))
            assert account is not None
            owner = s.get(Domain, account.domain_id)
            assert owner is not None and owner.name == domain


def test_inventory_stores_account_details(agent: AgentHandle, engine: Engine) -> None:
    email = f"det@{uuid.uuid4().hex[:6]}.test"
    cid = uuid.uuid4().hex
    entry = {
        "carbonio_id": cid,
        "email": email,
        "status": "active",
        "display_name": "Det Ail",
        "aliases": ["Alias@Example.test"],
        "cos": "vip",
        "quota_bytes": 2000,
        "used_bytes": 500,
        "is_admin": True,
        "last_login_at": "2026-11-18T09:30:00+00:00",
    }
    assert agent.post("/inventory", {"accounts": [entry]}).status_code == 200
    # A later inventory without usage (refused by Carbonio) keeps the last known figure.
    del entry["used_bytes"]
    entry["display_name"] = "Det Renamed"
    assert agent.post("/inventory", {"accounts": [entry]}).status_code == 200
    with Session(engine) as s:
        acc = s.scalar(select(Account).where(Account.carbonio_id == cid))
        assert acc is not None
        assert (acc.display_name, acc.cos, acc.quota_bytes, acc.used_bytes, acc.is_admin) == (
            "Det Renamed",
            "vip",
            2000,
            500,
            True,
        )
        assert acc.aliases == ["alias@example.test"]
        assert acc.last_login_at is not None


def test_failures_and_partial_backups_are_notified(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    from carborewind_api.db.models import AppSetting, Notification
    from carborewind_api.notifications import SmtpConfig

    _drain(agent)
    cfg = SmtpConfig(enabled=True, host="smtp", sender="a@b.c", recipients=["ops@b.c"])
    with Session(engine) as s, s.begin():
        s.merge(AppSetting(key="smtp", value=cfg.to_json()))
    try:
        email = f"note@{uuid.uuid4().hex[:6]}.test"
        _inventory(agent, email)
        account_id = _account_id(engine, email)
        # A retryable failure is not notified; the final one is.
        api.post("/api/backups", json={"account_id": str(account_id)}, headers=admin)
        job = agent.post("/jobs/claim").json()
        agent.post(f"/jobs/{job['job_id']}/fail", {"error": "busy", "retryable": True})
        job = agent.post("/jobs/claim").json()
        agent.post(f"/jobs/{job['job_id']}/fail", {"error": "no such account", "retryable": False})
        # A partial backup is notified.
        api.post("/api/backups", json={"account_id": str(account_id)}, headers=admin)
        job = agent.post("/jobs/claim").json()
        partial = {
            "backup_type": "full",
            "manifest_ref": "m/p",
            "token": "1",
            "item_count": 1,
            "size_bytes": 100,
            "new_bytes": 100,
            "folders": FOLDERS,
            "errors": {"300": "mail.NO_SUCH_BLOB"},
            "added": {"257": _item("a", "x")},
        }
        assert agent.post(f"/jobs/{job['job_id']}/complete", partial).status_code == 204
        with Session(engine) as s:
            notes = s.scalars(select(Notification).order_by(Notification.id)).all()
            mine = [n for n in notes if email in n.subject]
            assert [n.event for n in mine] == ["job_failed", "backup_partial"]
            assert "no such account" in mine[0].body
            assert mine[0].recipients == ["ops@b.c"]
    finally:
        with Session(engine) as s, s.begin():
            s.query(AppSetting).delete()


def test_inventory_storage_report_reaches_the_dashboard(
    api: TestClient, admin: dict[str, str], agent: AgentHandle
) -> None:
    report = {
        "path": "/var/lib/carborewind/nas/repository",
        "kind": "network",
        "fstype": "cifs",
        "source": "//nas/backups",
        "total_bytes": 4_000,
        "free_bytes": 1_000,
    }
    r = agent.post("/inventory", {"accounts": [], "storage": report})
    assert r.status_code == 200, r.text
    storage = api.get("/api/dashboard").json()["storage"]
    mine = next(s for s in storage if s["path"] == report["path"])
    assert mine["kind"] == "network" and mine["free_bytes"] == 1_000
    assert mine["agent"].startswith("mx-") and mine["reported_at"]
    bad = {**report, "kind": "tape"}
    assert agent.post("/inventory", {"accounts": [], "storage": bad}).status_code == 422


def test_large_full_backup_completes(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    """A mailbox of 12 000 items: beyond PostgreSQL's 32 767 bind parameters per query."""
    _drain(agent)
    email = f"big@{uuid.uuid4().hex[:6]}.test"
    _inventory(agent, email)
    account_id = _account_id(engine, email)
    api.post("/api/backups", json={"account_id": str(account_id)}, headers=admin)
    claimed = agent.post("/jobs/claim").json()
    added = {
        str(1000 + n): {
            **_item("a", f"Message {n}\x00"),
            "blob": f"b1{n:062x}",
            "meta_blob": f"b2{n:062x}",
        }
        for n in range(12_000)
    }
    body = {
        "backup_type": "full",
        "manifest_ref": "m/1",
        "token": "1",
        "item_count": len(added),
        "size_bytes": 100 * len(added),
        "new_bytes": 100 * len(added),
        "folders": FOLDERS,
        "added": added,
    }
    checkpoint = {"done": {"1000": {"subject": "a\x00b"}}, "progress": {"bytes": 1}}
    beat = agent.post(f"/jobs/{claimed['job_id']}/heartbeat", {"checkpoint": checkpoint})
    assert beat.status_code == 204, beat.text
    r = agent.post(f"/jobs/{claimed['job_id']}/complete", body)
    assert r.status_code == 204, r.text
    assert api.get(f"/api/jobs/{claimed['job_id']}").json()["status"] == "succeeded"


def test_one_backup_of_a_mailbox_at_a_time(
    api: TestClient, admin: dict[str, str], agent: AgentHandle, engine: Engine
) -> None:
    _drain(agent)
    email = f"once@{uuid.uuid4().hex[:6]}.test"
    _inventory(agent, email)
    account_id = str(_account_id(engine, email))
    first = api.post("/api/backups", json={"account_id": account_id}, headers=admin)
    assert first.status_code == 202
    again = api.post("/api/backups", json={"account_id": account_id}, headers=admin)
    assert again.status_code == 409
    assert "already" in again.json()["detail"]
    claimed = agent.post("/jobs/claim").json()  # still refused while it runs
    assert (
        api.post("/api/backups", json={"account_id": account_id}, headers=admin).status_code == 409
    )
    bulk = api.post("/api/backups/bulk", json={"account_ids": [account_id]}, headers=admin)
    assert bulk.json()["skipped_busy"] == 1
    agent.post(f"/jobs/{claimed['job_id']}/fail", {"error": "x", "retryable": False})
    assert (
        api.post("/api/backups", json={"account_id": account_id}, headers=admin).status_code == 202
    )


def test_agent_package_update_offered_when_asked(
    api: TestClient,
    admin: dict[str, str],
    agent: AgentHandle,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The signed package of the server is offered to an agent asked from the page (or to
    every agent with the automatic mode), downloaded over mTLS, and the outcome shown."""
    import hashlib
    import json

    from carborewind_api import agent_update

    dist = tmp_path / "agent-dist"
    dist.mkdir()
    monkeypatch.setattr(agent_update, "AGENT_DEB_DIR", dist)
    api.put("/api/agents/update", json={"auto": False}, headers=admin)
    # Nothing published yet: nothing offered, the request is refused.
    assert (
        agent.api.get(
            "/api/agent/upgrade", params={"version": "0.1"}, headers=agent.headers
        ).status_code
        == 204
    )
    assert api.post(f"/api/agents/{agent.id}/upgrade", headers=admin).status_code == 409

    data = b"!<arch>\nnew agent"
    name = "carborewind-agent_0.2~dev1+abc_amd64.deb"
    (dist / name).write_bytes(data)
    manifest = {
        "file": name,
        "version": "0.2~dev1+abc",
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
        "signature": "c2lnbmF0dXJl",
    }
    (dist / "agent-update.json").write_text(json.dumps(manifest))
    view = api.get("/api/agents/update", headers=admin).json()
    assert view["published"] == {"version": "0.2~dev1+abc", "size": len(data)}
    mine = next(a for a in view["agents"] if a["id"] == agent.id)
    # Not asked, not automatic: nothing offered (the agent's version is noted).
    assert (
        agent.api.get(
            "/api/agent/upgrade", params={"version": "0.1~old"}, headers=agent.headers
        ).status_code
        == 204
    )
    view = api.get("/api/agents/update", headers=admin).json()
    mine = next(a for a in view["agents"] if a["id"] == agent.id)
    assert mine["version"] == "0.1~old" and mine["requested"] is False
    # The dashboard shows each agent's version against the package offered.
    board = api.get("/api/dashboard", headers=admin).json()
    assert board["agent_package"] == "0.2~dev1+abc"
    row = next(v for v in board["agent_versions"] if v["version"] == "0.1~old")
    assert row["up_to_date"] is False and row["release"] == "0.1~old"
    assert board["server_version"]["version"]

    r = api.post(f"/api/agents/{agent.id}/upgrade", headers=admin)
    assert r.status_code == 200
    assert next(a for a in r.json()["agents"] if a["id"] == agent.id)["requested"] is True
    offer = agent.api.get(
        "/api/agent/upgrade", params={"version": "0.1~old"}, headers=agent.headers
    ).json()
    assert offer == {k: manifest[k] for k in ("version", "sha256", "size", "signature")}
    got = agent.api.get("/api/agent/upgrade/package", headers=agent.headers)
    assert got.status_code == 200 and got.content == data
    # Without a client certificate: refused.
    assert api.get("/api/agent/upgrade/package").status_code == 401

    assert agent.post("/upgrade-status", {"version": "0.2~dev1+abc", "ok": True}).status_code == 204
    # Once the agent runs the new version, the request is done.
    assert (
        agent.api.get(
            "/api/agent/upgrade", params={"version": "0.2~dev1+abc"}, headers=agent.headers
        ).status_code
        == 204
    )
    view = api.get("/api/agents/update", headers=admin).json()
    mine = next(a for a in view["agents"] if a["id"] == agent.id)
    assert mine["requested"] is False and mine["last"]["ok"] is True

    # Automatic mode: offered to an agent on another version without asking.
    assert api.put("/api/agents/update", json={"auto": True}, headers=admin).json()["auto"]
    assert (
        agent.api.get(
            "/api/agent/upgrade", params={"version": "0.1~old"}, headers=agent.headers
        ).status_code
        == 200
    )
    api.put("/api/agents/update", json={"auto": False}, headers=admin)
    # A manifest that does not match its file is ignored.
    (dist / name).write_bytes(data + b"x")
    assert api.get("/api/agents/update", headers=admin).json()["published"] is None
