"""E-mail signatures set on many mailboxes at once (menu Signatures).

The administrator writes one HTML template with fields such as ``{{display_name}}`` or
``{{title}}`` taken from Carbonio (the inventory keeps them), and sections
``{{#phone}}Tél. : {{phone}}{{/phone}}`` kept only when the field has a value. The
template is cleaned on save (an allow-list of tags and attributes: no script, no event
handler, links only ``http(s)``, ``mailto:`` and ``tel:``), each field value is escaped, and
a plain-text version is derived for clients that do not show HTML.

Applying queues one ``signature`` account action per mailbox; the agent creates or updates
the signature of that name in the mailbox (``CreateSignatureRequest`` /
``ModifySignatureRequest`` as the account) and makes it the default for new messages and
replies, unless the user already chose a signature of their own (option).
"""

from __future__ import annotations

import html
import re
import uuid
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import Account, AppSetting, OrgUnit

TEMPLATE_KEY = "signature_template"  # the single template of the first version
TEMPLATES_KEY = "signature_templates"
RUN_KEY = "signature_run"
MAX_TEMPLATES = 50
MAX_LOGO = 400_000  # characters of an embedded (data:) logo

# Field -> label (French, as shown in the interface).
FIELDS: dict[str, str] = {
    "display_name": "Nom affiché",
    "first_name": "Prénom",
    "last_name": "Nom",
    "email": "Adresse e-mail",
    "title": "Fonction",
    "company": "Société",
    "department": "Service",
    "phone": "Téléphone",
    "mobile": "Mobile",
    "street": "Adresse",
    "postal_code": "Code postal",
    "city": "Ville",
    "state": "Wilaya / région",
    "country": "Pays",
    "structure": "Structure",
    "structure_path": "Structure (chemin complet)",
    "structure_phone": "Téléphone de la structure",
    "structure_fax": "Fax de la structure",
    "structure_address": "Adresse de la structure",
    "structure_website": "Site web de la structure",
    "structure_wilaya": "Wilaya de la structure",
    "structure_location": "Adresse et wilaya de la structure",
    "logo": "Logo",
}
PROFILE = (
    "title",
    "company",
    "department",
    "phone",
    "mobile",
    "street",
    "postal_code",
    "city",
    "state",
    "country",
)
CONTACT = ("phone", "fax", "address", "wilaya", "website")

# Carbonio's own system mailboxes never get a signature.
SYSTEM = re.compile(r"^(spam|ham|virus-quarantine)\.|^galsync", re.IGNORECASE)

_LABEL = 'style="color: #7f7f7f;"'
DEFAULT_HTML = (
    '<table cellpadding="0" cellspacing="0" border="0" '
    'style="font-family: Calibri, Arial, sans-serif; font-size: 13px; color: #222222;">'
    "<tr>"
    '{{#logo}}<td valign="middle" style="padding-right: 16px;">{{logo}}</td>{{/logo}}'
    '<td valign="middle">'
    '<div style="font-size: 17px; font-weight: bold; color: #222222;">{{display_name}}</div>'
    "{{#title}}"
    '<div style="font-size: 14px; font-weight: bold; color: #8b4513; padding: 2px 0;">'
    "{{title}}</div>{{/title}}"
    "<div>"
    f"{{{{#structure_fax}}}}<span {_LABEL}>Fax.</span> {{{{structure_fax}}}}&nbsp;&nbsp; "
    "{{/structure_fax}}"
    f"{{{{#phone}}}}<span {_LABEL}>Tél.</span> {{{{phone}}}}&nbsp;&nbsp; {{{{/phone}}}}"
    f"{{{{^phone}}}}{{{{#structure_phone}}}}<span {_LABEL}>Tél.</span> "
    "{{structure_phone}}&nbsp;&nbsp; {{/structure_phone}}{{/phone}}"
    f"{{{{#mobile}}}}<span {_LABEL}>Mob.</span> {{{{mobile}}}}{{{{/mobile}}}}"
    "</div>"
    "<div>"
    f"{{{{#structure_website}}}}<span {_LABEL}>Web.</span> "
    '<a href="https://{{structure_website}}" style="color: #1f5fbf;">{{structure_website}}</a>'
    "&nbsp;&nbsp; {{/structure_website}}"
    f"<span {_LABEL}>email :</span> "
    '<a href="mailto:{{email}}" style="color: #1f5fbf;">{{email}}</a>'
    "</div>"
    f"{{{{#structure_location}}}}<div><span {_LABEL}>Adresse.</span> {{{{structure_location}}}}"
    "</div>{{/structure_location}}"
    "</td></tr></table>"
)


