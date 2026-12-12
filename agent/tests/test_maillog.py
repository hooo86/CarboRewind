"""Mail traffic statistics from Postfix/Amavis log lines, and the watcher thread."""

from __future__ import annotations

import json
import os
import threading
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest

from carborewind_agent.api_client import AgentApi
from carborewind_agent.carbonio import CarbonioClient
from carborewind_agent.carbonio.factory import build_client
from carborewind_agent.maillog import (
    Aggregator,
    LogReader,
    load_state,
    parse_time,
    save_state,
)
from carborewind_agent.mailwatch import MailMonitor

from .fake_carbonio import FakeCarbonio
from .test_carbonio_client import _settings

NOW = datetime(2026, 11, 19, 10, 30, tzinfo=UTC)
LOCAL = {
    "ana@lnhc.dz": "ana@lnhc.dz",
    "contact@lnhc.dz": "ana@lnhc.dz",  # alias
    "ben@lnhc.dz": "ben@lnhc.dz",
}


def sent(qid: str, sender: str, nrcpt: int, msgid: str, t: str = "Nov 19 10:12:01") -> list[str]:
    return [
        f"{t} mail postfix/submission/smtpd[11]: {qid}: client=pc[10.0.0.5], "
        f"sasl_method=PLAIN, sasl_username={sender}",
        f"{t} mail postfix/cleanup[12]: {qid}: message-id=<{msgid}>",
        f"{t} mail postfix/qmgr[13]: {qid}: from=<{sender}>, size=2048, nrcpt={nrcpt} "
        "(queue active)",
    ]


SPAM_IN = (
    "Nov 19 10:20:00 mail amavis[2001]: (02001-05) Blocked SPAM {DiscardedInbound,Quarantined}, "
    "[203.0.113.9]:51234 [203.0.113.9] <promo@spam.example> -> <ana@lnhc.dz>,<ben@lnhc.dz>, "
    "quarantine: spam-x, Queue-ID: AB12, Message-ID: <s1@spam.example>, Hits: 15.2, 312 ms"
)
SPAMMY_IN = (
    "2026-11-19T11:05:00.123+01:00 mail amavis[2002]: (02002-01) Passed SPAMMY "
    "{RelayedTaggedInbound}, [198.51.100.7]:4000 [198.51.100.7] <promo@spam.example> -> "
    "<contact@lnhc.dz>, Queue-ID: CD34, Hits: 5.5, size: 900, 120 ms"
)
SPAM_OUT = (
    "Nov 19 10:25:00 mail amavis[2003]: (02003-02) Blocked SPAM {DiscardedOutbound,Quarantined}, "
    "ORIGINATING LOCAL [10.0.0.5]:50000 [10.0.0.5] <ben@lnhc.dz> -> <x@gmail.com>, Hits: 20, 50 ms"
)
CLEAN = (
    "Nov 19 10:21:00 mail amavis[2004]: (02004-01) Passed CLEAN {RelayedInbound}, "
    "[192.0.2.1]:25 [192.0.2.1] <friend@ext.example> -> <ana@lnhc.dz>, Hits: -1, 80 ms"
)


def test_parse_time() -> None:
    algiers = timezone(timedelta(hours=1))
    assert parse_time("Nov 19 10:12:01 mail x", NOW, algiers) == datetime(
        2026, 11, 19, 9, 12, 1, tzinfo=UTC
    )
    january = datetime(2027, 1, 2, tzinfo=UTC)
    assert parse_time("Dec 31 23:00:00 mail x", january, UTC) == datetime(
        2026, 12, 31, 23, 0, tzinfo=UTC
    )
    assert parse_time("2026-11-19T11:05:00.123+01:00 mail x", NOW, UTC) == datetime(
        2026, 11, 19, 10, 5, 0, 123000, tzinfo=UTC
    )
    assert parse_time("2026-11-19T11:05:00Z mail", NOW, UTC) is not None
    for bad in ("garbage", "Foo 19 10:00:00 x", "Feb 30 10:00:00 x", "2026-13-40T99:00:00Z x"):
        assert parse_time(bad, NOW, UTC) is None


