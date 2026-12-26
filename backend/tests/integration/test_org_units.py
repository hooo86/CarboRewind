"""Structures (menu Structures): import, tree, moves, bulk assignment, filters, rights."""

from __future__ import annotations

import io
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from carborewind_api.api.org_units import infer_kind
from carborewind_api.db.models import Account, Role

from .test_rbac_api import _as, app_client, domains  # noqa: F401 - fixtures

pytestmark = pytest.mark.integration


def test_infer_kind() -> None:
    assert infer_kind("Direction Générale") == "dg"
    assert infer_kind("Direction Régionale Sud Est") == "dr"
    assert infer_kind("Unité Koléa") == "unit"
    assert infer_kind("ANTENNE TIZI OUZOU") == "antenna"
    assert infer_kind("LNHC") == "other"


def _xlsx(rows: list[list[Any]]) -> bytes:
    wb = Workbook()
    for r in rows:
        wb.active.append(r)  # type: ignore[union-attr]
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_org_units(
    app_client: Callable[[], TestClient],  # noqa: F811
    engine: Engine,
    domains: tuple[uuid.UUID, uuid.UUID],  # noqa: F811
) -> None:
    mine, other = domains
    with Session(engine) as s:
        accounts = {
            (a.domain_id, a.email.split("@")[0]): a
            for a in s.scalars(select(Account).where(Account.domain_id.in_([mine, other])))
        }
        alice, bob = accounts[(mine, "alice")], accounts[(mine, "bob")]
        far = accounts[(other, "alice")]
        ids = {"alice": str(alice.id), "bob": str(bob.id), "far": str(far.id)}
        emails = {"alice": alice.email, "bob": bob.email, "far": far.email}

    p = uuid.uuid4().hex[:6]  # codes are unique in the whole database
    admin, h, _ = _as(app_client, engine, [(Role.SUPER_ADMIN, None)])
    data = _xlsx(
        [
            ["Code", "Nom", "ID externe", "Parent"],
            [f"{p}0", "LNHC", "x.112", ""],
            [f"{p}1", f"Direction Générale {p}", "x.1", f"{p}0"],
            [f"{p}4", f"Direction Régionale Centre {p}", "x.64", f"{p}0"],
            [f"{p}31", f"Unité Koléa {p}", "x.69", f"{p}4"],
            [f"{p}36", f"Antenne Blida {p}", "x.74", f"{p}0"],
            [f"{p}99", "Sans parent", "", "inconnu"],
            ["", "Pas de code", "", ""],
        ]
    )
    r = admin.post("/api/org-units/import", content=data, headers=h)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["created"] == 6
    assert [e["line"] for e in out["errors"]] == [7, 8]
    units = {u["code"]: u for u in out["tree"]["units"]}
    dr, unit, antenna = units[f"{p}4"], units[f"{p}31"], units[f"{p}36"]
    assert (units[f"{p}1"]["kind"], dr["kind"], unit["kind"], antenna["kind"]) == (
        "dg",
        "dr",
        "unit",
        "antenna",
    )
    assert unit["path"] == ["LNHC", f"Direction Régionale Centre {p}"]
    # an antenna goes under a unit or a direction
    assert antenna["needs_parent"] and not unit["needs_parent"]

    # Re-importing the same file changes nothing; the parent by name works too.
    again = _xlsx([["Code", "Nom", "Parent"], [f"{p}36", f"Antenne Blida {p}", f"Unité Koléa {p}"]])
    r = admin.post("/api/org-units/import", content=again, headers=h).json()
    assert (r["created"], r["updated"]) == (0, 1)
    antenna = next(u for u in r["tree"]["units"] if u["code"] == f"{p}36")
    assert antenna["parent_id"] == unit["id"] and not antenna["needs_parent"]

    # Contact details (signatures): from the file, then edited; a blank cell keeps them.
    contact = _xlsx(
        [["Code", "Nom", "Téléphone", "Fax", "Adresse", "Site web"],
         [f"{p}4", f"Direction Régionale Centre {p}", "021 00", "021 01", "Blida", "lnhc.dz"]]
    )  # fmt: skip
    r = admin.post("/api/org-units/import", content=contact, headers=h).json()
    dr = next(u for u in r["tree"]["units"] if u["code"] == f"{p}4")
    assert dr["contact"] == {
        "phone": "021 00",
        "fax": "021 01",
        "address": "Blida",
        "website": "lnhc.dz",
    }
    r = admin.patch(
        f"/api/org-units/{dr['id']}",
        json={"contact": {"phone": " 021 99 ", "fax": "", "address": "Blida", "website": ""}},
        headers=h,
    )
    assert r.json()["contact"] == {"phone": "021 99", "address": "Blida"}
    blank = _xlsx([["Code", "Nom", "Fax"], [f"{p}4", f"Direction Régionale Centre {p}", ""]])
    r = admin.post("/api/org-units/import", content=blank, headers=h).json()
    dr = next(u for u in r["tree"]["units"] if u["code"] == f"{p}4")
    assert dr["contact"] == {"phone": "021 99", "address": "Blida"}

    # No loops: the DR cannot go under its own antenna.
    r = admin.patch(f"/api/org-units/{dr['id']}", json={"parent_id": antenna["id"]}, headers=h)
    assert r.status_code == 422
    assert (
        admin.post("/api/org-units", json={"code": f"{p}4", "name": "x"}, headers=h).status_code
        == 409
    )

    # Bulk assignment: selection, pasted addresses, a search.
    url = f"/api/org-units/{antenna['id']}/accounts"
    r = admin.post(url, json={"account_ids": [ids["alice"]]}, headers=h).json()
    assert (r["assigned"], r["count"]) == (1, 1)
    r = admin.post(url, json={"emails": [emails["alice"], emails["bob"], "x@y.test"]}, headers=h)
    assert (r.json()["assigned"], r.json()["already"], r.json()["unknown"]) == (1, 1, ["x@y.test"])
    r = admin.post(
        f"/api/org-units/{unit['id']}/accounts",
        json={
            "q": None,
            "filters": [f"domain:eq:{emails['far'].split('@')[1]}"],
        },
        headers=h,
    )
    assert r.json()["assigned"] == 2  # alice and bob of the other domain

    # The DR counts everything below it; the filter « under » follows the tree.
    tree = {u["code"]: u for u in admin.get("/api/org-units", headers=h).json()["units"]}
    assert (tree[f"{p}36"]["direct"], tree[f"{p}31"]["total"], tree[f"{p}4"]["total"]) == (2, 4, 4)
    r = admin.get(
        "/api/accounts", params={"f": f"org:under:{dr['id']}", "limit": 50}, headers=h
    ).json()
    assert {i["email"] for i in r["items"]} >= {emails["alice"], emails["bob"], emails["far"]}
    row = next(i for i in r["items"] if i["email"] == emails["alice"])
    assert row["org_unit"] == f"Antenne Blida {p}"
    assert row["org_path"] == [
        "LNHC",
        f"Direction Régionale Centre {p}",
        f"Unité Koléa {p}",
        f"Antenne Blida {p}",
    ]
    r = admin.get(
        "/api/accounts", params={"f": f"org:in:{unit['id']}", "limit": 50}, headers=h
    ).json()
    assert emails["alice"] not in {i["email"] for i in r["items"]}
    assert admin.get("/api/accounts", params={"f": "org:under:nope"}, headers=h).status_code == 422

    # A domain administrator assigns only the accounts of their domain, cannot edit the tree.
    dom, hd, _ = _as(app_client, engine, [(Role.DOMAIN_ADMIN, mine)])
    r = dom.post(
        f"/api/org-units/{unit['id']}/accounts",
        json={"account_ids": [ids["alice"], ids["far"]]},
        headers=hd,
    ).json()
    assert (r["assigned"], r["refused"]) == (1, 1)
    assert (
        dom.post("/api/org-units", json={"code": "z", "name": "z"}, headers=hd).status_code == 403
    )
    assert dom.get("/api/org-units", headers=hd).status_code == 200

    # Unassign; a structure with children cannot be deleted; deleting releases its accounts.
    r = admin.post("/api/org-units/unassign", json={"account_ids": [ids["far"]]}, headers=h)
    assert r.json()["assigned"] == 1
    assert admin.delete(f"/api/org-units/{dr['id']}", headers=h).status_code == 409
    assert admin.delete(f"/api/org-units/{antenna['id']}", headers=h).status_code == 204
    with Session(engine) as s:
        assert s.get(Account, bob.id).org_unit_id is None  # type: ignore[union-attr]
        assert str(s.get(Account, alice.id).org_unit_id) == unit["id"]  # type: ignore[union-attr]


