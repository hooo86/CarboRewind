"""Let's Encrypt certificate of the CarboRewind server, DNS-01 challenge through Cloudflare.

Runs in the ``acme`` service (image certbot/dns-cloudflare, docker-compose.prod.yml, profile
``cloudflare``), enabled by ``install-server.sh --cloudflare``:

    acme.py issue [--force]   one attempt (install-server.sh runs it once, synchronously)
    acme.py loop              forever: an attempt every 12 h, or when the interface asks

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
POLL = 30
PROPAGATION = 30
OUTPUT_TAIL = 3000

_NAME = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}$")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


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


def not_after(path: Path) -> str | None:
    """Expiry of the certificate (ISO), via openssl (present in the certbot image)."""
    try:
        out = subprocess.run(
            ["openssl", "x509", "-noout", "-enddate", "-in", str(path)],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    text = out.strip().removeprefix("notAfter=")
    try:
        return (
            datetime.strptime(text, "%b %d %H:%M:%S %Y GMT")
            .replace(tzinfo=UTC)
            .isoformat(timespec="seconds")
        )
    except ValueError:
        return None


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


def attempt(force: bool = False, reason: str = "auto", run=subprocess.run) -> bool:
    """One certbot run, its installation and its outcome in status.json."""
    server_name = domain()
    email = os.environ.get("ACME_EMAIL", "").strip()
    staging = os.environ.get("ACME_STAGING", "0") == "1"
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
    try:
        args = certbot_args(server_name, email, staging, force)
        proc = run(args, capture_output=True, text=True, timeout=900, check=False)
        output = ((proc.stdout or "") + (proc.stderr or ""))[-OUTPUT_TAIL:]
        if proc.returncode != 0:
            result["error"] = f"certbot exited with {proc.returncode}"
            result["output"] = output
        else:
            result["renewed"] = install()
            result["ok"] = True
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        result["error"] = str(exc)
    status = read_status()
    status.update(
        {
            "mode": "cloudflare",
            "server_name": os.environ.get("SERVER_NAME", ""),
            "domain": server_name,
            "target": target(),
            "staging": staging,
            "last_attempt": result,
            "next_check": datetime.fromtimestamp(time.time() + CHECK_EVERY, UTC).isoformat(
                timespec="seconds"
            ),
        }
    )
    if result["ok"]:
        status["last_success"] = started
        status["not_after"] = not_after(LIVE_ROOT / server_name / "fullchain.pem")
    write_status(status)
    state = "renewed" if result["renewed"] else "ok" if result["ok"] else "FAILED"
    print(f"{started} acme ({reason}): {state} {result['error'] or ''}", flush=True)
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