def test_counts_sent_mail_and_spam() -> None:
    agg = Aggregator(LOCAL, UTC)
    lines = [
        *sent("Q1", "ana@lnhc.dz", 3, "m1@lnhc.dz"),
        # The content filter re-injects the same message under a new queue id.
        "Nov 19 10:12:02 mail postfix/cleanup[12]: Q2: message-id=<m1@lnhc.dz>",
        "Nov 19 10:12:02 mail postfix/qmgr[13]: Q2: from=<ana@lnhc.dz>, size=2100, nrcpt=3 "
        "(queue active)",
        *sent("Q3", "Contact@lnhc.dz", 1, "m2@lnhc.dz"),  # alias, any case
        *sent("Q4", "outsider@ext.example", 50, "m3@ext"),  # inbound: not counted
        "Nov 19 10:13:00 mail postfix/qmgr[13]: Q5: from=<>, size=900, nrcpt=1 (queue active)",
        # qmgr without a cleanup line (log started mid-way): counted by queue id.
        "Nov 19 10:14:00 mail postfix/qmgr[13]: Q6: from=<ben@lnhc.dz>, size=10, nrcpt=40 "
        "(queue active)",
        *sent("Q7", "ana@lnhc.dz", 2, "m4@lnhc.dz", t="Nov 19 11:01:00"),
        SPAM_IN,
        SPAMMY_IN,
        SPAM_OUT,
        CLEAN,
        "Nov 19 10:30:00 mail postfix/smtpd[9]: connect from unknown[1.2.3.4]",
        "Nov 19 10:30:00 mail dovecot: imap-login: Login: user=<ana@lnhc.dz>",
        "garbage postfix/qmgr[13]: Q8: from=<ana@lnhc.dz>, size=1, nrcpt=1",
    ]
    for line in lines:
        agg.feed(line, NOW)
    ten = agg.buckets["2026-11-19T10:00:00+00:00"]
    eleven = agg.buckets["2026-11-19T11:00:00+00:00"]
    assert ten.sent == {"ana@lnhc.dz": [2, 4, 4096], "ben@lnhc.dz": [1, 40, 10]}
    assert eleven.sent == {"ana@lnhc.dz": [1, 2, 2048]}
    # The SPAMMY line (to the alias) is stamped 11:05+01:00, i.e. 10:05 UTC.
    assert ten.spam_in == {"ana@lnhc.dz": 2, "ben@lnhc.dz": 1}
    assert ten.spam_out == {"ben@lnhc.dz": 1}
    assert ten.spam_senders == {
        "promo@spam.example": {
            "count": 2,
            "ips": ["203.0.113.9", "198.51.100.7"],
            "rcpts": ["ana@lnhc.dz", "ben@lnhc.dz"],  # contact@ is an alias of ana
        }
    }
    assert eleven.spam_in == {}
    payload = agg.payload()
    assert [p["hour"] for p in payload] == sorted(agg.dirty)
    assert "seen" not in payload[0]
    agg.prune(NOW + timedelta(days=3))
    assert agg.buckets == {} and agg.payload() == []


def test_bounces_keep_their_recipient() -> None:
    agg = Aggregator(LOCAL, UTC)
    agg.feed(SPAM_IN.replace("<promo@spam.example>", "<>").replace(",<ben@lnhc.dz>", ""), NOW)
    entry = next(iter(agg.buckets.values())).spam_senders["<>"]
    assert entry["rcpts"] == ["ana@lnhc.dz"] and entry["count"] == 1


def test_spam_senders_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    from carborewind_agent import maillog

    monkeypatch.setattr(maillog, "MAX_SPAM_SENDERS", 2)
    agg = Aggregator(LOCAL, UTC)
    for i in range(4):
        agg.feed(SPAM_IN.replace("promo@", f"p{i}@").replace("203.0.113.9]:", f"10.0.0.{i}]:"))
    for _ in range(12):
        agg.feed(SPAM_IN.replace("[203.0.113.9]:51234", f"[10.1.1.{_}]:1"))
    bucket = next(iter(agg.buckets.values()))
    assert len(bucket.spam_senders) == 2
    agg2 = Aggregator(LOCAL, UTC)
    for i in range(12):
        agg2.feed(SPAM_IN.replace("[203.0.113.9]:51234", f"[10.1.1.{i}]:1"), NOW)
    entry = next(iter(agg2.buckets.values())).spam_senders["promo@spam.example"]
    assert entry["count"] == 12 and len(entry["ips"]) == 10