@dataclass
class Template:
    id: str = ""
    name: str = "Signature officielle"  # as listed in the user's webmail preferences
    html: str = DEFAULT_HTML
    logo: str = ""  # https:// address or embedded data:image/…;base64,…
    logo_width: int = 110
    set_new: bool = True  # default signature of new messages
    set_reply: bool = True  # default signature of replies and forwards
    keep_personal: bool = True  # leave the default alone when the user chose their own
    max_length: int = 10240  # Carbonio's zimbraMailSignatureMaxLength

    @classmethod
    def from_json(cls, data: dict[str, Any] | None) -> Template:
        out = cls()
        for key, value in (data or {}).items():
            if hasattr(out, key):
                setattr(out, key, value)
        if not out.id:
            out.id = uuid.uuid4().hex
        return out


async def _get(db: AsyncSession, key: str) -> dict[str, Any] | None:
    row = await db.get(AppSetting, key)
    return row.value if row else None


async def _put(db: AsyncSession, key: str, value: dict[str, Any]) -> None:
    await db.execute(
        insert(AppSetting)
        .values(key=key, value=value, updated_at=func.now())
        .on_conflict_do_update(
            index_elements=["key"], set_={"value": value, "updated_at": func.now()}
        )
    )


async def load_all(db: AsyncSession) -> list[Template]:
    """The templates; the first time, the single template of the first version (or the
    default one)."""
    stored = await _get(db, TEMPLATES_KEY)
    if stored is not None:
        return [Template.from_json(t) for t in stored.get("items", [])]
    old = await _get(db, TEMPLATE_KEY)
    return [Template.from_json(old)]


async def save_all(db: AsyncSession, templates: list[Template]) -> None:
    await _put(db, TEMPLATES_KEY, {"items": [asdict(t) for t in templates]})


async def last_run(db: AsyncSession) -> dict[str, Any] | None:
    return await _get(db, RUN_KEY)


async def save_run(db: AsyncSession, run: dict[str, Any]) -> None:
    await _put(db, RUN_KEY, run)


# ------------------------------------------------------------------ cleaning the template

ALLOWED_TAGS = {
    "a", "b", "big", "blockquote", "br", "center", "div", "em", "font", "h1", "h2", "h3",
    "h4", "hr", "i", "img", "li", "ol", "p", "small", "span", "strong", "sub", "sup",
    "table", "tbody", "td", "th", "thead", "tr", "u", "ul",
}  # fmt: skip
VOID_TAGS = {"br", "hr", "img"}
DROP_CONTENT = {"script", "style", "iframe", "object", "embed", "noscript", "template", "svg"}
ALLOWED_ATTRS = {
    "align", "alt", "bgcolor", "border", "cellpadding", "cellspacing", "color", "colspan",
    "face", "height", "href", "rowspan", "size", "src", "style", "target", "title",
    "valign", "width",
}  # fmt: skip
HREF = re.compile(r"^(https?://|mailto:|tel:)", re.IGNORECASE)
SRC = re.compile(r"^(https?://|cid:|data:image/(png|jpe?g|gif);base64,)", re.IGNORECASE)
BAD_STYLE = re.compile(r"expression|javascript|url\s*\(|@import|behavior", re.IGNORECASE)


