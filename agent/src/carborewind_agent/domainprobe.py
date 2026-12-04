"""Is the destination of deferred mail reachable again? (automatic retry)

The server asks, in the answer to a services report, to probe the destinations whose mail
waits in the deferred queue because they could not be reached. For each one it gives the
domain and, when Postfix's reason named it, the address Postfix could not reach
(``connect to mx.example.com[203.0.113.5]:25``). The agent then:

* connects to that address and port, or else to the domain's MX hosts (DNS query written
  here, standard library only), or to the domain itself when it has no MX (RFC 5321);
* waits for the SMTP greeting: ``220`` means the server is back, then says ``QUIT``.

Nothing is sent but ``QUIT``; no shell, no external command. The domain and address are
checked (name syntax, :mod:`ipaddress`) before use. The results go back with the next
report, and the server asks to requeue the messages of the destinations that answered.
"""

from __future__ import annotations

import contextlib
import ipaddress
import re
import secrets
import socket
import ssl
import struct
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

TIMEOUT = 8.0  # seconds per connection
DNS_TIMEOUT = 3.0
DNS_PORT = 53
MAX_PROBES = 20
MAX_HOSTS = 2  # MX hosts tried per domain
WORKERS = 8
RESOLV_CONF = Path("/etc/resolv.conf")
DOMAIN = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}")
MX = 15


class DnsError(Exception):
    pass


def nameservers(conf: Path = RESOLV_CONF) -> list[str]:
    out: list[str] = []
    try:
        lines = conf.read_text().splitlines()
    except OSError:
        lines = []
    for line in lines:
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "nameserver":
            try:
                out.append(str(ipaddress.ip_address(parts[1].split("%")[0])))
            except ValueError:
                continue
    return out[:3] or ["127.0.0.53"]


def _query(domain: str, ident: int) -> bytes:
    labels = b"".join(bytes([len(p)]) + p.encode() for p in domain.split("."))
    return (
        struct.pack(">HHHHHH", ident, 0x0100, 1, 0, 0, 0)
        + labels
        + b"\0"
        + struct.pack(">HH", MX, 1)
    )


def _name(data: bytes, offset: int) -> tuple[str, int]:
    """A (possibly compressed) domain name at ``offset``: (name, offset after it)."""
    labels: list[str] = []
    end = None
    for _ in range(64):  # bounded: no pointer loop
        length = data[offset]
        if length == 0:
            offset += 1
            break
        if length & 0xC0 == 0xC0:
            if end is None:
                end = offset + 2
            offset = ((length & 0x3F) << 8) | data[offset + 1]
            continue
        labels.append(data[offset + 1 : offset + 1 + length].decode("ascii", "replace"))
        offset += 1 + length
    else:
        raise DnsError("malformed name")
    return ".".join(labels).lower(), end if end is not None else offset


def parse_mx(data: bytes, ident: int) -> list[str]:
    """MX hosts of a DNS answer, best preference first. :class:`DnsError` if the domain
    does not exist or the answer is not usable."""
    try:
        rid, flags, qd, an, _ns, _ar = struct.unpack(">HHHHHH", data[:12])
        if rid != ident or not flags & 0x8000:
            raise DnsError("unexpected DNS answer")
        rcode = flags & 0x000F
        if rcode == 3:
            raise DnsError("domain not found (NXDOMAIN)")
        if rcode != 0:
            raise DnsError(f"DNS error (rcode {rcode})")
        offset = 12
        for _ in range(qd):
            _, offset = _name(data, offset)
            offset += 4
        found: list[tuple[int, str]] = []
        for _ in range(an):
            _, offset = _name(data, offset)
            rtype, _cls, _ttl, length = struct.unpack(">HHIH", data[offset : offset + 10])
            offset += 10
            if rtype == MX:
                pref = struct.unpack(">H", data[offset : offset + 2])[0]
                host, _ = _name(data, offset + 2)
                found.append((pref, host))
            offset += length
    except (IndexError, struct.error) as exc:
        raise DnsError("malformed DNS answer") from exc
    return [h for _, h in sorted(found) if h]


def resolve_mx(domain: str, servers: list[str] | None = None) -> list[str]:
    """The domain's MX hosts (empty: no MX, mail goes to the domain itself)."""
    last: Exception = DnsError("no name server")
    for server in servers or nameservers():
        ident = secrets.randbelow(65536)
        family = socket.AF_INET6 if ":" in server else socket.AF_INET
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as sock:
                sock.settimeout(DNS_TIMEOUT)
                sock.sendto(_query(domain, ident), (server, DNS_PORT))
                data, _ = sock.recvfrom(4096)
            return parse_mx(data, ident)
        except DnsError as exc:
            if "NXDOMAIN" in str(exc):
                raise
            last = exc
        except OSError as exc:
            last = exc
    raise DnsError(f"DNS: {last}")


def greeting(host: str, port: int, timeout: float = TIMEOUT) -> str:
    """Connect and read the SMTP greeting (first line); says QUIT."""
    with socket.create_connection((host, port), timeout=timeout) as raw:
        sock: socket.socket = raw
        if port == 465:  # implicit TLS: only reachability matters, nothing sensitive is sent
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            sock = ctx.wrap_socket(raw, server_hostname=host)
        data = b""
        while b"\n" not in data and len(data) < 1024:
            chunk = sock.recv(512)
            if not chunk:
                break
            data += chunk
        with contextlib.suppress(OSError):
            sock.sendall(b"QUIT\r\n")
    return data.decode("utf-8", "replace").splitlines()[0].strip() if data else ""


def probe(
    request: dict[str, Any], resolve: Any = resolve_mx, connect: Any = greeting
) -> dict[str, Any]:
    """Probe one destination asked by the server."""
    key = str(request.get("key") or "")[:600]
    domain = str(request.get("domain") or "").lower().rstrip(".")
    out: dict[str, Any] = {"key": key, "domain": domain, "ok": False, "detail": ""}
    out["at"] = datetime.now(UTC).isoformat()
    if not DOMAIN.fullmatch(domain):
        out["detail"] = "invalid domain"
        return out
    targets: list[tuple[str, int]] = []
    if request.get("ip"):
        try:
            ip = str(ipaddress.ip_address(str(request["ip"])))
            port = int(request.get("port") or 25)
        except (TypeError, ValueError):
            out["detail"] = "invalid address"
            return out
        if not 1 <= port <= 65535:
            out["detail"] = "invalid port"
            return out
        targets.append((ip, port))
    else:
        try:
            hosts = [h for h in resolve(domain) if DOMAIN.fullmatch(h)] or [domain]
        except (DnsError, OSError) as exc:
            out["detail"] = str(exc)[:300]
            return out
        targets = [(h, 25) for h in hosts[:MAX_HOSTS]]
    errors: list[str] = []
    for host, port in targets:
        try:
            line = connect(host, port)
        except (OSError, ssl.SSLError) as exc:
            errors.append(f"{host}:{port}: {exc}")
            continue
        if line.startswith("220"):
            out["ok"] = True
            out["detail"] = f"{host}:{port}: {line}"[:300]
            return out
        errors.append(f"{host}:{port}: {line or 'no greeting'}")
    out["detail"] = "; ".join(errors)[:300]
    return out


def probe_all(requests: list[Any]) -> list[dict[str, Any]]:
    wanted = [r for r in requests if isinstance(r, dict) and r.get("key")][:MAX_PROBES]
    if not wanted:
        return []
    with ThreadPoolExecutor(max_workers=min(WORKERS, len(wanted))) as pool:
        return list(pool.map(probe, wanted))