def test_reader_follows_appends_rotation_and_truncation(tmp_path: Path) -> None:
    log = tmp_path / "carbonio.log"
    log.write_text("old line 1\nold line 2\n")
    reader = LogReader(log)
    assert reader.read_new() == ["old line 1", "old line 2"]  # small file: read whole
    with open(log, "a") as fh:
        fh.write("new 1\npartial")
    assert reader.read_new() == ["new 1"]
    with open(log, "a") as fh:
        fh.write(" end\n")
    assert reader.read_new() == ["partial end"]
    # Rotation: the rest of the old file is read, then the new one from the start.
    with open(log, "a") as fh:
        fh.write("last of old\n")
    os.rename(log, tmp_path / "carbonio.log.1")
    log.write_text("first of new\n")
    assert reader.read_new() == ["last of old", "first of new"]
    log.write_text("")  # truncated in place
    log.write_text("again\n")
    reader.offset = 999
    assert reader.read_new() == ["again"]
    os.remove(log)
    assert reader.read_new() == []


def test_first_read_only_takes_the_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from carborewind_agent import maillog

    monkeypatch.setattr(maillog, "FIRST_READ", 20)
    log = tmp_path / "carbonio.log"
    log.write_text("a" * 50 + "\nline A\nline B\n")
    assert LogReader(log).read_new() == ["line A", "line B"]


def test_state_round_trip(tmp_path: Path) -> None:
    log = tmp_path / "carbonio.log"
    log.write_text("\n".join(sent("Q1", "ana@lnhc.dz", 2, "m1")) + "\n")
    reader, agg = LogReader(log), Aggregator(LOCAL, UTC)
    for line in reader.read_new():
        agg.feed(line, NOW)
    state = tmp_path / "state.json"
    save_state(state, reader, agg)
    assert oct(state.stat().st_mode)[-3:] == "600"
    reader2, agg2 = LogReader(log), Aggregator(LOCAL, UTC)
    load_state(state, reader2, agg2)
    assert reader2.offset == reader.offset and reader2.read_new() == []
    assert agg2.buckets["2026-11-19T10:00:00+00:00"].sent == {"ana@lnhc.dz": [1, 2, 2048]}
    assert agg2.dirty == agg.dirty
    load_state(tmp_path / "missing.json", LogReader(log), Aggregator())  # no crash


class FakeServer:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.actions: list[dict[str, Any]] = []
        self.down = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/api/agent")
        body = json.loads(request.content) if request.content else None
        self.calls.append((path, body))
        if self.down:
            return httpx.Response(503, text="maintenance")
        if path == "/mail-stats":
            actions, self.actions = self.actions, []
            return httpx.Response(200, json={"actions": actions})
        return httpx.Response(204)


@pytest.fixture
def setup(tmp_path: Path) -> tuple[MailMonitor, FakeServer, FakeCarbonio, Path]:
    fake = FakeCarbonio()
    fake.add_mailbox("ana@lnhc.dz", zimbraMailAlias="contact@lnhc.dz")
    fake.add_mailbox("ben@lnhc.dz")
    client: CarbonioClient = build_client(_settings(tmp_path), transport=fake.transport())
    server = FakeServer()
    http = httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(server.handler))
    log = tmp_path / "carbonio.log"
    log.write_text("")
    monitor = MailMonitor(
        AgentApi(_settings(tmp_path), http=http),
        client,
        [tmp_path / "missing.log", log],
        tmp_path / "state" / "mail.json",
        interval=0.01,
        protected={"Ana@lnhc.dz"},
    )
    return monitor, server, fake, log


