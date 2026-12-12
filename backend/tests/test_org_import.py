"""Cleaning of the structure lines of an ERP export (no database)."""

from __future__ import annotations

from carborewind_api.org_import import clean_contact, clean_wilaya, line_kind


def test_clean_contact() -> None:
    assert clean_contact(
        {
            "phone": "044 34 53\xa056",
            "fax": "",
            "address": "Adresse :  Zone industriel bp 359 Djelfa\t\t\n",
            "wilaya": "DJELFA (DZ)",
        }
    ) == {"phone": "044 34 53 56", "address": "Zone industriel bp 359 Djelfa", "wilaya": "Djelfa"}
    # the wilaya alone is not an address
    assert clean_contact({"address": "BLIDA", "wilaya": "BLIDA (DZ)"}) == {"wilaya": "Blida"}
    assert clean_contact({"address": "BOUMERDES (DZ)", "wilaya": "BOUMERDES (DZ)"}) == {
        "wilaya": "Boumerdes"
    }
    assert clean_contact({"address": "Siege Social : Ain naadja"})["address"] == (
        "Siege Social : Ain naadja"
    )
    assert clean_wilaya("M'SILA (DZ)") == "M'Sila"
    assert clean_wilaya("Oum El Bouaghi") == "Oum El Bouaghi"


def test_line_kind() -> None:
    flags = {"is_dg": "False", "is_dr": "True", "is_unit": "False", "is_antenna": "False"}
    # the name wins over a wrong flag
    assert line_kind({"name": "Direction Générale", **flags}) == "dg"
    assert line_kind({"name": "LNHC", **flags, "is_dr": "False", "is_dg": "True"}) == "dg"
    assert line_kind({"name": "Siège", **flags}) == "dr"
    assert line_kind({"name": "Siège"}) == "other"
    assert line_kind({"name": "Unité Koléa", "kind": "Antenne"}) == "antenna"
    assert line_kind({"name": "x", "kind": "Bureau"}) is None


def test_parent_ref() -> None:
    from carborewind_api.org_import import parent_ref

    unit = {
        "code": "31",
        "name": "Unité Koléa",
        "parent_unit": "[31] Unité Koléa",
        "parent_dr": "[4] Direction Régionale Centre",
        "parent_dg": "[0] LNHC",
    }
    assert parent_ref(unit, "unit") == "[4] Direction Régionale Centre"
    antenna = {**unit, "code": "36", "name": "Antenne Blida", "parent_unit": "[31] Unité Koléa"}
    assert parent_ref(antenna, "antenna") == "[31] Unité Koléa"
    dr = {"code": "4", "parent_unit": "[4] x", "parent_dr": "[4] x", "parent_dg": "[0] LNHC"}
    assert parent_ref(dr, "dr") == "[0] LNHC"
    # « Parent DG » alone (LNHC on every line of the export) does not move a unit
    assert parent_ref({"code": "31", "parent_dg": "[0] LNHC"}, "unit") == ""
    assert parent_ref({"code": "0", "name": "LNHC", "parent_dg": "[0] LNHC"}, "dg") == ""
    assert parent_ref({"code": "36", "parent": "31", "parent_unit": "[2] y"}, "antenna") == "31"


def test_place_name_is_the_wilaya() -> None:
    assert clean_contact({"address": "BLIDA"}) == {"wilaya": "Blida"}
    assert clean_contact({"address": "TEBESSA\n"}) == {"wilaya": "Tebessa"}
    assert clean_contact({"address": "Cité 300 log"}) == {"address": "Cité 300 log"}
    assert clean_contact({"address": "Media"}) == {"address": "Media"}
