"""HTTPS certificate of the server: probe of the served certificate, acme service script."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import socket
import ssl
import subprocess
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from carborewind_api import server_cert
from carborewind_api.config import Settings

ACME_SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "certbot" / "acme.py"


def make_cert(tmp_path: Path, name: str, days: int) -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, "R11"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Let's Encrypt"),
        ]
    )
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=days))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    crt, pem = tmp_path / f"{name}.crt", tmp_path / f"{name}.key"
    crt.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    pem.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return crt, pem


@pytest.fixture
def tls_server(tmp_path: Path) -> Iterator[tuple[int, Path]]:
    """A TLS server presenting a 10-day certificate for carborewind.test."""
    crt, key = make_cert(tmp_path, "carborewind.test", 10)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(crt, key)
    listener = socket.create_server(("127.0.0.1", 0))
    listener.settimeout(0.2)
    stop = threading.Event()

    def serve() -> None:
        while not stop.is_set():
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            try:
                with context.wrap_socket(conn, server_side=True):
                    pass
            except (OSError, ssl.SSLError):
                pass

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield listener.getsockname()[1], crt
    stop.set()
    thread.join(2)
    listener.close()


def settings_for(
    port: int, acme_dir: Path, mode: str = "cloudflare", public: str | None = None
) -> Settings:
    return Settings(  # type: ignore[call-arg]
        environment="test",
        tls_mode=mode,
        tls_probe_host="127.0.0.1",
        tls_probe_port=port,
        SERVER_NAME="carborewind.test",
        acme_dir=acme_dir,
        public_name=public,
    )


def test_check_reads_the_served_certificate_and_the_renewals(
    tls_server: tuple[int, Path], tmp_path: Path
) -> None:
    port, _ = tls_server
    acme = tmp_path / "acme"
    (acme / "requests").mkdir(parents=True)
    attempt = {"id": "a" * 32, "at": "2026-12-13T10:00:00+00:00", "ok": False, "renewed": False}
    (acme / "status.json").write_text(
        json.dumps(
            {
                "last_attempt": {**attempt, "error": "certbot exited with 1", "output": "x" * 4000},
                "last_success": "2026-11-01T10:00:00+00:00",
                "next_check": "2026-12-13T22:00:00+00:00",
            }
        )
    )
    view = asyncio.run(server_cert.check(settings_for(port, acme)))
    [entry] = view["certificates"]
    cert = entry["certificate"]
    assert entry["error"] is None and view["mode"] == "cloudflare"
    assert (entry["role"], entry["name"], entry["kind"]) == (
        "server",
        "carborewind.test",
        "cloudflare",
    )
    assert cert["names"] == ["carborewind.test"] and cert["issuer_org"] == "Let's Encrypt"
    assert 9 < cert["days_left"] <= 10
    assert view["acme"]["last_attempt"]["error"] == "certbot exited with 1"
    assert len(view["acme"]["output"]) == 1500
    assert server_cert.severity(view) == "warning"  # 10 days left, and the last attempt failed
    assert view["renew_pending"] is None
    asked = server_cert.request_renewal(acme, "admin", True, datetime.now(UTC))
    assert server_cert.pending_request(acme) == asked


def test_public_name_has_its_own_certificate(tls_server: tuple[int, Path], tmp_path: Path) -> None:
    """Let's Encrypt for the public name (Cloudflare zone): the only one supervised, the
    server name (local CA of the agents) is left out."""
    port, _ = tls_server
    settings = settings_for(port, tmp_path, public="carborewind.example-dz.com")
    view = asyncio.run(server_cert.check(settings))
    roles = [(e["role"], e["name"], e["kind"], e["alert_days"]) for e in view["certificates"]]
    assert roles == [("public", "carborewind.example-dz.com", "cloudflare", 21)]
    assert server_cert.soonest_expiry(view) is not None
    same = settings_for(port, tmp_path, public="carborewind.test")
    assert [e["role"] for e in asyncio.run(server_cert.check(same))["certificates"]] == ["server"]


def test_check_without_proxy_and_outside_cloudflare(tmp_path: Path) -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # closed again: nothing listens there
    view = asyncio.run(server_cert.check(settings_for(port, tmp_path, mode="local_ca")))
    [entry] = view["certificates"]
    assert entry["certificate"] is None and entry["error"]
    assert view["acme"] == {
        "domain": None,
        "staging": False,
        "last_success": None,
        "next_check": None,
        "last_attempt": None,
        "output": None,
    }  # local CA: renewed by the acme service too, nothing reported yet
    assert entry["alert_days"] == 21
    custom = asyncio.run(server_cert.check(settings_for(port, tmp_path, mode="custom")))
    assert custom["acme"] is None and custom["certificates"][0]["alert_days"] == 30
    assert server_cert.severity(view) == "error"
    assert server_cert.tls_mode(settings_for(port, tmp_path, mode="bogus")) == "local_ca"


def test_agents_release_parsing() -> None:
    assert server_cert._release("1.1.0+202612131030.abc1234") == (1, 1, 0)
    assert server_cert._release("1.0.0") == (1, 0, 0)
    assert server_cert._release("0.1.0~dev5+abc") is None
    assert server_cert._release(None) is None


# ---------------------------------------------------------------- acme service script


@pytest.fixture
def acme() -> ModuleType:
    spec = importlib.util.spec_from_file_location("carborewind_acme_script", ACME_SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_certbot_arguments_are_validated(acme: ModuleType) -> None:
    args = acme.certbot_args("carborewind.lnhc.dz", "admin@lnhc.dz", False, False)
    assert args[:2] == ["certbot", "certonly"]
    assert "--dns-cloudflare" in args and "--keep-until-expiring" in args
    assert args[args.index("-d") + 1] == "carborewind.lnhc.dz"
    assert args[args.index("--email") + 1] == "admin@lnhc.dz"
    anonymous = acme.certbot_args("carborewind.lnhc.dz", "", True, True)
    assert "--register-unsafely-without-email" in anonymous
    assert "--staging" in anonymous and "--force-renewal" in anonymous
    with pytest.raises(ValueError):
        acme.certbot_args("x; reboot", "", False, False)
    with pytest.raises(ValueError):
        acme.certbot_args("carborewind.lnhc.dz", "a@b.c --dry-run", False, False)


def test_attempt_installs_the_certificate_and_records_it(
    acme: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live, tls, state = tmp_path / "live" / "carborewind.test", tmp_path / "tls", tmp_path / "acme"
    for d in (live, tls, state):
        d.mkdir(parents=True)
    crt, key = make_cert(tmp_path, "carborewind.test", 90)
    monkeypatch.setattr(acme, "LIVE_ROOT", live.parent)
    monkeypatch.setattr(acme, "TLS", tls)
    monkeypatch.setattr(acme, "STATUS", state / "status.json")
    monkeypatch.setenv("TLS_MODE", "cloudflare")
    monkeypatch.setenv("SERVER_NAME", "carborewind.test")
    monkeypatch.setenv("ACME_EMAIL", "")
    calls: list[list[str]] = []

    def certbot(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        (live / "fullchain.pem").write_bytes(crt.read_bytes())
        (live / "privkey.pem").write_bytes(key.read_bytes())
        return subprocess.CompletedProcess(args, 0, "ok", "")

    assert acme.attempt(run=certbot) is True
    assert (tls / "server.crt").read_bytes() == crt.read_bytes()
    assert (tls / "server.key").stat().st_mode & 0o777 == 0o600
    status = json.loads((state / "status.json").read_text())
    assert status["last_attempt"]["renewed"] is True and status["last_success"]
    # Same certificate again: nothing to install.
    assert acme.attempt(run=certbot) is True
    status = json.loads((state / "status.json").read_text())
    assert status["last_attempt"]["ok"] is True and status["last_attempt"]["renewed"] is False

    def failing(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, 1, "", "Error: Cloudflare 403 Invalid token")

    assert acme.attempt(force=True, reason="manual", run=failing) is False
    status = json.loads((state / "status.json").read_text())
    assert status["last_attempt"]["error"] == "certbot exited with 1"
    assert "Invalid token" in status["last_attempt"]["output"]
    assert status["last_success"]  # the previous success is kept
    assert len(calls) == 2


def test_renewal_request_is_taken_once(acme: ModuleType, tmp_path: Path) -> None:
    path = tmp_path / "renew.json"
    assert acme.take_request(path) is None
    path.write_text(json.dumps({"force": True}))
    assert acme.take_request(path) == {"force": True}
    assert not path.exists()


def test_public_name_certificate_goes_to_public_files(
    acme: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = tmp_path / "live" / "carborewind.example-dz.com"
    tls = tmp_path / "tls"
    for d in (live, tls):
        d.mkdir(parents=True)
    crt, key = make_cert(tmp_path, "carborewind.example-dz.com", 90)
    monkeypatch.setattr(acme, "LIVE_ROOT", live.parent)
    monkeypatch.setattr(acme, "TLS", tls)
    monkeypatch.setattr(acme, "STATUS", tmp_path / "status.json")
    monkeypatch.setenv("TLS_MODE", "cloudflare")
    monkeypatch.setenv("SERVER_NAME", "carborewind.lnhc.dz")
    monkeypatch.setenv("ACME_DOMAIN", "carborewind.example-dz.com")
    seen: list[list[str]] = []

    def certbot(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        seen.append(args)
        (live / "fullchain.pem").write_bytes(crt.read_bytes())
        (live / "privkey.pem").write_bytes(key.read_bytes())
        return subprocess.CompletedProcess(args, 0, "ok", "")

    assert acme.attempt(run=certbot) is True
    [args] = seen
    assert args[args.index("-d") + 1] == "carborewind.example-dz.com"
    assert args[args.index("--cert-name") + 1] == "carborewind.example-dz.com"
    assert (tls / "public.crt").read_bytes() == crt.read_bytes()
    assert not (tls / "server.crt").exists()  # the agents' certificate is left alone
    status = json.loads((tmp_path / "status.json").read_text())
    assert status["domain"] == "carborewind.example-dz.com" and status["target"] == "public"


def test_local_ca_certificate_is_renewed_near_its_expiry(
    acme: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Local CA mode: issued again 30 days before expiry, or when forced (interface)."""
    tls = tmp_path / "tls"
    tls.mkdir()
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CarboRewind local CA")])
    now = datetime.now(UTC)
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(1)
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    (tls / "local-ca.crt").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (tls / "local-ca.key").write_bytes(
        ca_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    old_crt, old_key = make_cert(tmp_path, "carborewind.test", 10)  # 10 days left
    (tls / "server.crt").write_bytes(old_crt.read_bytes())
    (tls / "server.key").write_bytes(old_key.read_bytes())
    monkeypatch.setattr(acme, "TLS", tls)
    monkeypatch.setattr(acme, "STATUS", tmp_path / "status.json")
    monkeypatch.setenv("TLS_MODE", "local_ca")
    monkeypatch.setenv("SERVER_NAME", "carborewind.test")
    monkeypatch.delenv("ACME_DOMAIN", raising=False)

    def no_certbot(*_: Any, **__: Any) -> Any:
        raise AssertionError("certbot is not used with the local CA")

    assert acme.attempt(run=no_certbot) is True
    chain = (tls / "server.crt").read_bytes()
    leaf = x509.load_pem_x509_certificate(chain)
    assert leaf.issuer == ca_name
    assert leaf.not_valid_after_utc - now > timedelta(days=800)
    assert leaf.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value.get_values_for_type(x509.DNSName) == ["carborewind.test"]
    leaf.verify_directly_issued_by(ca)
    key = serialization.load_pem_private_key((tls / "server.key").read_bytes(), None)
    assert key.public_key() == leaf.public_key()
    assert (tls / "server.key").stat().st_mode & 0o777 == 0o600
    assert (tls / "public.crt").read_bytes() == chain  # placeholder public name
    status = json.loads((tmp_path / "status.json").read_text())
    assert status["mode"] == "local_ca" and status["last_attempt"]["renewed"] is True
    # Far from expiry now: nothing to do, unless forced from the interface.
    assert acme.attempt(run=no_certbot) is True
    assert (tls / "server.crt").read_bytes() == chain
    assert acme.attempt(force=True, reason="manual", run=no_certbot) is True
    assert (tls / "server.crt").read_bytes() != chain
    # Without the CA files: a failure with an explanation.
    (tls / "local-ca.key").unlink()
    assert acme.attempt(force=True, run=no_certbot) is False
    status = json.loads((tmp_path / "status.json").read_text())
    assert "local certificate authority" in status["last_attempt"]["error"]
    # A given certificate: never touched.
    monkeypatch.setenv("TLS_MODE", "custom")
    assert acme.attempt(force=True, run=no_certbot) is False


def test_carbonio_certificate_from_the_agent_report() -> None:
    from carborewind_api.db.models import Agent

    agent = Agent(name="mx1-mail", hostname="mx1.example.dz", role="primary")
    assert server_cert._carbonio_entry(agent) is None  # nothing reported yet
    agent.services = {
        "certificate": {
            "name": "mail.example-dz.com",
            "alert_days": 30,
            "days_left": 12.5,
            "checked_at": "2026-12-14T06:00:00+00:00",
            "renew_enabled": True,
            "certificates": [
                {"service": "smtp", "port": 25, "name": "x", "error": "timeout"},
                {
                    "service": "https",
                    "port": 443,
                    "name": "mail.example-dz.com",
                    "issuer": "R11",
                    "not_after": "2026-12-27T00:00:00+00:00",
                    "self_signed": False,
                },
            ],
            "last_result": {"at": "2026-12-14T05:00:00+00:00", "ok": True, "output": "long"},
        }
    }
    entry = server_cert._carbonio_entry(agent)
    assert entry is not None
    assert (entry["name"], entry["issuer"], entry["not_after"]) == (
        "mail.example-dz.com",
        "R11",
        "2026-12-27T00:00:00+00:00",
    )
    assert entry["last_result"] == {
        "at": "2026-12-14T05:00:00+00:00",
        "ok": True,
        "renewed": None,
        "dry_run": None,
        "error": None,
    }
    assert server_cert.carbonio_severity([entry]) == "warning"  # 12 days, alert at 30
    assert server_cert.carbonio_severity([{**entry, "days_left": 80}]) == "ok"
    assert server_cert.carbonio_severity([{**entry, "days_left": None}]) == "error"
    assert server_cert.carbonio_severity([]) == "ok"


def test_failure_hint_tells_network_errors_from_token_errors() -> None:
    dns = (
        "certbot exited with 1 An unexpected error occurred: requests.exceptions.ConnectionError: "
        "HTTPSConnectionPool(host='acme-v02.api.letsencrypt.org', port=443): Max retries "
        'exceeded (Caused by NameResolutionError("Failed to resolve '
        "'acme-v02.api.letsencrypt.org' ([Errno -3] Try again)\"))"
    )
    assert server_cert.failure_hint("cloudflare", dns) == "renew_failed_network"
    token = "certbot exited with 1\nError determining zone_id: 9109 Invalid access token"
    assert server_cert.failure_hint("cloudflare", token) == "renew_failed_cloudflare"
    assert server_cert.failure_hint("local_ca", "openssl failed") == "renew_failed_local_ca"