def test_monitor_sends_counters_and_locks(setup: tuple[Any, ...]) -> None:
    monitor, server, fake, log = setup
    with open(log, "a") as fh:
        fh.write("\n".join(sent("Q1", "contact@lnhc.dz", 5, "m1")) + "\n")
    out = monitor.tick(NOW)
    assert out == {"lines": 3, "actions": 0}
    path, body = server.calls[-1]
    assert path == "/mail-stats" and body["log"] == str(log)
    assert body["hours"][0]["sent"] == {"ana@lnhc.dz": [1, 5, 2048]}
    # Nothing new: an empty report still fetches pending actions.
    ben = next(m for m in fake.mailboxes.values() if m.name == "ben@lnhc.dz")
    server.actions = [
        {"id": "a1", "action": "lock", "carbonio_id": ben.id, "email": ben.name, "reason": "x"},
        {"id": "a2", "action": "lock", "carbonio_id": "nope", "email": "?", "reason": "x"},
        {"id": "a3", "action": "explode", "carbonio_id": ben.id},
    ]
    assert monitor.tick(NOW)["actions"] == 3
    assert server.calls[-4][1]["hours"] == []
    assert ben.status == "locked"
    done = {p: b for p, b in server.calls if p.startswith("/account-actions/")}
    assert done["/account-actions/a1/done"] == {"error": None}
    assert "NO_SUCH_ACCOUNT" in done["/account-actions/a2/done"]["error"]
    assert "unknown action" in done["/account-actions/a3/done"]["error"]
    ben.attrs["zimbraPasswordLockoutFailureTime"] = "20261120112135Z"
    server.actions = [{"id": "a4", "action": "unlock", "carbonio_id": ben.id}]
    monitor.tick(NOW)
    assert ben.status == "active"
    assert "zimbraPasswordLockoutFailureTime" not in ben.attrs  # failures forgotten
    server.actions = [{"id": "a6", "action": "close", "carbonio_id": ben.id, "email": ben.name}]
    monitor.tick(NOW)
    assert ben.status == "closed"
    server.actions = [{"id": "a7", "action": "unlock", "carbonio_id": ben.id}]
    monitor.tick(NOW)
    assert ben.status == "active"
    ana = next(m for m in fake.mailboxes.values() if m.name == "ana@lnhc.dz")
    server.actions = [{"id": "a5", "action": "lock", "carbonio_id": ana.id, "email": ana.name}]
    monitor.tick(NOW)
    assert ana.status == "active"  # the agent's own account is never locked
    assert "protected" in server.calls[-1][1]["error"]
    # Delete: never the agent's own account; an unknown one reports Carbonio's fault.
    server.actions = [
        {"id": "a6", "action": "delete", "carbonio_id": ana.id, "email": ana.name},
        {"id": "a7", "action": "delete", "carbonio_id": ben.id, "email": ben.name},
        {"id": "a8", "action": "delete", "carbonio_id": "nope", "email": "x@y"},
    ]
    monitor.tick(NOW)
    done = {p: b for p, b in server.calls if p.startswith("/account-actions/")}
    assert "protected" in done["/account-actions/a6/done"]["error"]
    assert done["/account-actions/a7/done"] == {"error": None}
    assert "NO_SUCH_ACCOUNT" in done["/account-actions/a8/done"]["error"]
    assert ben.id not in fake.mailboxes and ana.id in fake.mailboxes
    # Quota: bytes written to zimbraMailQuota; a missing value is refused.
    server.actions = [
        {"id": "q1", "action": "quota", "carbonio_id": ana.id, "email": ana.name, "value": 5 << 30},
        {"id": "q2", "action": "quota", "carbonio_id": ana.id, "email": ana.name},
        {"id": "q3", "action": "quota", "carbonio_id": "nope", "email": "x@y", "value": 1},
    ]
    monitor.tick(NOW)
    done = {p: b for p, b in server.calls if p.startswith("/account-actions/q")}
    assert done["/account-actions/q1/done"] == {"error": None}
    assert ana.attrs["zimbraMailQuota"] == str(5 << 30)
    assert "invalid quota" in done["/account-actions/q2/done"]["error"]
    assert "NO_SUCH_ACCOUNT" in done["/account-actions/q3/done"]["error"]


def test_monitor_applies_the_blocked_senders(setup: tuple[Any, ...]) -> None:
    monitor, _server, fake, _log = setup
    monitor.refresh_addresses()
    calls: list[tuple[int, list[str], str | None]] = []
    monitor._api.blocklist_done = lambda r, d, e: calls.append((r, d, e))  # type: ignore[method-assign]
    monitor.apply_blocklist(
        {"revision": 3, "add": ["spam@x.com", "@bad.example", "bad value"], "remove": []}
    )
    assert calls == [(3, ["lnhc.dz"], None)]
    assert fake.domain_attrs["dom-lnhc.dz"]["amavisBlacklistSender"] == [
        "spam@x.com",
        "@bad.example",
    ]
    monitor.apply_blocklist({"revision": 4, "add": ["@bad.example"], "remove": ["spam@x.com"]})
    assert fake.domain_attrs["dom-lnhc.dz"]["amavisBlacklistSender"] == ["@bad.example"]
    monitor.agg.local = {}
    monitor.apply_blocklist({"revision": 5, "add": [], "remove": []})
    assert calls[-1] == (5, [], "no local domain known yet")