def test_export_accounts(
    app_client: Callable[[], TestClient],  # noqa: F811
    engine: Engine,
    domains: tuple[uuid.UUID, uuid.UUID],  # noqa: F811
) -> None:
    from openpyxl import load_workbook

    mine, other = domains
    with Session(engine) as s:
        name = s.scalars(select(Account.email).where(Account.domain_id == mine)).first()
        assert name is not None
        domain = name.split("@")[1]
        s.execute(
            Account.__table__.update()
            .where(Account.email == f"alice@{domain}")
            .values(display_name="=HYPERLINK(1)", used_bytes=3 * 1_048_576)
        )
        s.commit()
    admin, h, _ = _as(app_client, engine, [(Role.SUPER_ADMIN, None)])
    body = {
        "filters": [f"domain:eq:{domain}"],
        "columns": [
            {"key": "email", "label": "Adresse"},
            {"key": "display_name", "label": "Nom"},
            {"key": "used_bytes", "label": "Utilisé"},
            {"key": "nope", "label": "x"},
        ],
    }
    r = admin.post("/api/accounts/export", json=body, headers=h)
    assert r.status_code == 200, r.text
    assert r.headers["content-disposition"].endswith('.xlsx"')
    sheet = load_workbook(io.BytesIO(r.content)).active
    rows = list(sheet.iter_rows(values_only=True))  # type: ignore[union-attr]
    assert rows[0] == ("Adresse", "Nom", "Utilisé (Mo)")
    alice = next(row for row in rows if row[0] == f"alice@{domain}")
    assert alice[1:] == ("'=HYPERLINK(1)", 3.0)
    assert all(row[0].endswith(domain) for row in rows[1:])
    r = admin.post("/api/accounts/export", json={**body, "format": "csv"}, headers=h)
    assert r.text.startswith("﻿Adresse;Nom;Utilisé (Mo)")
    # Only the accounts the caller may see.
    dom, hd, _ = _as(app_client, engine, [(Role.DOMAIN_ADMIN, other)])
    r = dom.post("/api/accounts/export", json={**body, "format": "csv"}, headers=hd)
    assert r.status_code == 200 and f"@{domain}" not in r.text
    bad = {**body, "columns": [{"key": "id"}]}
    assert admin.post("/api/accounts/export", json=bad, headers=h).status_code == 422


