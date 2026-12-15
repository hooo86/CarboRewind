"""Renewal of the HTTPS certificate of the CarboRewind server (``acme`` service).

Runs in the ``acme`` service (image certbot/dns-cloudflare, docker-compose.prod.yml), in the
mode install-server.sh set up (``TLS_MODE``):

    acme.py issue [--force]   one attempt (install-server.sh runs it once, synchronously)
    acme.py loop              forever: an attempt every 12 h, or when the interface asks

- ``local_ca``: the certificate of the server name is issued again by the local CA of the
  installation (tls/local-ca.*, the one the agents trust) when fewer than 30 days remain;
- ``cloudflare``: Let's Encrypt, DNS-01 challenge through Cloudflare (below);
- ``custom`` (``--tls-cert``): nothing to renew automatically.

certbot keeps the certificate until 30 days before its expiry (``--keep-until-expiring``),
then renews it. The domain is ``ACME_DOMAIN`` (the public name in the Cloudflare zone, e.g.
carborewind.example-dz.com) or else ``SERVER_NAME``. A new certificate is copied into ``/tls``
(deploy/tls) as ``public.crt``/``public.key`` when the domain is a separate public name, nginx
choosing it by SNI while the server name keeps the local CA the agents trust, or else as
``server.crt``/``server.key``. nginx reloads it by itself (nginx/40-carborewind-tls-reload.sh).

The outcome of every attempt goes to ``/acme/status.json`` (read by the API: tableau de bord,
notifications); ``/acme/requests/renew.json`` (written by the API) asks for an attempt now.
certbot runs with a list of arguments: no shell, and the server name and the e-mail address
are validated before use.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

CREDENTIALS = Path("/secrets/cloudflare.ini")
# One certbot lineage per domain (named after it): changing the name starts a new one.
LIVE_ROOT = Path("/etc/letsencrypt/live")
TLS = Path("/tls")
STATE = Path("/acme")
STATUS = STATE / "status.json"
REQUEST = STATE / "requests" / "renew.json"
CHECK_EVERY = 12 * 3600
RENEW_BEFORE_DAYS = 30
LOCAL_CA_DAYS = 825
POLL = 30
PROPAGATION = 30
OUTPUT_TAIL = 3000

_NAME = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}$")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def tls_mode() -> str:
    mode = os.environ.get("TLS_MODE", "local_ca")
    return mode if mode in ("cloudflare", "local_ca", "custom") else "local_ca"


def certbot_args(server_name: str, email: str, staging: bool, force: bool) -> list[str]:
    """The certbot command line (validated values only)."""
    if not _NAME.fullmatch(server_name):
        raise ValueError(f"invalid server name {server_name!r}")
    args = [
        "certbot",
        "certonly",
        "--non-interactive",
        "--agree-tos",
        "--cert-name",
        server_name,
        "-d",
        server_name,
        "--dns-cloudflare",
        "--dns-cloudflare-credentials",
        str(CREDENTIALS),
        "--dns-cloudflare-propagation-seconds",
        str(PROPAGATION),
        "--key-type",
        "ecdsa",
    ]
    if email:
        if not _EMAIL.fullmatch(email):
            raise ValueError(f"invalid e-mail address {email!r}")
        args += ["--email", email, "--no-eff-email"]
    else:
        args.append("--register-unsafely-without-email")
    if staging:
        args.append("--staging")
    args.append("--force-renewal" if force else "--keep-until-expiring")
    return args


def domain() -> str:
    return os.environ.get("ACME_DOMAIN", "").strip() or os.environ.get("SERVER_NAME", "")


def target() -> str:
    """``public`` when the certificate is for a separate public name, else ``server``."""
    name = domain()
    return "server" if name == os.environ.get("SERVER_NAME", "") else "public"


def install(live: Path | None = None, tls: Path | None = None) -> bool:
    """Copy the certificate into ``tls`` when it differs; True when it changed. The key is
    written first: nginx reloads when ``server.crt`` changes, and both must then match."""
    live, tls = live or LIVE_ROOT / domain(), tls or TLS
    chain = (live / "fullchain.pem").read_bytes()
    key = (live / "privkey.pem").read_bytes()
    stem = target()
    crt_path, key_path = tls / f"{stem}.crt", tls / f"{stem}.key"
    try:
        if crt_path.read_bytes() == chain and key_path.read_bytes() == key:
            return False
    except OSError:
        pass
    _write(key_path, key, 0o600)
    _write(crt_path, chain, 0o644)
    return True


def _write(path: Path, data: bytes, mode: int) -> None:
    tmp = path.with_name(path.name + ".acme")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _load_cert(path: Path):  # type: ignore[no-untyped-def]
    from cryptography import x509

    return x509.load_pem_x509_certificate(path.read_bytes())


def not_after(path: Path) -> str | None:
    """Expiry of the (first) certificate of a PEM file, ISO; None when unreadable."""
    try:
        return _load_cert(path).not_valid_after_utc.isoformat(timespec="seconds")
    except (OSError, ValueError):
        return None


def days_left(path: Path) -> float | None:
    try:
        expiry = _load_cert(path).not_valid_after_utc
    except (OSError, ValueError):
        return None
    return (expiry - datetime.now(UTC)).total_seconds() / 86400


def issue_local_ca(server_name: str, tls: Path | None = None) -> None:
    """Issue the certificate of ``server_name`` with the local CA (as install-server.sh
    does: EC P-256, CA:FALSE, serverAuth, 825 days, chain = certificate + CA)."""
    from datetime import timedelta

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    if not _NAME.fullmatch(server_name):
        raise ValueError(f"invalid server name {server_name!r}")
    tls = tls or TLS
    try:
        ca_pem = (tls / "local-ca.crt").read_bytes()
        ca_key = serialization.load_pem_private_key((tls / "local-ca.key").read_bytes(), None)
    except FileNotFoundError as exc:
        raise ValueError(
            "no local certificate authority in tls/ (install-server.sh --local-ca)"
        ) from exc
    ca = x509.load_pem_x509_certificate(ca_pem)
    key = ec.generate_private_key(ec.SECP256R1())
    start = datetime.now(UTC) - timedelta(minutes=5)
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, server_name)]))
        .issuer_name(ca.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=LOCAL_CA_DAYS))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=True,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(server_name)]), critical=False)
        .sign(ca_key, hashes.SHA256())  # type: ignore[arg-type]
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    chain = cert.public_bytes(serialization.Encoding.PEM) + ca_pem
    # Key first: nginx reloads when the certificate changes. Without a public name, nginx
    # serves a copy of it for the placeholder public name too.
    for stem in ("server", "public"):
        _write(tls / f"{stem}.key", key_pem, 0o600)
        _write(tls / f"{stem}.crt", chain, 0o644)


def read_status(path: Path | None = None) -> dict[str, object]:
    path = path or STATUS
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_status(data: dict[str, object], path: Path | None = None) -> None:
    path = path or STATUS
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def _renew_cloudflare(force: bool, run) -> tuple[bool, str | None, str | None, Path]:  # type: ignore[no-untyped-def]
    name = domain()
    email = os.environ.get("ACME_EMAIL", "").strip()
    staging = os.environ.get("ACME_STAGING", "0") == "1"
    args = certbot_args(name, email, staging, force)
    proc = run(args, capture_output=True, text=True, timeout=900, check=False)
    cert = LIVE_ROOT / name / "fullchain.pem"
    if proc.returncode != 0:
        output = ((proc.stdout or "") + (proc.stderr or ""))[-OUTPUT_TAIL:]
        return False, f"certbot exited with {proc.returncode}", output, cert
    return install(), None, None, cert


def _renew_local_ca(force: bool) -> tuple[bool, str | None, str | None, Path]:
    cert = TLS / "server.crt"
    left = days_left(cert)
    if not force and left is not None and left > RENEW_BEFORE_DAYS:
        return False, None, None, cert
    issue_local_ca(os.environ.get("SERVER_NAME", ""))
    return True, None, None, cert


def attempt(force: bool = False, reason: str = "auto", run=subprocess.run) -> bool:
    """One renewal attempt in the current mode, and its outcome in status.json."""
    mode = tls_mode()
    started = now()
    result: dict[str, object] = {
        "id": uuid.uuid4().hex,
        "at": started,
        "reason": reason,
        "forced": force,
        "ok": False,
        "renewed": False,
        "error": None,
    }
    cert: Path | None = None
    try:
        if mode == "cloudflare":
            renewed, error, output, cert = _renew_cloudflare(force, run)
        elif mode == "local_ca":
            renewed, error, output, cert = _renew_local_ca(force)
        else:
            renewed, output = False, None
            error = "certificate given at installation (--tls-cert): renew it by hand"
        result.update(ok=error is None, renewed=renewed, error=error)
        if output:
            result["output"] = output
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        result["error"] = str(exc)
    status = read_status()
    status.update(
        {
            "mode": mode,
            "server_name": os.environ.get("SERVER_NAME", ""),
            "domain": domain() if mode == "cloudflare" else os.environ.get("SERVER_NAME", ""),
            "target": target() if mode == "cloudflare" else "server",
            "staging": mode == "cloudflare" and os.environ.get("ACME_STAGING", "0") == "1",
            "last_attempt": result,
            "next_check": datetime.fromtimestamp(time.time() + CHECK_EVERY, UTC).isoformat(
                timespec="seconds"
            ),
        }
    )
    if result["ok"]:
        status["last_success"] = started
        status["not_after"] = not_after(cert) if cert else None
    write_status(status)
    state = "renewed" if result["renewed"] else "ok" if result["ok"] else "FAILED"
    print(f"{started} renewal {mode} ({reason}): {state} {result['error'] or ''}", flush=True)
    if not result["ok"] and result.get("output"):
        print(result["output"], flush=True)
    return bool(result["ok"])


def take_request(path: Path | None = None) -> dict[str, object] | None:
    """The renewal asked from the interface, removed once read."""
    path = path or REQUEST
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        data = {}
    path.unlink(missing_ok=True)
    return data if isinstance(data, dict) else {}


def loop() -> None:
    (STATE / "requests").mkdir(parents=True, exist_ok=True)
    next_run = 0.0
    while True:
        request = take_request()
        if request is not None:
            attempt(force=bool(request.get("force")), reason="manual")
            next_run = time.time() + CHECK_EVERY
        elif time.time() >= next_run:
            if tls_mode() != "custom":  # a given certificate: nothing to do on its own
                attempt()
            next_run = time.time() + CHECK_EVERY
        time.sleep(POLL)


def main(argv: list[str]) -> int:
    if argv[:1] == ["loop"]:
        loop()
        return 0
    if argv[:1] == ["issue"]:
        return 0 if attempt(force="--force" in argv[1:], reason="install") else 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
