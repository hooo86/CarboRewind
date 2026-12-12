"""Mail traffic watcher: a thread of the agent, independent of the job loop.

Every minute it reads the new MTA log lines, sends the hourly counters to the server and
applies the account actions the server answers with (lock a mailbox that went over a
sending limit, unlock it on request). Running beside the job loop matters: a spamming
account must be stopped within minutes, even while a long backup is running.
"""

from __future__ import annotations

import logging
import re
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .api_client import AgentApi, ApiError
from .authlog import AuthAggregator
from .carbonio import CarbonioClient, SoapFaultError
from .maillog import Aggregator, LogReader, first_existing, load_state, save_state
from .ops import Ops, OpsError

log = logging.getLogger(__name__)
STATUSES = {"lock": "locked", "close": "closed", "unlock": "active"}
DEFAULT_NEW = "zimbraPrefDefaultSignatureId"
DEFAULT_REPLY = "zimbraPrefForwardReplySignatureId"
MAX_SIGNATURE = 1_000_000
# Attributes a mailbox created from CarboRewind may carry (the server sends nothing else).
CREATE_ATTRS = frozenset(
    {
        "givenName",
        "sn",
        "displayName",
        "title",
        "company",
        "ou",
        "employeeNumber",
        "telephoneNumber",
        "mobile",
        "street",
        "postalCode",
        "l",
        "st",
        "co",
        "description",
        "zimbraNotes",
        "zimbraMailQuota",
        "zimbraPrefLocale",
        "zimbraHideInGal",
    }
)
# A modification never touches the quota (its own action) nor the password.
MODIFY_ATTRS = CREATE_ATTRS - {"zimbraMailQuota"}


def apply_signature(carbonio: CarbonioClient, account_id: str, spec: dict[str, Any]) -> str:
    """Set (create or replace) or remove the signature of that name in the mailbox; returns
    what was done. With ``keep_personal``, a default the user set on a signature of their own
    is left alone ("kept personal default")."""
    name = str(spec["name"]).strip()
    if not 1 <= len(name) <= 100:
        raise ValueError("bad signature name")
    op = spec.get("op")
    if op not in ("set", "remove"):
        raise ValueError(f"unknown signature operation {op!r}")
    signatures = carbonio.get_signatures(account_id)
    mine = next(
        (x for x in signatures if str(x.get("name", "")).strip().lower() == name.lower()), None
    )
    prefs = carbonio.get_prefs(account_id, [DEFAULT_NEW, DEFAULT_REPLY])
    if op == "remove":
        if mine is None:
            return "no signature of that name"
        clear = {p: "" for p in (DEFAULT_NEW, DEFAULT_REPLY) if prefs.get(p) == mine["id"]}
        if clear:
            carbonio.modify_prefs(account_id, clear)
        carbonio.delete_signature(account_id, str(mine["id"]))
        return "removed"
    body, text = str(spec["html"]), str(spec["text"])
    if len(body) > MAX_SIGNATURE or len(text) > MAX_SIGNATURE:
        raise ValueError("signature too long")
    sig_id = carbonio.save_signature(
        account_id, name, body, text, str(mine["id"]) if mine else None
    )
    # The user's own signatures: not this one, nor another one set from CarboRewind.
    managed = {str(n).strip().lower() for n in spec.get("managed") or []}
    others = {
        str(x["id"]) for x in signatures if str(x.get("name", "")).strip().lower() not in managed
    } - {sig_id}
    change: dict[str, str] = {}
    kept: list[str] = []
    for pref, label in ((DEFAULT_NEW, "new"), (DEFAULT_REPLY, "reply")):
        if not spec.get(label):
            continue
        current = prefs.get(pref, "")
        if current == sig_id:
            continue
        if spec.get("keep_personal", True) and current in others:
            kept.append(label)
            continue
        change[pref] = sig_id
    if change:
        carbonio.modify_prefs(account_id, change)
    done = "updated" if mine else "created"
    return f"kept personal default ({', '.join(kept)}); {done}" if kept else done