def test_monitor_resets_a_password(setup: tuple[Any, ...]) -> None:
    monitor, server, fake, _log = setup
    cy = fake.add_mailbox("cy@lnhc.dz")
    ana = next(m for m in fake.mailboxes.values() if m.name == "ana@lnhc.dz")
    server.actions = [
        {
            "id": "p1",
            "action": "password",
            "carbonio_id": cy.id,
            "email": cy.name,
            "password": "N3w-Secret-Pass",
            "must_change": True,
        },
        {
            "id": "p2",
            "action": "password",
            "carbonio_id": cy.id,
            "email": cy.name,
            "password": "short",
            "must_change": False,
        },
        {
            "id": "p3",
            "action": "password",
            "carbonio_id": ana.id,
            "email": ana.name,
            "password": "Whatever-123",
        },
        {"id": "p4", "action": "password", "carbonio_id": cy.id, "email": cy.name},
    ]
    monitor.tick(NOW)
    done = {p: b for p, b in server.calls if p.startswith("/account-actions/p")}
    assert done["/account-actions/p1/done"] == {"error": None}
    assert fake.passwords[cy.id] == "N3w-Secret-Pass"
    assert cy.attrs["zimbraPasswordMustChange"] == "TRUE"
    # Carbonio's policy refuses it: reported, without the password.
    assert "INVALID_PASSWORD" in done["/account-actions/p2/done"]["error"]
    assert "short" not in done["/account-actions/p2/done"]["error"].replace("too short", "")
    assert "protected" in done["/account-actions/p3/done"]["error"]
    assert ana.id not in fake.passwords
    assert done["/account-actions/p4/done"]["error"] == "invalid password request"


def test_monitor_creates_a_mailbox(setup: tuple[Any, ...]) -> None:
    monitor, server, fake, _log = setup
    server.actions = [
        {
            "id": "c1",
            "action": "create",
            "carbonio_id": "new:1",
            "email": "nadia.b@lnhc.dz",
            "password": "Init-Pass-2026",
            "must_change": True,
            "create": {
                "attrs": {
                    "givenName": "Nadia",
                    "sn": "B",
                    "displayName": "Nadia B",
                    "zimbraMailQuota": str(2 << 30),
                    "zimbraIsAdminAccount": "TRUE",  # never sent by the server: ignored
                },
                "cos": "dr-staff",
            },
        },
        {
            "id": "c2",
            "action": "create",
            "carbonio_id": "new:2",
            "email": "x@lnhc.dz",
            "password": "Init-Pass-2026",
            "create": {"attrs": {}, "cos": "nope"},
        },
        {
            "id": "c3",
            "action": "create",
            "carbonio_id": "new:3",
            "email": "nadia.b@lnhc.dz",
            "password": "Init-Pass-2026",
            "create": {"attrs": {}},
        },
    ]
    monitor.tick(NOW)
    done = {p: b for p, b in server.calls if p.startswith("/account-actions/c")}
    box = next(m for m in fake.mailboxes.values() if m.name == "nadia.b@lnhc.dz")
    assert done["/account-actions/c1/done"] == {"error": None, "note": box.id}
    assert box.attrs["givenName"] == "Nadia"
    assert box.attrs["zimbraCOSId"] == "cos-dr-staff"
    assert box.attrs["zimbraPasswordMustChange"] == "TRUE"
    assert "zimbraIsAdminAccount" not in box.attrs
    assert fake.passwords[box.id] == "Init-Pass-2026"
    assert "unknown class of service" in done["/account-actions/c2/done"]["error"]
    assert "ACCOUNT_EXISTS" in done["/account-actions/c3/done"]["error"]
    assert all("Init-Pass" not in str(b) for b in done.values())


