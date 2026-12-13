import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { OrgTree } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { orderTree, orgAccountsUrl } from "../utils/org";
import { useLoad } from "./common";
import { setLanguage, type Language } from "../i18n";
import { savedTheme, setTheme, type Theme } from "../theme";
import { Icon, type IconName } from "./Icon";
import { Logo } from "./Logo";
import { AgentSignal, NotificationCenter } from "./NotificationCenter";

export function LanguageSelect() {
  const { t, i18n } = useTranslation();
  return (
    <label className="lang">
      <span className="sr-only">{t("language")}</span>
      <select
        aria-label={t("language")}
        value={i18n.language}
        onChange={(e) => setLanguage(e.target.value as Language)}
      >
        <option value="fr">FR</option>
        <option value="en">EN</option>
      </select>
    </label>
  );
}

const ROLE_ORDER = [
  "super_admin",
  "domain_admin",
  "restore_operator",
  "viewer",
  "entity_admin",
] as const;

/** Account menu at the top right: identity, language, theme, account, settings, sign out. */
function UserMenu() {
  const { t, i18n } = useTranslation();
  const { user, logout, canManageSettings } = useAuth();
  const [open, setOpen] = useState(false);
  const [theme, setThemeState] = useState<Theme>(savedTheme);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent) {
        if (event.key === "Escape") setOpen(false);
      } else if (box.current && !box.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);

  const name = user?.display_name ?? user?.username ?? "";
  const initials = name
    .split(/\s+/)
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
  const roles = new Set((user?.roles ?? []).map((r) => r.role));
  const role = ROLE_ORDER.find((r) => roles.has(r));
  const pickTheme = (value: Theme) => {
    setThemeState(value);
    setTheme(value);
  };

  return (
    <div className="user-menu" ref={box}>
      <button
        type="button"
        className="user-button"
        aria-haspopup="true"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="avatar" aria-hidden="true">
          {initials || "?"}
        </span>
        <span className="who-name">{name}</span>
        <span className="chevron" aria-hidden="true">
          <Icon name="expand" size={18} />
        </span>
      </button>
      {open && (
        <div
          className="user-panel"
          role="dialog"
          aria-label={t("nav.userMenu")}
        >
          <div className="user-head">
            <span className="avatar large" aria-hidden="true">
              {initials || "?"}
            </span>
            <div>
              <strong>{name}</strong>
              {role && <p className="muted small">{t(`users.role.${role}`)}</p>}
            </div>
          </div>
          <div className="user-section">
            <span className="user-label">{t("language")}</span>
            <div className="segmented" role="group" aria-label={t("language")}>
              {(["fr", "en"] as Language[]).map((lang) => (
                <button
                  key={lang}
                  type="button"
                  aria-pressed={i18n.language === lang}
                  onClick={() => setLanguage(lang)}
                >
                  {lang === "fr" ? "Français" : "English"}
                </button>
              ))}
            </div>
          </div>
          <div className="user-section">
            <span className="user-label">{t("theme.label")}</span>
            <div
              className="segmented"
              role="group"
              aria-label={t("theme.label")}
            >
              {(["light", "dark", "system"] as Theme[]).map((value) => (
                <button
                  key={value}
                  type="button"
                  aria-pressed={theme === value}
                  onClick={() => pickTheme(value)}
                >
                  {t(`theme.${value}`)}
                </button>
              ))}
            </div>
          </div>
          <div className="user-links">
            <Link to="/me" onClick={() => setOpen(false)}>
              <Icon name="policy" />
              <span className="grow">{t("nav.security")}</span>
              <span className={`badge ${user?.totp_enabled ? "ok" : "warn"}`}>
                {t(user?.totp_enabled ? "nav.twoFactorOn" : "nav.twoFactorOff")}
              </span>
            </Link>
            {canManageSettings && (
              <Link to="/settings" onClick={() => setOpen(false)}>
                <Icon name="settings" />
                <span className="grow">{t("nav.settings")}</span>
              </Link>
            )}
            <button
              type="button"
              className="logout-item"
              onClick={() => void logout()}
            >
              <Icon name="logout" />
              <span>{t("logout")}</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

const SECTIONS: Record<string, { label: string; config?: boolean }> = {
  accounts: { label: "nav.accounts" },
  "contacts-export": { label: "nav.accounts" },
  structures: { label: "nav.structures" },
  lists: { label: "nav.lists" },
  signatures: { label: "nav.signatures" },
  jobs: { label: "nav.jobs" },
  policies: { label: "nav.policies" },
  monitoring: { label: "nav.monitoring" },
  mail: { label: "nav.mail" },
  mailboxes: { label: "nav.mailboxes" },
  blocking: { label: "nav.blocking" },
  archives: { label: "nav.archives" },
  migrations: { label: "nav.migrations" },
  users: { label: "nav.users", config: true },
  standby: { label: "nav.standby", config: true },
  rebuild: { label: "nav.rebuild", config: true },
  "carbonio-upgrade": { label: "nav.carbonioUpgrade", config: true },
  logs: { label: "nav.logs", config: true },
  settings: { label: "nav.settings", config: true },
  me: { label: "nav.me", config: true },
  documentation: { label: "nav.documentation" },
};

/** Administration › Comptes › Direction Générale: where the page sits in the menu. */
function Breadcrumb({ tree }: { tree: OrgTree | null }) {
  const { t } = useTranslation();
  const location = useLocation();
  const first = location.pathname.split("/")[1] ?? "";
  const section = SECTIONS[first];
  // Each level is a link, except the page itself (aria-current).
  const parts: { label: string; to: string }[] = [
    {
      label: t(section?.config ? "nav.configuration" : "nav.administration"),
      to: "/",
    },
    {
      label: t(section?.label ?? "nav.dashboard"),
      to: first === "contacts-export" ? "/accounts" : `/${first}`,
    },
  ];
  if (first === "accounts") {
    const filter = new URLSearchParams(location.search)
      .getAll("f")
      .find((f) => f.startsWith("org:under:") && !f.includes(","));
    const unit = filter
      ? tree?.units.find((u) => `org:under:${u.id}` === filter)
      : undefined;
    if (unit)
      parts.push({
        label: unit.name,
        to: `/accounts?f=${encodeURIComponent(filter ?? "")}`,
      });
    else if (location.pathname.split("/")[2])
      parts.push({ label: t("nav.accountPage"), to: location.pathname });
  }
  if (first === "contacts-export")
    parts.push({ label: t("contactsExport.title"), to: location.pathname });
  return (
    <nav aria-label={t("nav.breadcrumb")} className="breadcrumb">
      <ol>
        {parts.map((p, i) => {
          const last = i === parts.length - 1;
          return (
            <li
              key={`${i}-${p.label}`}
              aria-current={last ? "page" : undefined}
            >
              {i > 0 && <Icon name="chevronRight" size={20} />}
              {last ? <span>{p.label}</span> : <Link to={p.to}>{p.label}</Link>}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

/** Comptes, and below it one entry per DG / DR: the accounts of that direction and below it. */
const NAV_ACCOUNTS_KEY = "carborewind.nav.accounts";

function loadOpen(): boolean {
  try {
    return localStorage.getItem(NAV_ACCOUNTS_KEY) !== "closed";
  } catch {
    return true;
  }
}

function AccountsGroup({ tree }: { tree: OrgTree | null }) {
  const { t } = useTranslation();
  const location = useLocation();
  const [open, setOpen] = useState(loadOpen);
  const toggle = () =>
    setOpen((was) => {
      try {
        localStorage.setItem(NAV_ACCOUNTS_KEY, was ? "closed" : "open");
      } catch {
        /* not remembered */
      }
      return !was;
    });
  const tops = tree
    ? orderTree(tree.units)
        .map(({ unit }) => unit)
        .filter((u) => u.kind === "dg" || u.kind === "dr")
    : [];
  const current =
    location.pathname === "/accounts"
      ? new URLSearchParams(location.search).getAll("f")
      : [];
  return (
    <div className="nav-group">
      <div className="nav-group-head">
        <NavLink to="/accounts">
          <Icon name="mail" />
          <span className="grow">{t("nav.accounts")}</span>
        </NavLink>
        {tops.length > 0 && (
          <button
            type="button"
            className="nav-toggle"
            aria-expanded={open}
            aria-controls="nav-accounts-sub"
            aria-label={t(open ? "nav.collapse" : "nav.expand", {
              name: t("nav.accounts"),
            })}
            onClick={toggle}
          >
            <Icon name="expand" className={open ? "flip-y" : undefined} />
          </button>
        )}
      </div>
      {tops.length > 0 && open && (
        <ul
          id="nav-accounts-sub"
          className="nav-sub"
          aria-label={t("org.byDirection")}
        >
          {tops.map((u) => {
            const active = current.includes(`org:under:${u.id}`);
            return (
              <li key={u.id}>
                <Link
                  to={orgAccountsUrl(u.id)}
                  className={active ? "active" : undefined}
                  aria-current={active ? "page" : undefined}
                >
                  {u.name}
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export function Layout() {
  const { t } = useTranslation();
  const {
    user,
    canManageSettings,
    canManageMigrations,
    canManageUsers,
    entityOnly,
  } = useAuth();
  // An entity manager sees its mailboxes only: not the tree of the whole organisation.
  const [orgLoad] = useLoad<OrgTree | null>(
    () => (entityOnly ? Promise.resolve(null) : api.orgUnits()),
    [entityOnly],
  );
  const tree = orgLoad.state === "ready" ? orgLoad.data : null;
  // Below 1024 px the menu is a drawer opened from the app bar.
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();
  useEffect(() => setMenuOpen(false), [location.pathname, location.search]);
  // Archived messages are mail content: not for read-only viewers.
  const canReadArchives = (user?.roles ?? []).some(
    (r) => r.role !== "viewer" && r.role !== "entity_admin",
  );
  const item = (to: string, icon: IconName, label: string, end = false) => (
    <NavLink to={to} end={end}>
      <Icon name={icon} />
      <span>{label}</span>
    </NavLink>
  );
  return (
    <div className="shell">
      {menuOpen && (
        <div
          className="scrim"
          aria-hidden="true"
          onClick={() => setMenuOpen(false)}
        />
      )}
      <aside id="main-menu" className={menuOpen ? "sidebar open" : "sidebar"}>
        <div className="brand">
          <Logo size={30} withName />
          <span className="edition">Carbonio CE</span>
        </div>
        <nav aria-label="main">
          <p className="nav-section" aria-hidden="true">
            {t("nav.administration")}
          </p>
          {entityOnly ? (
            item("/accounts", "mail", t("nav.accounts"))
          ) : (
            <>
              {item("/", "dashboard", t("nav.dashboard"), true)}
              <AccountsGroup tree={tree} />
            </>
          )}
          {!entityOnly && (
            <>
              {item("/structures", "tree", t("nav.structures"))}
              {item("/lists", "lists", t("nav.lists"))}
              {item("/jobs", "jobs", t("nav.jobs"))}
              {item("/policies", "policy", t("nav.policies"))}
            </>
          )}
          {canManageSettings &&
            item("/monitoring", "monitoring", t("nav.monitoring"))}
          {canManageSettings && item("/mail", "traffic", t("nav.mail"))}
          {canManageSettings &&
            item("/signatures", "edit", t("nav.signatures"))}
          {canManageSettings && item("/blocking", "block", t("nav.blocking"))}
          {canReadArchives && item("/archives", "archive", t("nav.archives"))}
          {canManageMigrations &&
            item("/migrations", "migration", t("nav.migrations"))}
          {(canManageUsers || canManageSettings) && (
            <p className="nav-section" aria-hidden="true">
              {t("nav.configuration")}
            </p>
          )}
          {canManageUsers && item("/users", "user", t("nav.users"))}
          {canManageSettings &&
            item("/carbonio-upgrade", "server", t("nav.carbonioUpgrade"))}
          {canManageSettings && item("/logs", "logs", t("nav.logs"))}
          {canManageSettings &&
            item("/settings", "settings", t("nav.settings"))}
          {item("/documentation", "book", t("nav.documentation"))}
        </nav>
      </aside>
      <div className="main-col">
        <header className="appbar">
          <div className="appbar-left">
            <button
              type="button"
              className="secondary menu-button"
              aria-label={t("nav.openMenu")}
              aria-controls="main-menu"
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen((o) => !o)}
            >
              <Icon name="menu" size={22} />
            </button>
            <Breadcrumb tree={tree} />
          </div>
          <div className="appbar-right">
            {canManageSettings && <AgentSignal />}
            {canManageSettings && <NotificationCenter />}
            <UserMenu />
          </div>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