class MailMonitor:
    def __init__(
        self,
        api: AgentApi,
        carbonio: CarbonioClient,
        log_paths: list[Path],
        state_file: Path,
        *,
        interval: float = 60.0,
        refresh_every: int = 10,
        protected: set[str] | None = None,
        mailbox_log: Path | None = None,
        ops: Ops | None = None,
    ) -> None:
        self.ops = ops
        self._api = api
        self._carbonio = carbonio
        self._paths = log_paths
        self._state_file = state_file
        self._interval = interval
        self._refresh_every = refresh_every
        # Never locked from here: the agent's own Carbonio admin account (locking it would
        # cut CarboRewind off from Carbonio).
        self._protected = {p.lower() for p in protected or set()}
        self._ticks = 0
        self._filter_dirty = True
        self.agg = Aggregator()
        path = first_existing(log_paths) or log_paths[0]
        self.reader = LogReader(path)
        # Failed logins and IPs blocked by Carbonio (mailbox log + SASL lines of the MTA log).
        self.auth = AuthAggregator()
        self.mailbox_reader = LogReader(mailbox_log) if mailbox_log else None
        self._mailbox_denied = False
        extra = load_state(state_file, self.reader, self.agg)
        if self.mailbox_reader is not None:
            self.mailbox_reader.restore(extra.get("mailbox_reader") or {})
        self.auth.restore(extra.get("auth") or {})
        self.auth.dirty = set(extra.get("auth_dirty") or [])

    def mailbox_status(self) -> dict[str, Any] | None:
        """Whether mailbox.log can be read, shown in the interface."""
        if self.mailbox_reader is None:
            return None
        path = self.mailbox_reader.path
        return {
            "path": str(path),
            "exists": path.exists(),
            "readable": path.exists() and not self._mailbox_denied,
        }

    def _read_mailbox(self) -> list[str]:
        if self.mailbox_reader is None:
            return []
        try:
            lines = self.mailbox_reader.read_new()
        except PermissionError:
            if not self._mailbox_denied:
                log.warning(
                    "cannot read %s (add the carborewind user to the zextras group): "
                    "failed logins and blocked IPs are not reported",
                    self.mailbox_reader.path,
                )
            self._mailbox_denied = True
            return []
        self._mailbox_denied = False
        return lines

    def refresh_addresses(self) -> None:
        local: dict[str, str] = {}
        for account in self._carbonio.iter_accounts():
            name = account.name.lower()
            local[name] = name
            for alias in account.attrs.get("zimbraMailAlias", []):
                local.setdefault(alias.lower(), name)
        self.agg.local = local

    def tick(self, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(UTC)
        if self._ticks % self._refresh_every == 0 or not self.agg.local:
            try:
                self.refresh_addresses()
            except SoapFaultError as exc:
                log.warning("cannot list accounts for mail statistics: %s", exc)
        login_filter = None
        if self._ticks % self._refresh_every == 0 or self._filter_dirty:
            try:
                login_filter = self._carbonio.login_filter()
                self._filter_dirty = False
            except SoapFaultError as exc:
                log.warning("cannot read the invalid login filter settings: %s", exc)
        self._ticks += 1
        path = first_existing(self._paths)
        if path is not None and path != self.reader.path:
            self.reader = LogReader(path)
        lines = self.reader.read_new() if path is not None else []
        for line in lines:
            self.agg.feed(line, now)
            self.auth.feed_mta(line, now)
        for line in self._read_mailbox():
            self.auth.feed_mailbox(line)
        self.agg.prune(now)
        self.auth.prune(now)
        answer = self._api.mail_stats(
            self.agg.payload(),
            str(path) if path else None,
            self.auth.payload(),
            self.mailbox_status(),
            login_filter,
        )
        self.agg.dirty.clear()
        self.auth.dirty.clear()
        self._state_file.parent.mkdir(parents=True, exist_ok=True)
        save_state(
            self._state_file,
            self.reader,
            self.agg,
            {
                "mailbox_reader": self.mailbox_reader.state() if self.mailbox_reader else {},
                "auth": self.auth.to_json(),
                "auth_dirty": sorted(self.auth.dirty),
            },
        )
        for action in answer.get("actions", []):
            self.apply(action)
        for action in answer.get("ip_actions", []):
            self.apply_ip(action)
        if isinstance(answer.get("blocklist"), dict):
            self.apply_blocklist(answer["blocklist"])
        if isinstance(answer.get("trustlist"), dict):
            self.apply_blocklist(answer["trustlist"], trust=True)
        return {"lines": len(lines), "actions": len(answer.get("actions", []))}

    def apply_blocklist(self, data: dict[str, Any], *, trust: bool = False) -> None:
        """Blocked senders (``amavisBlacklistSender`` of every local domain), or trusted ones
        (``amavisWhitelistSender``) with ``trust``."""
        attr = "amavisWhitelistSender" if trust else "amavisBlacklistSender"
        valid = re.compile(r"^[^\s@<>,;]*@[a-z0-9.-]+\.[a-z]{2,63}$")
        add = [str(v) for v in data.get("add", []) if valid.match(str(v))]
        remove = [str(v) for v in data.get("remove", []) if valid.match(str(v))]
        domains = sorted({a.rpartition("@")[2] for a in self.agg.local if "@" in a})
        done: list[str] = []
        error = None if domains else "no local domain known yet"
        for name in domains:
            try:
                domain_id = self._carbonio.domain_id(name)
                if domain_id is None:
                    continue  # an alias address of a domain Carbonio does not hold
                self._carbonio.update_sender_list(domain_id, attr, add, remove)
                done.append(name)
            except SoapFaultError as exc:
                error = f"{name}: {exc.code}: {exc}"[:500]
                break
        log.warning(
            "%s senders revision %s applied to %s (%s)",
            "trusted" if trust else "blocked",
            data.get("revision"),
            ", ".join(done) or "-",
            error or "ok",
        )
        report = self._api.trustlist_done if trust else self._api.blocklist_done
        report(int(data.get("revision") or 0), done, error)

    def apply_ip(self, action: dict[str, Any]) -> None:
        """Trust (never block) or untrust an address in Carbonio's login filter."""
        error = None
        kind, ip = action.get("action"), str(action.get("ip", ""))
        if kind not in ("trust", "untrust"):
            error = f"unknown action {kind!r}"
        else:
            try:
                self._carbonio.set_trusted_ip(ip, kind == "trust")
                log.warning("address %s %sed in the invalid login filter", ip, kind)
            except SoapFaultError as exc:
                error = f"{exc.code}: {exc}"[:500]
            # Carbonio reads the trusted addresses when the mailbox service starts: restart
            # it when asked, so that the change applies at once (1-2 minutes of downtime).
            if error is None and action.get("restart_mailbox"):
                if self.ops is None:
                    error = f"{kind}ed, but the mailbox service restart is not available"
                else:
                    try:
                        self.ops.restart_mailbox()
                        log.warning("mailbox service restart asked after %s of %s", kind, ip)
                    except (OSError, OpsError) as exc:
                        error = f"{kind}ed, but the restart could not be asked: {exc}"[:500]
        self._filter_dirty = True  # report the new list on the next pass
        self._api.ip_action_done(str(action["id"]), error)

    def apply(self, action: dict[str, Any]) -> None:
        kind = str(action.get("action"))
        status = STATUSES.get(kind)
        error = None
        protected = str(action.get("email", "")).lower() in self._protected
        if kind == "signature":
            note = None
            try:
                note = apply_signature(
                    self._carbonio, str(action["carbonio_id"]), dict(action["signature"])
                )
                log.info("account %s: signature %s", action.get("email"), note)
            except (KeyError, TypeError, ValueError) as exc:
                error = f"invalid signature request: {exc}"[:500]
            except SoapFaultError as exc:
                error = f"{exc.code}: {exc.reason}"[:500]
            self._api.mail_action_done(str(action["id"]), error, note)
            return
        if kind == "quota":
            try:
                value = int(action["value"])
                self._carbonio.set_quota(str(action["carbonio_id"]), value)
                log.warning("account %s quota set to %s bytes", action.get("email"), value)
            except (KeyError, TypeError, ValueError) as exc:
                error = f"invalid quota: {exc}"[:500]
            except SoapFaultError as exc:
                error = f"{exc.code}: {exc}"[:500]
            self._api.mail_action_done(str(action["id"]), error)
            return
        if kind == "password":
            if protected:
                error = "protected account (used by CarboRewind itself): password not changed"
            else:
                try:
                    password = str(action["password"])
                    if not 1 <= len(password) <= 128:
                        raise ValueError("bad length")
                    self._carbonio.set_password(
                        str(action["carbonio_id"]),
                        password,
                        must_change=bool(action.get("must_change", True)),
                    )
                    # Never the password itself in the logs.
                    log.warning("account %s: password reset", action.get("email"))
                except (KeyError, TypeError, ValueError):
                    error = "invalid password request"
                except SoapFaultError as exc:
                    error = f"{exc.code}: {exc.reason}"[:500]
                finally:
                    action.pop("password", None)
            self._api.mail_action_done(str(action["id"]), error)
            return
        if kind == "create":
            self._create(action)
            return
        if kind == "modify":
            self._modify(action)
            return
        if kind == "delete":
            if protected:
                error = "protected account (used by CarboRewind itself): not deleted"
            else:
                try:
                    self._carbonio.delete_account(str(action["carbonio_id"]))
                    log.warning("account %s deleted: %s", action.get("email"), action.get("reason"))
                except SoapFaultError as exc:
                    error = f"{exc.code}: {exc}"[:500]
            self._api.mail_action_done(str(action["id"]), error)
            return
        if status is None:
            error = f"unknown action {action.get('action')!r}"
        elif status in ("locked", "closed") and protected:
            error = "protected account (used by CarboRewind itself): not locked"
        else:
            try:
                self._carbonio.set_account_status(str(action["carbonio_id"]), status)
                log.warning(
                    "account %s set to %s: %s", action.get("email"), status, action.get("reason")
                )
            except SoapFaultError as exc:
                error = f"{exc.code}: {exc}"[:500]
        self._api.mail_action_done(str(action["id"]), error)

    def _create(self, action: dict[str, Any]) -> None:
        """New mailbox asked from CarboRewind (creation form): reports its zimbraId."""
        error = note = None
        try:
            spec = dict(action["create"])
            password = str(action["password"])
            if not 1 <= len(password) <= 128:
                raise ValueError("bad password length")
            attrs = {
                k: str(v)
                for k, v in dict(spec.get("attrs") or {}).items()
                if k in CREATE_ATTRS and v not in (None, "")
            }
            must_change = action.get("must_change", True)
            attrs["zimbraPasswordMustChange"] = "TRUE" if must_change else "FALSE"
            if cos := spec.get("cos"):
                cos_id = self._carbonio.cos_id(str(cos))
                if cos_id is None:
                    raise ValueError(f"unknown class of service {cos!r}")
                attrs["zimbraCOSId"] = cos_id
            note = self._carbonio.create_account(str(action["email"]), password, attrs)
            log.warning("account %s created", action.get("email"))
        except (KeyError, TypeError, ValueError) as exc:
            error = f"invalid creation request: {exc}"[:500]
        except SoapFaultError as exc:
            error = f"{exc.code}: {exc.reason}"[:500]
        finally:
            action.pop("password", None)  # never kept nor logged
        self._api.mail_action_done(str(action["id"]), error, note)

    def _modify(self, action: dict[str, Any]) -> None:
        """Name, profile, class of service or language changed from CarboRewind."""
        error = None
        try:
            spec = dict(action["modify"])
            attrs = {
                k: "" if v is None else str(v)
                for k, v in dict(spec.get("attrs") or {}).items()
                if k in MODIFY_ATTRS
            }
            if "cos" in spec:
                cos = str(spec["cos"] or "")
                cos_id = self._carbonio.cos_id(cos) if cos else ""
                if cos_id is None:
                    raise ValueError(f"unknown class of service {cos!r}")
                attrs["zimbraCOSId"] = cos_id
            self._carbonio.modify_account(str(action["carbonio_id"]), attrs)
            log.warning("account %s modified: %s", action.get("email"), ", ".join(sorted(attrs)))
        except (KeyError, TypeError, ValueError) as exc:
            error = f"invalid modification request: {exc}"[:500]
        except SoapFaultError as exc:
            error = f"{exc.code}: {exc.reason}"[:500]
        self._api.mail_action_done(str(action["id"]), error)

    enabled = True  # Settings → Agent can turn the watcher off and on again

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            try:
                if self.enabled:
                    self.tick()
            except (ApiError, SoapFaultError, OSError) as exc:
                log.error("mail statistics failed: %s", exc)
            except Exception:  # never let the watcher die silently
                log.exception("mail statistics crashed")
            if stop.wait(self._interval):
                break