def test_org_units_update_command(
    app_client: Callable[[], TestClient],  # noqa: F811
    engine: Engine,
    migrated: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """``carborewind-api org-units-update``: dry run, then --apply; the tree is kept."""
    from carborewind_api import cli
    from carborewind_api.config import get_settings

    p = uuid.uuid4().hex[:6]
    admin, h, _ = _as(app_client, engine, [(Role.SUPER_ADMIN, None)])
    r = admin.post(
        "/api/org-units/import",
        content=_xlsx(
            [
                ["Code", "Nom", "Parent", "Téléphone"],
                [f"{p}0", "LNHC", "", ""],
                [f"{p}4", f"Direction Régionale Centre {p}", f"{p}0", ""],
                [f"{p}36", f"Antenne Blida {p}", f"{p}4", "021 00 00 00"],
            ]
        ),
        headers=h,
    )
    assert r.status_code == 200, r.text
    erp = tmp_path / "erp.xlsx"
    erp.write_bytes(
        _xlsx(
            [
                [
                    *("Code", "Nom", "ID", "Parent DG", "DR?", "Unité?", "DG?", "Antenne?"),
                    *("Téléphone", "Fax", "Adresse", "Wilaya"),
                ],
                [
                    *(f"{p}4", f"Direction Régionale Centre {p}", "ou.64", "[0] LNHC"),
                    *(True, False, False, False),
                    *("023935727", "023935752", "Adresse : Oued Smar BP 159", "ALGER (DZ)"),
                ],
                [
                    *(f"{p}36", f"Antenne Blida {p}", "ou.74", "[0] LNHC"),
                    *(False, False, False, True, None, None, "BLIDA", "BLIDA (DZ)"),
                ],
                [
                    *(f"{p}77", "Antenne Inconnue", "ou.77", "[0] LNHC"),
                    *(False, False, False, True, None, None, None, None),
                ],
            ]
        )
    )
    monkeypatch.setenv("CARBOREWIND_DATABASE_URL", migrated)
    get_settings.cache_clear()
    try:
        assert cli.main(["org-units-update", str(erp)]) == 0
        out = capsys.readouterr().out
        assert f"~ {p}4" in out and "fax : — → 023935752" in out
        assert "adresse : — → Oued Smar BP 159" in out
        assert f"? {p}77 Antenne Inconnue" in out
        assert "dry run" in out
        units = {u["code"]: u for u in admin.get("/api/org-units", headers=h).json()["units"]}
        assert units[f"{p}4"]["contact"] == {}  # nothing saved

        assert cli.main(["org-units-update", str(erp), "--apply"]) == 0
        units = {u["code"]: u for u in admin.get("/api/org-units", headers=h).json()["units"]}
        assert units[f"{p}4"]["contact"] == {
            "phone": "023935727",
            "fax": "023935752",
            "address": "Oued Smar BP 159",
            "wilaya": "Alger",
        }
        assert units[f"{p}4"]["external_id"] == "ou.64"
        # blank phone keeps the stored one; « BLIDA » is the wilaya, not an address
        assert units[f"{p}36"]["contact"] == {"phone": "021 00 00 00", "wilaya": "Blida"}
        # the tree is kept (the « Parent DG » column is not a parent)
        assert units[f"{p}36"]["parent_id"] == units[f"{p}4"]["id"]
        assert f"{p}77" not in units

        # Parent Unité / Parent DR of the export: the antenna goes under its unit.
        tree = tmp_path / "tree.xlsx"
        tree.write_bytes(
            _xlsx(
                [
                    ["Code", "Nom", "Parent Unité", "Parent DG", "Parent DR"],
                    [f"{p}31", f"Unité Koléa {p}", f"[{p}31] x", "[0] LNHC", f"[{p}4] y"],
                    [f"{p}36", f"Antenne Blida {p}", f"[{p}31] x", "[0] LNHC", f"[{p}4] y"],
                ]
            )
        )
        assert cli.main(["org-units-update", str(tree), "--apply", "--create"]) == 0
        out = capsys.readouterr().out
        assert f"+ {p}31" in out and f"parent : Direction Régionale Centre {p} → Unité" in out
        units = {u["code"]: u for u in admin.get("/api/org-units", headers=h).json()["units"]}
        assert units[f"{p}31"]["parent_id"] == units[f"{p}4"]["id"]
        assert units[f"{p}36"]["parent_id"] == units[f"{p}31"]["id"]

        # --ignore LNHC: its line is skipped and « [0] LNHC » means the top; a structure
        # known under another code is found by its name and takes the file's code.
        other = tmp_path / "other.xlsx"
        other.write_bytes(
            _xlsx(
                [
                    ["Code", "Nom", "Parent Unité", "Parent DG", "Parent DR"],
                    [f"{p}4", f"Direction Régionale Centre {p}", f"[{p}4] y", "[0] LNHC", ""],
                    [f"{p}X", f"Unité Koléa {p}", f"[{p}X] x", "[0] LNHC", f"[{p}4] y"],
                    ["0", "LNHC", "", "[0] LNHC", ""],
                ]
            )
        )
        assert cli.main(["org-units-update", str(other), "--apply", "--ignore", "LNHC"]) == 0
        out = capsys.readouterr().out
        assert f"code : {p}31 → {p}X" in out and "parent : LNHC → (sommet)" in out
        assert "? 0" not in out
        units = {u["code"]: u for u in admin.get("/api/org-units", headers=h).json()["units"]}
        assert units[f"{p}4"]["parent_id"] is None and f"{p}31" not in units
        assert units[f"{p}X"]["parent_id"] == units[f"{p}4"]["id"]
    finally:
        get_settings.cache_clear()