def test_monitor_modifies_a_mailbox(setup: tuple[Any, ...]) -> None:
    monitor, server, fake, _log = setup
    cy = fake.add_mailbox("cy@lnhc.dz")
    cy.attrs["title"] = "Stagiaire"
    server.actions = [
        {
            "id": "m1",
            "action": "modify",
            "carbonio_id": cy.id,
            "email": cy.name,
            "modify": {
                "attrs": {
                    "title": "Comptable",
                    "mobile": "0550",
                    "zimbraMailQuota": "1",  # not through a modification: ignored
                    "zimbraIsAdminAccount": "TRUE",  # never allowed: ignored
                },
                "cos": "dr-staff",
            },
        },
        {
            "id": "m2",
            "action": "modify",
            "carbonio_id": cy.id,
            "email": cy.name,
            "modify": {"attrs": {}, "cos": "nope"},
        },
    ]
    monitor.tick(NOW)
    done = {p: b for p, b in server.calls if p.startswith("/account-actions/m")}
    assert done["/account-actions/m1/done"] == {"error": None}
    assert cy.attrs["title"] == "Comptable" and cy.attrs["mobile"] == "0550"
    assert cy.attrs["zimbraCOSId"] == "cos-dr-staff"
    assert "zimbraMailQuota" not in cy.attrs and "zimbraIsAdminAccount" not in cy.attrs
    assert "unknown class of service" in done["/account-actions/m2/done"]["error"]


def test_monitor_applies_the_trusted_senders(setup: tuple[Any, ...]) -> None:
    monitor, _server, fake, _log = setup
    monitor.refresh_addresses()
    calls: list[tuple[int, list[str], str | None]] = []
    monitor._api.trustlist_done = lambda r, d, e: calls.append((r, d, e))  # type: ignore[method-assign]
    monitor._api.blocklist_done = lambda r, d, e: None  # type: ignore[method-assign]
    monitor.apply_blocklist({"revision": 1, "add": ["@partner.example"], "remove": []}, trust=True)
    assert calls == [(1, ["lnhc.dz"], None)]
    attrs = fake.domain_attrs["dom-lnhc.dz"]
    assert attrs["amavisWhitelistSender"] == ["@partner.example"]
    assert "amavisBlacklistSender" not in attrs
    monitor.apply_blocklist({"revision": 2, "add": [], "remove": ["@partner.example"]}, trust=True)
    assert attrs["amavisWhitelistSender"] == []


def test_monitor_keeps_counters_when_the_server_is_down(setup: tuple[Any, ...]) -> None:
    monitor, server, _fake, log = setup
    # dated now: the watcher runs on the real clock and drops hours older than two days
    stamp = datetime.now().strftime("%b %d %H:%M:%S")
    with open(log, "a") as fh:
        fh.write("\n".join(sent("Q1", "ana@lnhc.dz", 1, "m1", stamp)) + "\n")
    server.down = True
    stop = threading.Event()
    thread = threading.Thread(target=monitor.run, args=(stop,))
    thread.start()
    while len(server.calls) < 2:
        pass
    stop.set()
    thread.join(timeout=5)
    assert monitor.agg.dirty  # not lost: sent again once the server answers
    server.down = False
    monitor.tick()
    assert server.calls[-1][1]["hours"][0]["sent"] == {"ana@lnhc.dz": [1, 1, 2048]}
    assert not monitor.agg.dirty


def test_amavis_variants() -> None:
    """Template variants: author after the sender, IPv6 client, spaces after commas."""
    agg = Aggregator(LOCAL, UTC)
    agg.feed(
        "Nov 19 10:20:00 mail amavis[2001]: (02001-05) Passed SPAMMY {RelayedTaggedInbound}, "
        "[IPv6:2a01:111:f400::5]:4000 [2a01:111:f400::5] <news@shop.example> "
        "(Shop <a@shop.example>)"
        " -> <ana@lnhc.dz>, <ben@lnhc.dz>, Queue-ID: X1, Hits: 6.1, 90 ms",
        NOW,
    )
    bucket = next(iter(agg.buckets.values()))
    assert bucket.spam_in == {"ana@lnhc.dz": 1, "ben@lnhc.dz": 1}
    entry = bucket.spam_senders["news@shop.example"]
    assert entry["ips"] == ["2a01:111:f400::5"]
    assert entry["rcpts"] == ["ana@lnhc.dz", "ben@lnhc.dz"]


