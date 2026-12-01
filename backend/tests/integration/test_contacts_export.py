"""Export of a contact list for Outlook (CSV): accounts of domains, correspondents."""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from carborewind_api.api.contacts import parse_sender, split_name
from carborewind_api.db.models import (
    Account,
    AccountStatus,
    Blob,
    Domain,
    ItemKind,
    ItemVersion,
    Role,
)

from .test_rbac_api import _as, app_client  # noqa: F401 - fixture

pytestmark = pytest.mark.integration


def test_names_and_senders() -> None:
    assert split_name("Jean Dupont") == ("Jean", "Dupont")
    assert split_name("Dupont, Jean") == ("Jean", "Dupont")
    assert split_name("Marie Claire Martin") == ("Marie Claire", "Martin")
    assert split_name("Ana") == ("Ana", "")
    assert split_name("x@y.z") == ("", "")
    assert parse_sender('"Dupont, Jean" <Jean.Dupont@Partner.COM>') == (
        "Dupont, Jean",
        "jean.dupont@partner.com",
    )
    assert parse_sender("undisclosed-recipients:;") is None


def _rows(response: object) -> list[dict[str, str]]:
    raw = response.content  # type: ignore[attr-defined]
    assert raw.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM: Outlook reads the accents
    return list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))


def test_export(app_client: Callable[[], TestClient], engine: Engine) -> None:  # noqa: F811
    tag = uuid.uuid4().hex[:6]
    with Session(engine) as s, s.begin():
        mine, other = Domain(name=f"lnhc{tag}.dz"), Domain(name=f"other{tag}.dz")
        s.add_all([mine, other])
        s.flush()
        ana = Account(
            domain_id=mine.id,
            email=f"ana@{mine.name}",
            carbonio_id=uuid.uuid4().hex,
            status=AccountStatus.ACTIVE,
            display_name="Ana Bensalem",
            first_name="Ana",
            last_name="Bensalem",
            aliases=[f"a.bensalem@{mine.name}"],
            profile={"title": "Comptable", "company": "LNHC", "mobile": "+213 555 00 00 00"},
        )
        ben = Account(
            domain_id=mine.id,
            email=f"ben@{mine.name}",
            carbonio_id=uuid.uuid4().hex,
            status=AccountStatus.ACTIVE,
            display_name="=cmd|' /C calc'!A0",
        )
        gone = Account(
            domain_id=mine.id,
            email=f"gone@{mine.name}",
            carbonio_id=uuid.uuid4().hex,
            status=AccountStatus.DELETED,
        )
        far = Account(
            domain_id=other.id,
            email=f"far@{other.name}",
            carbonio_id=uuid.uuid4().hex,
            status=AccountStatus.ACTIVE,
        )
        s.add_all([ana, ben, gone, far])
        s.flush()
        blob = f"{tag:0<64}"
        s.add(Blob(id=blob, size=1, stored_size=1))
        senders = [
            ('"Dupont, Jean" <jean.dupont@partner.com>', "2026-11-01"),
            ("Jean Dupont <JEAN.DUPONT@partner.com>", "2026-11-20"),
            ("Fournisseur SARL <contact@fournisseur.dz>", "2025-01-01"),
            ("noreply@banque.dz", "2026-11-10"),
            (f"Ben <ben@{mine.name}>", "2026-11-11"),  # internal
            (f"ana@{mine.name}", "2026-11-12"),  # the mailbox itself
            ("not an address", "2026-11-13"),
        ]
        for n, (sender, day) in enumerate(senders):
            s.add(
                ItemVersion(
                    account_id=ana.id,
                    carbonio_item_id=n + 1,
                    carbonio_folder_id=2,
                    kind=ItemKind.MESSAGE,
                    content_blob_id=blob,
                    size=1,
                    from_seq=1,
                    sender=sender,
                    item_date=datetime.fromisoformat(day).replace(tzinfo=UTC),
                )
            )
        ids = {"mine": str(mine.id), "other": str(other.id), "ana": str(ana.id), "far": str(far.id)}

    client, h, _ = _as(app_client, engine, [(Role.SUPER_ADMIN, None)])
    url = "/api/contacts/export"
    assert client.post(url, json={}, headers=h).status_code == 422

    # Accounts of a domain.
    r = client.post(url, json={"domain_ids": [ids["mine"]], "include_aliases": True}, headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "contacts-outlook-" in r.headers["content-disposition"]
    rows = _rows(r)
    domain = rows[0]["E-mail Address"].split("@")[1]
    assert [x["E-mail Address"] for x in rows] == [f"ana@{domain}", f"ben@{domain}"]
    first = rows[0]
    assert (first["First Name"], first["Last Name"], first["Job Title"]) == (
        "Ana",
        "Bensalem",
        "Comptable",
    )
    assert first["E-mail 2 Address"].startswith("a.bensalem@")
    assert first["Mobile Phone"] == "'+213 555 00 00 00"  # never a formula
    assert rows[1]["E-mail Display Name"].startswith("'=")
    assert r.headers["x-contacts-count"] == "2"

    # Correspondents of a mailbox: grouped by address, robots and internal excluded.
    unknown = {"account_emails": ["nobody@nowhere.test"]}
    assert client.post(url, json=unknown, headers=h).status_code == 422
    ana_email = f"ana@{domain}"
    r = client.post(
        url, json={"account_emails": [ana_email.upper()], "category": "Partenaires"}, headers=h
    )
    rows = _rows(r)
    by = {x["E-mail Address"]: x for x in rows}
    assert set(by) == {"jean.dupont@partner.com", "contact@fournisseur.dz"}
    jean = by["jean.dupont@partner.com"]
    assert (jean["First Name"], jean["Last Name"]) == ("Jean", "Dupont")
    assert jean["Notes"] == "2 message(s), dernier le 2026-11-20"
    assert jean["Categories"] == "Partenaires"
    assert rows[0]["E-mail Address"] == "jean.dupont@partner.com"  # most frequent first
    r = client.post(
        url,
        json={
            "account_ids": [ids["ana"]],
            "since": "2026-01-01",
            "min_messages": 1,
            "exclude_internal": False,
            "exclude_automated": False,
        },
        headers=h,
    )
    got = {x["E-mail Address"] for x in _rows(r)}
    assert "noreply@banque.dz" in got and "contact@fournisseur.dz" not in got
    assert any(a.startswith("ben@") for a in got)
    assert not any(a.startswith("ana@") for a in got)
    r = client.post(url, json={"account_ids": [ids["ana"]], "encoding": "windows-1252"}, headers=h)
    assert not r.content.startswith(b"\xef\xbb\xbf") and r.content.decode("cp1252")

    # A domain administrator: own domain only; correspondents need content:preview.
    viewer, hv, _ = _as(app_client, engine, [(Role.VIEWER, uuid.UUID(ids["mine"]))])
    assert viewer.post(url, json={"domain_ids": [ids["mine"]]}, headers=hv).status_code == 200
    assert viewer.post(url, json={"domain_ids": [ids["other"]]}, headers=hv).status_code == 403
    assert viewer.post(url, json={"account_ids": [ids["ana"]]}, headers=hv).status_code == 403
