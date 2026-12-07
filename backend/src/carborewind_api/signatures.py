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

TEMPLATE_KEY = "signature_template"
RUN_KEY = "signature_run"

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

# Carbonio's own system mailboxes never get a signature.
SYSTEM = re.compile(r"^(spam|ham|virus-quarantine)\.|^galsync", re.IGNORECASE)

DEFAULT_HTML = (
    '<p style="font-family: Arial, sans-serif; font-size: 13px; color: #333333;">'
    "<strong>{{display_name}}</strong>"
    "{{#title}}<br>{{title}}{{/title}}"
    "{{#department}}<br>{{department}}{{/department}}"
    "{{#structure}}<br>{{structure}}{{/structure}}"
    "{{#company}}<br><strong>{{company}}</strong>{{/company}}</p>"
    '<p style="font-family: Arial, sans-serif; font-size: 12px; color: #555555;">'
    "{{#phone}}Tél. : {{phone}}<br>{{/phone}}"
    "{{#mobile}}Mobile : {{mobile}}<br>{{/mobile}}"
    '<a href="mailto:{{email}}">{{email}}</a></p>'
)


@dataclass
class Template:
    name: str = "Signature officielle"  # as listed in the user's webmail preferences
    html: str = DEFAULT_HTML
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


async def load(db: AsyncSession) -> Template:
    return Template.from_json(await _get(db, TEMPLATE_KEY))


async def save(db: AsyncSession, tpl: Template) -> None:
    await _put(db, TEMPLATE_KEY, asdict(tpl))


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
    }
    path: list[str] = []
    seen: set[uuid.UUID] = set()
    unit_id = account.org_unit_id
    while unit_id is not None and unit_id in units and unit_id not in seen:
        seen.add(unit_id)
        path.append(units[unit_id].name)
        unit_id = units[unit_id].parent_id
    if path:
        values["structure"] = path[0]
        values["structure_path"] = " / ".join(reversed(path))
    return {k: v.strip() for k, v in values.items()}


def render(template: str, values: dict[str, str]) -> str:
    """Fill a cleaned template: sections first (kept or dropped), then escaped values."""

    def section(m: re.Match[str]) -> str:
        filled = bool(values.get(m.group(2)))
        keep = filled if m.group(1) == "#" else not filled
        return m.group(3) if keep else ""

    previous = None
    while previous != template:  # nested sections of different fields
        previous, template = template, SECTION.sub(section, template)
    return VARIABLE.sub(lambda m: html.escape(values.get(m.group(1), ""), quote=True), template)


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
    body = render(tpl.html, account_values(account, units))
    return Rendered(body, to_text(body))
