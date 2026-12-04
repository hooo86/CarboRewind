"""Probing the destination of deferred mail (automatic retry)."""

from __future__ import annotations

import socket
import struct
import threading
from pathlib import Path

import pytest

from carborewind_agent import domainprobe as dp


def _answer(ident: int, rcode: int = 0, mx: list[tuple[int, str]] | None = None) -> bytes:
    question = dp._query("example.com", ident)[12:]
    head = struct.pack(">HHHHHH", ident, 0x8180 | rcode, 1, len(mx or []), 0, 0)
    body = b""
    for pref, host in mx or []:
        name = b"".join(bytes([len(p)]) + p.encode() for p in host.split(".")) + b"\0"
        rdata = struct.pack(">H", pref) + name
        body += b"\xc0\x0c" + struct.pack(">HHIH", 15, 1, 300, len(rdata)) + rdata
    return head + question + body


def test_parse_mx() -> None:
    data = _answer(7, mx=[(20, "mx2.example.com"), (10, "mx1.example.com")])
    assert dp.parse_mx(data, 7) == ["mx1.example.com", "mx2.example.com"]
    assert dp.parse_mx(_answer(7), 7) == []
    with pytest.raises(dp.DnsError, match="NXDOMAIN"):
        dp.parse_mx(_answer(7, rcode=3), 7)
    with pytest.raises(dp.DnsError):
        dp.parse_mx(_answer(8), 7)  # not our query
    with pytest.raises(dp.DnsError):
        dp.parse_mx(data[:20], 7)  # truncated
    loop = struct.pack(">HHHHHH", 7, 0x8180, 1, 0, 0, 0) + b"\xc0\x0c"
    with pytest.raises(dp.DnsError):
        dp.parse_mx(loop, 7)  # compression pointer to itself


def test_nameservers(tmp_path: Path) -> None:
    conf = tmp_path / "resolv.conf"
    conf.write_text("# x\nnameserver 10.0.0.2\nnameserver bad\nnameserver fe80::1%eth0\n")
    assert dp.nameservers(conf) == ["10.0.0.2", "fe80::1"]
    assert dp.nameservers(tmp_path / "none") == ["127.0.0.53"]


def test_probe_uses_the_address_postfix_could_not_reach() -> None:
    seen: list[tuple[str, int]] = []

    def connect(host: str, port: int) -> str:
        seen.append((host, port))
        return "220 mx.example.com ESMTP"

    out = dp.probe(
        {"key": "k", "domain": "example.com", "ip": "203.0.113.5", "port": 25},
        resolve=lambda d: pytest.fail("no DNS needed"),
        connect=connect,
    )
    assert out["ok"] and seen == [("203.0.113.5", 25)] and out["key"] == "k"
    for bad in ({"ip": "1.2.3.4; rm"}, {"ip": "1.2.3.4", "port": 70000}, {"domain": "a b"}):
        assert not dp.probe({"key": "k", "domain": "example.com", **bad}, connect=connect)["ok"]


def test_probe_through_the_mx_hosts() -> None:
    def connect(host: str, port: int) -> str:
        if host == "mx1.example.com":
            raise TimeoutError("timed out")
        return "220 ready" if host == "mx2.example.com" else "554 go away"

    mx = ["mx1.example.com", "mx2.example.com", "mx3.example.com"]
    out = dp.probe({"key": "k", "domain": "example.com"}, resolve=lambda d: mx, connect=connect)
    assert out["ok"] and out["detail"].startswith("mx2.example.com:25: 220")
    out = dp.probe(
        {"key": "k", "domain": "example.com"}, resolve=lambda d: [], connect=lambda h, p: "421 busy"
    )
    assert not out["ok"] and "example.com:25: 421 busy" in out["detail"]  # no MX: the domain

    def nx(domain: str) -> list[str]:
        raise dp.DnsError("domain not found (NXDOMAIN)")

    assert "NXDOMAIN" in dp.probe({"key": "k", "domain": "example.com"}, resolve=nx)["detail"]


def test_greeting_reads_the_banner_and_quits() -> None:
    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]
    got: list[bytes] = []

    def serve() -> None:
        conn, _ = server.accept()
        with conn:
            conn.sendall(b"220 test ESMTP\r\n")
            got.append(conn.recv(64))

    thread = threading.Thread(target=serve)
    thread.start()
    try:
        assert dp.greeting("127.0.0.1", port, timeout=5) == "220 test ESMTP"
    finally:
        thread.join(5)
        server.close()
    assert got == [b"QUIT\r\n"]


def test_resolve_mx_over_udp() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]

    def serve() -> None:
        data, addr = sock.recvfrom(512)
        ident = struct.unpack(">H", data[:2])[0]
        sock.sendto(_answer(ident, mx=[(5, "mx.example.com")]), addr)

    thread = threading.Thread(target=serve)
    thread.start()
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(dp, "DNS_PORT", port)
            assert dp.resolve_mx("example.com", ["127.0.0.1"]) == ["mx.example.com"]
    finally:
        thread.join(5)
        sock.close()


def test_probe_all_skips_garbage() -> None:
    assert dp.probe_all([None, {"domain": "x.test"}, "x"]) == []
