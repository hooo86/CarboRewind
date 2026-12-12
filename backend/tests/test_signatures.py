"""Signature templates: cleaning, sections, escaping, plain text."""

from __future__ import annotations

import uuid

from carborewind_api import signatures
from carborewind_api.db.models import Account, OrgUnit


def test_clean_keeps_the_allow_list_only() -> None:
    cleaned, removed = signatures.clean(
        '<p onclick="x()" style="color:red">Hi <script>alert(1)</script>'
        '<a href="javascript:evil()">x</a> <a href="https://lnhc.dz" target="_top">site</a>'
        '<img src="https://lnhc.dz/logo.png" alt="logo"><iframe src="https://a"></iframe>'
        "<!-- note --><b>{{display_name}}</b>"
    )
    assert cleaned == (
        '<p style="color:red">Hi <a>x</a> <a href="https://lnhc.dz">site</a>'
        '<img src="https://lnhc.dz/logo.png" alt="logo"><b>{{display_name}}</b></p>'
    )
    assert "<script>" in removed and "onclick=" in removed and "<iframe>" in removed
    assert any(r.startswith("href=javascript") for r in removed)
    _, removed = signatures.clean('<span style="background:url(http://x)">a</span>')
    assert removed == ["style="]


def test_render_sections_escape_and_text() -> None:
    tpl, _ = signatures.clean(
        "<p><b>{{display_name}}</b>{{#title}}<br>{{title}}{{/title}}"
        "{{^phone}}<br>sans téléphone{{/phone}}</p>"
        '<p><a href="mailto:{{email}}">{{email}}</a></p>'
    )
    assert signatures.unknown_fields(tpl) == []
    assert signatures.unknown_fields("{{nom}} {{#poste}}x{{/poste}}") == ["nom", "poste"]
    out = signatures.render(
        tpl,
        {"display_name": 'Ana <b>"A"</b>', "title": "", "phone": "", "email": "ana@lnhc.dz"},
    )
    assert out == (
        "<p><b>Ana &lt;b&gt;&quot;A&quot;&lt;/b&gt;</b><br>sans téléphone</p>"
        '<p><a href="mailto:ana@lnhc.dz">ana@lnhc.dz</a></p>'
    )
    assert signatures.to_text(out) == 'Ana <b>"A"</b>\nsans téléphone\nana@lnhc.dz'


def test_account_values_with_structure() -> None:
    dg = OrgUnit(
        id=uuid.uuid4(),
        code="DG",
        name="Direction générale",
        parent_id=None,
        contact={"fax": "028 99 62 60", "website": "https://www.lnhc-dz.com/", "address": "Alger"},
    )
    dr = OrgUnit(
        id=uuid.uuid4(), code="DR", name="DR Alger", parent_id=dg.id, contact={"address": "Gué"}
    )
    acc = Account(
        email="ben@lnhc.dz",
        first_name="Ben",
        last_name="Ali",
        profile={"title": "Ingénieur", "phone": " 021 00 00 00 "},
        org_unit_id=dr.id,
    )
    values = signatures.account_values(acc, {dg.id: dg, dr.id: dr})
    assert values["display_name"] == "Ben Ali"
    assert values["phone"] == "021 00 00 00"
    assert values["structure"] == "DR Alger"
    assert values["structure_path"] == "Direction générale / DR Alger"
    # The nearest structure that has it: own address, fax and website of the DG.
    assert values["structure_address"] == "Gué"
    assert values["structure_fax"] == "028 99 62 60"
    assert values["structure_website"] == "www.lnhc-dz.com"
    tpl = signatures.Template(logo="https://lnhc.dz/logo.png", logo_width=90)
    r = signatures.for_account(tpl, acc, {dg.id: dg, dr.id: dr})
    assert "Ingénieur" in r.html and "Mob." not in r.html
    assert '<img src="https://lnhc.dz/logo.png" alt="Logo" width="90"' in r.html
    assert '<a href="https://www.lnhc-dz.com"' in r.html and "Fax.</span> 028 99 62 60" in r.html
    assert r.text.splitlines()[0] == "Ben Ali"
    assert "Adresse. Gué" in r.text
    # Address and wilaya go together: an antenna with its wilaya only keeps it alone.
    dg.contact = {**dg.contact, "wilaya": "Alger"}
    antenna = OrgUnit(
        id=uuid.uuid4(), code="A", name="Antenne", parent_id=dr.id, contact={"wilaya": "Blida"}
    )
    units = {dg.id: dg, dr.id: dr, antenna.id: antenna}
    assert signatures.account_values(acc, units)["structure_location"] == "Gué"
    acc.org_unit_id = antenna.id
    values = signatures.account_values(acc, units)
    assert (values["structure_address"], values["structure_location"]) == ("", "Blida")
    acc.org_unit_id = dg.id
    assert signatures.account_values(acc, units)["structure_location"] == "Alger, Alger"
    no_logo = signatures.for_account(signatures.Template(), acc, {dg.id: dg, dr.id: dr})
    assert "<img" not in no_logo.html and "padding-right: 16px" not in no_logo.html
    assert signatures.valid_logo("data:image/png;base64,iVBORw0KGgo=")
    assert not signatures.valid_logo("http://insecure/logo.png")
    assert not signatures.valid_logo('https://x/a.png" onerror="x')
    assert signatures.SYSTEM.search("spam.abc@lnhc.dz")
    assert signatures.SYSTEM.search("galsync.x@lnhc.dz")
    assert not signatures.SYSTEM.search("hamid@lnhc.dz")
