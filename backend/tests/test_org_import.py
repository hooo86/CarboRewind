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