def test_client_ip_of_authenticated_submissions() -> None:
    agg = Aggregator(LOCAL, UTC)
    lines = [
        "Nov 19 10:20:00 mail postfix/submission/smtpd[50]: S1: client=unknown[203.0.113.9],"
        " sasl_method=LOGIN, sasl_username=ana@lnhc.dz",
        "Nov 19 10:20:00 mail postfix/cleanup[51]: S1: message-id=<s1@x>",
        "Nov 19 10:20:01 mail postfix/qmgr[13]: S1: from=<ana@lnhc.dz>, size=900, nrcpt=40 "
        "(queue active)",
        # Re-injected by the content filter: same message, no new count, no IP.
        "Nov 19 10:20:02 mail postfix/cleanup[51]: S2: message-id=<s1@x>",
        "Nov 19 10:20:02 mail postfix/qmgr[13]: S2: from=<ana@lnhc.dz>, size=950, nrcpt=40 "
        "(queue active)",
        "Nov 19 10:21:00 mail postfix/smtpd[52]: S3: client=mail.example[198.51.100.4],"
        " sasl_method=PLAIN, sasl_username=ana@lnhc.dz",
        "Nov 19 10:21:00 mail postfix/cleanup[51]: S3: message-id=<s3@x>",
        "Nov 19 10:21:01 mail postfix/qmgr[13]: S3: from=<ana@lnhc.dz>, size=900, nrcpt=1 "
        "(queue active)",
        # Webmail: submitted without authentication, no IP to report.
        "Nov 19 10:22:00 mail postfix/cleanup[51]: S4: message-id=<s4@x>",
        "Nov 19 10:22:01 mail postfix/qmgr[13]: S4: from=<ana@lnhc.dz>, size=900, nrcpt=1 "
        "(queue active)",
    ]
    now = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)
    for line in lines:
        agg.feed(line, now)
    bucket = agg.payload()[0]
    assert bucket["sent"]["ana@lnhc.dz"] == [3, 42, 2700]
    assert bucket["sent_ips"] == {"ana@lnhc.dz": {"203.0.113.9": 1, "198.51.100.4": 1}}


def test_monitor_sets_and_removes_signatures(setup: tuple[Any, ...]) -> None:
    monitor, server, fake, _log = setup
    ana = next(m for m in fake.mailboxes.values() if m.name == "ana@lnhc.dz")
    ben = next(m for m in fake.mailboxes.values() if m.name == "ben@lnhc.dz")
    ben.signatures["own"] = {"name": "Perso", "html": "<p>Ben</p>", "text": "Ben"}
    ben.prefs["zimbraPrefDefaultSignatureId"] = "own"
    spec = {
        "op": "set",
        "name": "Signature LNHC",
        "html": "<p><b>X</b></p>",
        "text": "X",
        "new": True,
        "reply": True,
        "keep_personal": True,
    }

    def run(*actions: dict[str, Any]) -> dict[str, Any]:
        server.actions = list(actions)
        monitor.tick(NOW)
        server.actions = []
        return {p: b for p, b in server.calls if p.startswith("/account-actions/s")}

    done = run(
        {"id": "s1", "action": "signature", "carbonio_id": ana.id, "email": ana.name,
         "signature": spec},
        {"id": "s2", "action": "signature", "carbonio_id": ben.id, "email": ben.name,
         "signature": spec},
        {"id": "s3", "action": "signature", "carbonio_id": ben.id, "email": ben.name,
         "signature": {**spec, "op": "explode"}},
        {"id": "s4", "action": "signature", "carbonio_id": "nope", "email": "?",
         "signature": spec},
    )  # fmt: skip
    assert done["/account-actions/s1/done"] == {"error": None, "note": "created"}
    ((sid, sig),) = ana.signatures.items()
    assert sig == {"name": "Signature LNHC", "html": "<p><b>X</b></p>", "text": "X"}
    assert ana.prefs == {
        "zimbraPrefDefaultSignatureId": sid,
        "zimbraPrefForwardReplySignatureId": sid,
    }
    # Ben chose his own signature for new messages: kept, replies get the new one.
    assert done["/account-actions/s2/done"]["note"] == "kept personal default (new); created"
    ben_sig = next(k for k, v in ben.signatures.items() if v["name"] == "Signature LNHC")
    assert ben.prefs == {
        "zimbraPrefDefaultSignatureId": "own",
        "zimbraPrefForwardReplySignatureId": ben_sig,
    }
    assert "unknown signature operation" in done["/account-actions/s3/done"]["error"]
    assert "NO_SUCH_ACCOUNT" in done["/account-actions/s4/done"]["error"]

    # Again with new content and without keeping personal choices: replaced in place.
    server.calls.clear()
    done = run(
        {"id": "s5", "action": "signature", "carbonio_id": ben.id, "email": ben.name,
         "signature": {**spec, "name": "signature lnhc", "html": "<p>Y</p>", "text": "Y",
                       "keep_personal": False}},
    )  # fmt: skip
    assert done["/account-actions/s5/done"] == {"error": None, "note": "updated"}
    assert ben.signatures[ben_sig]["html"] == "<p>Y</p>"
    assert ben.prefs["zimbraPrefDefaultSignatureId"] == ben_sig

    server.calls.clear()
    done = run(
        {"id": "s6", "action": "signature", "carbonio_id": ben.id, "email": ben.name,
         "signature": {"op": "remove", "name": "Signature LNHC"}},
        {"id": "s7", "action": "signature", "carbonio_id": ana.id, "email": ana.name,
         "signature": {"op": "remove", "name": "Autre"}},
    )  # fmt: skip
    assert done["/account-actions/s6/done"] == {"error": None, "note": "removed"}
    assert list(ben.signatures) == ["own"] and ben.prefs == {}
    assert done["/account-actions/s7/done"]["note"] == "no signature of that name"


