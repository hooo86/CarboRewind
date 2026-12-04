"""Which deferred messages wait for an unreachable destination (automatic retry)."""

from __future__ import annotations

from carborewind_api.queue_retry import domains, groups, target, unreachable


def test_unreachable_reasons() -> None:
    for reason in (
        "connect to mx.example.com[203.0.113.5]:25: Connection timed out",
        "connect to mx.example.com[203.0.113.5]:25: Connection refused",
        "delivery temporarily suspended: connect to mx.example.com[203.0.113.5]:25: "
        "No route to host",
        "Host or domain name not found. Name service error for name=example.com type=MX: "
        "Host not found, try again",
        "lost connection with mx.example.com[203.0.113.5] while receiving the initial server "
        "greeting",
        "conversation with mx.example.com[203.0.113.5] timed out while receiving the initial "
        "server greeting",
    ):
        assert unreachable(reason), reason
    for reason in (
        "host mx.example.com[203.0.113.5] said: 452 4.2.2 Mailbox full (in reply to RCPT TO)",
        "host mx.example.com[203.0.113.5] said: 450 4.7.1 Greylisted, try again later",
        "mail transport unavailable",
        "",
    ):
        assert not unreachable(reason), reason


def test_target_and_domains() -> None:
    assert target("connect to MX.Example.com[203.0.113.5]:25: Connection timed out") == {
        "host": "mx.example.com",
        "ip": "203.0.113.5",
        "port": 25,
    }
    assert target("connect to smtp.relay.test[2001:db8::1]:587: Connection refused") == {
        "host": "smtp.relay.test",
        "ip": "2001:db8::1",
        "port": 587,
    }
    assert target("lost connection with mx.example.com[198.51.100.7] while ...")["port"] == 25
    assert target("connect to x[999.1.1.1]:25: refused") == {}
    assert target("Name service error for name=example.com type=MX") == {}
    assert domains("a@Example.COM, b@example.com,<c@other.test>; bad@x; nobody") == [
        "example.com",
        "other.test",
    ]
    assert domains("x@exa$mple.com") == []


def test_groups_by_server_and_domain() -> None:
    timeout = "connect to mx.example.com[203.0.113.5]:25: Connection timed out"
    out = groups(
        [
            {
                "server": "mail.lnhc.dz",
                "queue": "deferred",
                "items": [
                    {"id": "A1B2C3", "to": "a@example.com,b@other.test", "reason": timeout},
                    {"id": "D4E5F6", "to": "c@example.com", "reason": timeout},
                    {"id": "G7H8I9", "to": "d@full.test", "reason": "said: 452 Mailbox full"},
                ],
            },
            {"server": "mail.lnhc.dz", "queue": "hold", "items": [{"id": "Z", "to": "e@h.test"}]},
        ]
    )
    assert sorted(out) == ["mail.lnhc.dz|example.com", "mail.lnhc.dz|other.test"]
    assert out["mail.lnhc.dz|example.com"]["ids"] == ["A1B2C3", "D4E5F6"]
    assert out["mail.lnhc.dz|example.com"]["target"]["ip"] == "203.0.113.5"
    assert groups(None) == {}