class _Cleaner(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.removed: list[str] = []
        self._skip = 0
        self._open: list[str] = []

    def _drop(self, what: str) -> None:
        if what not in self.removed:
            self.removed.append(what)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in DROP_CONTENT:
            if tag not in VOID_TAGS:
                self._skip += 1
            self._drop(f"<{tag}>")
            return
        if self._skip:
            return
        if tag not in ALLOWED_TAGS:
            self._drop(f"<{tag}>")
            return
        kept: list[str] = []
        for name, value in attrs:
            value = value or ""
            if name not in ALLOWED_ATTRS:
                self._drop(f"{name}=")
                continue
            if name == "href" and not HREF.match(value.strip()):
                self._drop(f"href={value[:40]}")
                continue
            if name == "src" and not SRC.match(value.strip()):
                self._drop(f"src={value[:40]}")
                continue
            if name == "style" and BAD_STYLE.search(value):
                self._drop("style=")
                continue
            if name == "target" and value != "_blank":
                continue
            kept.append(f' {name}="{html.escape(value, quote=True)}"')
        self.out.append(f"<{tag}{''.join(kept)}>")
        if tag not in VOID_TAGS:
            self._open.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS and self._open and self._open[-1] == tag:
            self._open.pop()
            self.out.append(f"</{tag}>")

    def handle_endtag(self, tag: str) -> None:
        if tag in DROP_CONTENT:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip or tag not in ALLOWED_TAGS or tag in VOID_TAGS:
            return
        if tag in self._open:
            while self._open:
                last = self._open.pop()
                self.out.append(f"</{last}>")
                if last == tag:
                    break

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.out.append(html.escape(data, quote=False))

    def handle_comment(self, data: str) -> None:
        pass

    def result(self) -> str:
        self.close()
        while self._open:
            self.out.append(f"</{self._open.pop()}>")
        return "".join(self.out)


def clean(source: str) -> tuple[str, list[str]]:
    """Template HTML reduced to the allow-list, and what was removed."""
    cleaner = _Cleaner()
    cleaner.feed(source)
    return cleaner.result(), cleaner.removed


SECTION = re.compile(r"\{\{([#^])(\w+)\}\}(.*?)\{\{/\2\}\}", re.DOTALL)
VARIABLE = re.compile(r"\{\{\s*(\w+)\s*\}\}")
MARKER = re.compile(r"\{\{\s*[#^/]?\s*(\w+)\s*\}\}")


def unknown_fields(template: str) -> list[str]:
    return sorted({name for name in MARKER.findall(template) if name not in FIELDS})


# ------------------------------------------------------------------ rendering


def account_values(account: Account, units: dict[uuid.UUID, OrgUnit]) -> dict[str, str]:
    profile = account.profile or {}
    first, last = account.first_name or "", account.last_name or ""
    values = {
        "display_name": account.display_name
        or f"{first} {last}".strip()
        or account.email.partition("@")[0],
        "first_name": first,
        "last_name": last,
        "email": account.email,
        **{name: str(profile.get(name) or "") for name in PROFILE},
        "structure": "",
        "structure_path": "",
        **{f"structure_{k}": "" for k in CONTACT},
        "structure_location": "",
    }
    chain: list[OrgUnit] = []  # the account's structure, then the ones above it
    seen: set[uuid.UUID] = set()
    unit_id = account.org_unit_id
    while unit_id is not None and unit_id in units and unit_id not in seen:
        seen.add(unit_id)
        chain.append(units[unit_id])
        unit_id = units[unit_id].parent_id
    if chain:
        values["structure"] = chain[0].name
        values["structure_path"] = " / ".join(u.name for u in reversed(chain))
        for key in ("phone", "fax", "website"):  # the nearest structure that has it
            found = next((str(u.contact[key]) for u in chain if (u.contact or {}).get(key)), "")
            values[f"structure_{key}"] = found
        # Address and wilaya go together: an antenna with only its wilaya does not take
        # the street of its direction.
        place = next(
            (
                u.contact
                for u in chain
                if (u.contact or {}).get("address") or (u.contact or {}).get("wilaya")
            ),
            {},
        )
        values["structure_address"] = str(place.get("address") or "").strip()
        values["structure_wilaya"] = str(place.get("wilaya") or "").strip()
        values["structure_location"] = ", ".join(
            v for v in (values["structure_address"], values["structure_wilaya"]) if v
        )
    website = values["structure_website"].strip()
    values["structure_website"] = re.sub(r"^https?://", "", website, flags=re.I).rstrip("/")
    return {k: v.strip() for k, v in values.items()}


def logo_html(tpl: Template) -> str:
    if not tpl.logo:
        return ""
    width = max(16, min(int(tpl.logo_width or 110), 600))
    src = html.escape(tpl.logo, quote=True)
    return f'<img src="{src}" alt="Logo" width="{width}" style="display: block; border: 0;">'


def valid_logo(value: str) -> bool:
    value = value.strip()
    return not value or (
        len(value) <= MAX_LOGO
        and bool(re.match(r"^(https://|data:image/(png|jpe?g|gif);base64,)", value, re.I))
        and not re.search(r"[\s\"'<>]", value)
    )


def render(template: str, values: dict[str, str], raw: dict[str, str] | None = None) -> str:
    """Fill a cleaned template: sections first (kept or dropped), then escaped values;
    ``raw`` fields (the logo) are inserted as built here, not escaped."""
    raw = raw or {}
    values = {**values, **{k: v for k, v in raw.items() if v}}

    def section(m: re.Match[str]) -> str:
        filled = bool(values.get(m.group(2)))
        keep = filled if m.group(1) == "#" else not filled
        return m.group(3) if keep else ""

    previous = None
    while previous != template:  # nested sections of different fields
        previous, template = template, SECTION.sub(section, template)
    return VARIABLE.sub(
        lambda m: (
            raw[m.group(1)]
            if m.group(1) in raw
            else html.escape(values.get(m.group(1), ""), quote=True)
        ),
        template,
    )


TEXT_BREAK = frozenset({"br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "table", "hr"})


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("br", "hr"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in TEXT_BREAK:
            self.parts.append("\n")
        elif tag == "td":
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        self.parts.append(re.sub(r"\s+", " ", data))


def to_text(rendered: str) -> str:
    parser = _Text()
    parser.feed(rendered)
    parser.close()
    lines = [line.strip() for line in "".join(parser.parts).splitlines()]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


@dataclass
class Rendered:
    html: str
    text: str

    @property
    def length(self) -> int:
        return max(len(self.html), len(self.text))


def for_account(tpl: Template, account: Account, units: dict[uuid.UUID, OrgUnit]) -> Rendered:
    body = render(tpl.html, account_values(account, units), {"logo": logo_html(tpl)})
    return Rendered(body, to_text(body))