def test_signature_html_first_and_managed_signatures(setup: tuple[Any, ...]) -> None:
    monitor, server, fake, _log = setup
    ana = next(m for m in fake.mailboxes.values() if m.name == "ana@lnhc.dz")
    # A short signature already set from CarboRewind is the default for replies.
    ana.signatures["short"] = {"name": "Courte", "html": "<p>A</p>", "text": "A"}
    ana.prefs["zimbraPrefForwardReplySignatureId"] = "short"
    seen: list[list[str]] = []
    original = fake._CreateSignatureRequest

    def spy(body: dict[str, Any], token: str | None, admin: bool) -> Any:
        seen.append([c["type"] for c in body["signature"]["content"]])
        return original(body, token, admin)

    fake._CreateSignatureRequest = spy  # type: ignore[method-assign]
    server.actions = [
        {"id": "m1", "action": "signature", "carbonio_id": ana.id, "email": ana.name,
         "signature": {"op": "set", "name": "Longue", "html": "<p>L</p>", "text": "L",
                       "new": True, "reply": True, "keep_personal": True,
                       "managed": ["Longue", "Courte"]}},
    ]  # fmt: skip
    monitor.tick(NOW)
    assert seen == [["text/html", "text/plain"]]
    done = {p: b for p, b in server.calls if p == "/account-actions/m1/done"}
    assert done["/account-actions/m1/done"] == {"error": None, "note": "created"}
    long_id = next(k for k, v in ana.signatures.items() if v["name"] == "Longue")
    assert ana.prefs["zimbraPrefForwardReplySignatureId"] == long_id


def test_counts_received_bytes_per_local_mailbox() -> None:
    agg = Aggregator(LOCAL, tz=UTC)
    lines = [
        # From outside, two recipients: one local, one not.
        "Nov 19 10:12:01 mail postfix/qmgr[13]: R1: from=<friend@ext.example>, size=5000, "
        "nrcpt=2 (queue active)",
        "Nov 19 10:12:02 mail postfix/lmtp[20]: R1: to=<contact@lnhc.dz>, orig_to=<x@lnhc.dz>, "
        "relay=mail.lnhc.dz[10.0.0.1]:7025, delay=0.2, dsn=2.1.5, status=sent (250 2.1.5 OK)",
        "Nov 19 10:12:02 mail postfix/lmtp[20]: R1: to=<nobody@ext.example>, "
        "relay=mail.lnhc.dz[10.0.0.1]:7025, delay=0.2, dsn=2.1.5, status=sent (250 OK)",
        # Deferred: not in the mailbox yet.
        "Nov 19 10:13:00 mail postfix/qmgr[13]: R2: from=<friend@ext.example>, size=700, "
        "nrcpt=1 (queue active)",
        "Nov 19 10:13:01 mail postfix/lmtp[20]: R2: to=<ben@lnhc.dz>, relay=none, "
        "delay=1, dsn=4.4.1, status=deferred (connect refused)",
        "Nov 19 10:14:00 mail postfix/lmtp[20]: R3: to=<ben@lnhc.dz>, "
        "relay=mail.lnhc.dz[10.0.0.1]:7025, dsn=2.1.5, status=sent (250 OK)",
    ]
    for line in lines:
        agg.feed(line, NOW)
    bucket = agg.buckets["2026-11-19T10:00:00+00:00"]
    assert bucket.received == {"ana@lnhc.dz": [1, 5000], "ben@lnhc.dz": [1, 0]}
    assert bucket.sent == {}
