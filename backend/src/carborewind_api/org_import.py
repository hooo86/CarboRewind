"""Import of the structures of the organisation from a spreadsheet.

Shared by the Structures page (``POST /api/org-units/import``) and the server command
``carborewind-api org-units-update`` (dry run first, then ``--apply``).

One structure per line, matched by Code (else by the external ID). Accepted columns,
compared without accents, case or punctuation:

- Code, Nom (Name, Libellé), ID externe (ID, External ID);
- Parent (Code parent, Rattachement): code or name of the parent, ``[0] LNHC`` accepted;
  or, as in the ERP export, Parent Unité / Parent DR / Parent DG: the first one that is not
  the line itself (« Parent DG » only for a DG or a DR, since the export gives LNHC to all);
- Type (Niveau), or the yes/no columns DG? / DR? / Unité? / Antenne? (ERP export);
- Téléphone (Tél, Phone), Fax, Adresse (Address), Wilaya, Site web (Site, Web, Website).

Values are cleaned: spaces collapsed (tabs, line breaks, non-breaking spaces), the
« Adresse : » prefix dropped, « ALGER (DZ) » → « Alger ». An address that only repeats
the wilaya is left empty. A blank contact cell keeps the stored value; nothing is ever
deleted.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import OrgUnit
from .migration_tools import norm_header

KINDS = ("dg", "dr", "unit", "antenna", "other")
CONTACT_KEYS = ("phone", "fax", "address", "wilaya", "website")
CONTACT_MAX = {"phone": 100, "fax": 100, "address": 500, "wilaya": 100, "website": 255}
MAX_UNITS = 5000

HEADERS = {
    "code": "code",
    "nom": "name",
    "name": "name",
    "libelle": "name",
    "idexterne": "external_id",
    "externalid": "external_id",
    "id": "external_id",
    "telephone": "phone",
    "tel": "phone",
    "phone": "phone",
    "fax": "fax",
    "adresse": "address",
    "address": "address",
    "wilaya": "wilaya",
    "siteweb": "website",
    "site": "website",
    "web": "website",
    "website": "website",
    "parent": "parent",
    "codeparent": "parent",
    "parentcode": "parent",
    "rattachement": "parent",
    "parentunite": "parent_unit",
    "parentdr": "parent_dr",
    "parentdg": "parent_dg",
    "type": "kind",
    "niveau": "kind",
    "kind": "kind",
    # yes/no columns of an ERP export (« DR? », « Unité? »…)
    "dg": "is_dg",
    "dr": "is_dr",
    "unite": "is_unit",
    "antenne": "is_antenna",
}
FLAGS = {"is_dg": "dg", "is_dr": "dr", "is_unit": "unit", "is_antenna": "antenna"}
TRUE = frozenset({"true", "vrai", "oui", "yes", "1", "x"})
KIND_WORDS = {
    "dg": "dg",
    "directiongenerale": "dg",
    "dr": "dr",
    "directionregionale": "dr",
    "unite": "unit",
    "unit": "unit",
    "antenne": "antenna",
    "antenna": "antenna",
    "autre": "other",
    "other": "other",
}
LABELS = {
    "name": "nom",
    "kind": "type",
    "external_id": "ID externe",
    "parent": "parent",
    "phone": "téléphone",
    "fax": "fax",
    "address": "adresse",
    "wilaya": "wilaya",
    "website": "site web",
}

_SPACES = re.compile(r"\s+")
_ADDRESS_PREFIX = re.compile(r"^(adresse|address)\s*:?\s*", re.IGNORECASE)
_COUNTRY = re.compile(r"\s*\((dz|algerie|algérie)\)\s*$", re.IGNORECASE)
_REF = re.compile(r"^\[([^\]]+)\]\s*(.*)$")
# A place name alone: letters, spaces, apostrophes and dashes, at most three words.
_PLACE = re.compile(r"^[^\W\d_]+(?:['\u2019 -][^\W\d_]+){0,2}(?:\s*\([A-Za-z]+\))?$")


def infer_kind(name: str) -> str:
    """Kind of a structure from its name: « Direction Régionale Est » → dr."""
    n = norm_header(name)
    if n.startswith("directiongenerale"):
        return "dg"
    if n.startswith("directionregionale") or name.strip().upper().startswith("DR "):
        return "dr"
    if n.startswith("unite"):
        return "unit"
    if n.startswith("antenne"):
        return "antenna"
    return "other"


def clean(value: str) -> str:
    return _SPACES.sub(" ", value.replace("\xa0", " ")).strip()


def clean_wilaya(value: str) -> str:
    """« ALGER (DZ) » → « Alger » (case kept when it is not all capitals)."""
    value = _COUNTRY.sub("", clean(value))
    return value.title() if value.isupper() else value


def clean_contact(fields: dict[str, str]) -> dict[str, str]:
    """The contact cells of a line, cleaned; empty ones left out."""
    out = {k: clean(fields.get(k, "")) for k in CONTACT_KEYS}
    out["address"] = _ADDRESS_PREFIX.sub("", out["address"]).strip(" ,;")
    out["wilaya"] = clean_wilaya(out["wilaya"])
    if (
        out["address"]
        and not out["wilaya"]
        and _PLACE.match(out["address"])
        and (out["address"].isupper() or _COUNTRY.search(out["address"]))
    ):
        out["wilaya"] = clean_wilaya(out["address"])  # « BLIDA », « BOUMERDES (DZ) »
    if out["address"] and norm_header(clean_wilaya(out["address"])) in (
        norm_header(out["wilaya"]),
        "",
    ):
        out["address"] = ""  # « BLIDA » / « ALGER (DZ) »: the wilaya alone, not an address
    return {k: v[: CONTACT_MAX[k]] for k, v in out.items() if v}


def _ref_code(ref: str) -> str:
    bracket = _REF.match(ref)
    return bracket.group(1).strip() if bracket else ref


def parent_ref(fields: dict[str, str], kind: str) -> str:
    """Parent of a line: the Parent column, else Parent Unité, Parent DR, Parent DG (the
    first that is not the line itself; Parent DG only for a DG or a DR)."""
    if clean(fields.get("parent", "")):
        return clean(fields["parent"])
    code, name = fields.get("code", ""), norm_header(fields.get("name", ""))
    for col in ("parent_unit", "parent_dr", "parent_dg"):
        if col == "parent_dg" and kind not in ("dg", "dr"):
            continue
        ref = clean(fields.get(col, ""))
        if not ref:
            continue
        bracket = _REF.match(ref)
        if _ref_code(ref) == code or norm_header(bracket.group(2) if bracket else ref) == name:
            continue  # « [31] Unité Koléa » on the line of Unité Koléa
        return ref
    return ""


def line_kind(fields: dict[str, str]) -> str | None:
    """Type column, else the name, else the yes/no columns; None when the type is unknown."""
    text = fields.get("kind", "")
    if text:
        return KIND_WORDS.get(norm_header(text))
    kind = infer_kind(fields.get("name", ""))
    if kind != "other":
        return kind
    flagged = [kind for col, kind in FLAGS.items() if fields.get(col, "").lower() in TRUE]
    return flagged[0] if len(flagged) == 1 else "other"


@dataclass
class LineError:
    line: int
    message: str


@dataclass
class Report:
    created: list[str] = field(default_factory=list)
    # code → « name: 'a' → 'b' », one entry per changed field
    changes: dict[str, list[str]] = field(default_factory=dict)
    errors: list[LineError] = field(default_factory=list)
    # lines whose code is not known (only when creating is off)
    skipped: list[str] = field(default_factory=list)
    unchanged: int = 0

    def change(self, code: str, what: str, old: object, new: object) -> None:
        self.changes.setdefault(code, []).append(
            f"{LABELS.get(what, what)} : {old or '—'!s} → {new or '—'!s}"
        )


class FileShapeError(ValueError):
    """The file misses a required column or has too many lines."""


def _columns(header: list[str]) -> dict[int, str]:
    return {i: HEADERS[norm_header(v)] for i, v in enumerate(header) if norm_header(v) in HEADERS}


async def apply_rows(
    db: AsyncSession,
    rows: list[list[str]],
    *,
    create: bool = True,
    parents: bool = True,
    ignore: frozenset[str] = frozenset(),
) -> Report:
    """Create or update the structures of ``rows`` (header first) in the session.

    A line is matched by its code, else its external ID, else its name (the stored code
    then takes the code of the file when it is free).
    ``create`` False: lines that match nothing are reported in ``skipped``.
    ``parents`` False: the Parent columns are ignored (the tree is kept as it is).
    ``ignore``: codes or names of structures left out (« LNHC »): their lines are skipped
    and a parent that names them means « at the top »."""
    ignored = {norm_header(i) for i in ignore} | set(ignore)
    columns = _columns(rows[0])
    if "code" not in columns.values() or "name" not in columns.values():
        raise FileShapeError("the file needs the columns Code and Nom")
    if len(rows) > MAX_UNITS + 1:
        raise FileShapeError(f"more than {MAX_UNITS} lines")

    report = Report()
    lines: list[tuple[int, dict[str, str], str]] = []
    seen: set[str] = set()
    for number, values in enumerate(rows[1:], start=2):
        fields = {col: values[i].strip() for i, col in columns.items() if i < len(values)}
        if not any(fields.values()):
            continue
        code, name = clean(fields.get("code", "")), clean(fields.get("name", ""))
        fields["code"], fields["name"] = code, name
        if not code or not name:
            report.errors.append(LineError(number, "Code and Nom are required"))
            continue
        if len(code) > 64 or len(name) > 255:
            report.errors.append(LineError(number, "Code or Nom too long"))
            continue
        if code in seen:
            report.errors.append(LineError(number, f"code {code} repeated"))
            continue
        if code in ignored or norm_header(name) in ignored:
            continue
        kind = line_kind(fields)
        if kind is None:
            report.errors.append(LineError(number, f"unknown type {fields.get('kind')!r}"))
            continue
        seen.add(code)
        lines.append((number, fields, kind))

    units = list(await db.scalars(select(OrgUnit).with_for_update()))
    by_code = {u.code: u for u in units}
    by_external = {u.external_id: u for u in units if u.external_id}
    by_name: dict[str, OrgUnit | None] = {}
    for u in units:  # None: two structures share the name
        by_name[norm_header(u.name)] = None if norm_header(u.name) in by_name else u
    file_codes = {fields["code"] for _, fields, _ in lines}
    matched: dict[str, OrgUnit] = {}  # code of the line → structure
    for _, fields, kind in lines:
        code = fields["code"]
        external = clean(fields.get("external_id", ""))[:255] or None
        contact = clean_contact(fields)
        unit = (
            by_code.get(code)
            or (by_external.get(external) if external else None)
            or by_name.get(norm_header(fields["name"]))
        )
        # Same structure under another code (found by ID or name): it takes the file's code.
        if (
            unit is not None
            and unit.code != code
            and unit.code not in file_codes
            and code not in by_code
        ):
            report.change(code, "code", unit.code, code)
            del by_code[unit.code]
            unit.code = code
            by_code[code] = unit
        if unit is None:
            if not create:
                report.skipped.append(f"{code} {fields['name']}")
                continue
            unit = OrgUnit(
                code=code, name=fields["name"], kind=kind, external_id=external, contact=contact
            )
            db.add(unit)
            by_code[code] = unit
            matched[code] = unit
            report.created.append(code)
            continue
        matched[code] = unit
        if unit.name != fields["name"]:
            report.change(unit.code, "name", unit.name, fields["name"])
            unit.name = fields["name"]
        if unit.kind != kind:
            report.change(unit.code, "kind", unit.kind, kind)
            unit.kind = kind
        if external is not None and external != unit.external_id:
            report.change(unit.code, "external_id", unit.external_id, external)
            unit.external_id = external
        stored = dict(unit.contact or {})
        for key, value in contact.items():  # a blank cell keeps the value
            if stored.get(key) != value:
                report.change(unit.code, key, stored.get(key), value)
                stored[key] = value
        if stored != (unit.contact or {}):
            unit.contact = stored
    await db.flush()

    if parents:
        everything = list(by_code.values())
        names = {norm_header(u.name): u for u in everything}
        tree: dict[uuid.UUID, uuid.UUID | None] = {u.id: u.parent_id for u in everything}
        for number, fields, kind in lines:
            ref = parent_ref(fields, kind)
            unit = matched.get(fields["code"])
            if not ref or unit is None:
                continue
            bracket = _REF.match(ref)  # « [0] LNHC »
            if _ref_code(ref) in ignored or norm_header(bracket.group(2) if bracket else ref) in (
                ignored
            ):
                if unit.parent_id is not None:  # the ignored structure: at the top
                    old = next((u.name for u in everything if u.id == unit.parent_id), None)
                    unit.parent_id = None
                    tree[unit.id] = None
                    if unit.code not in report.created:
                        report.change(unit.code, "parent", old, "(sommet)")
                continue
            parent = (
                by_code.get(ref)
                or (by_code.get(bracket.group(1).strip()) if bracket else None)
                or names.get(norm_header(bracket.group(2) if bracket else ref))
            )
            if parent is None:
                report.errors.append(LineError(number, f"unknown parent {ref!r}"))
                continue
            if parent.id == unit.parent_id:
                continue
            previous = tree[unit.id]
            tree[unit.id] = parent.id
            if _has_cycle(tree, unit.id):
                tree[unit.id] = previous
                report.errors.append(LineError(number, f"parent {ref!r} would make a loop"))
                continue
            old = next((u.name for u in everything if u.id == unit.parent_id), None)
            unit.parent_id = parent.id
            if unit.code not in report.created:
                report.change(unit.code, "parent", old, parent.name)
        await db.flush()
    report.unchanged = len(matched) - len(report.created) - len(report.changes)
    report.errors.sort(key=lambda e: e.line)
    return report


def _has_cycle(parents: dict[uuid.UUID, uuid.UUID | None], unit_id: uuid.UUID) -> bool:
    seen = {unit_id}
    current = parents.get(unit_id)
    while current is not None:
        if current in seen:
            return True
        seen.add(current)
        current = parents.get(current)
    return False
