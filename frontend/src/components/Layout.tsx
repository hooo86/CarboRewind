import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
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

/** Headings of the menu; each closes and opens. */
type Section = "organisation" | "backup" | "watch" | "configuration";

const SECTIONS: Record<string, { label: string; section?: Section }> = {
  accounts: { label: "nav.accounts", section: "organisation" },
  "contacts-export": { label: "nav.accounts", section: "organisation" },
  structures: { label: "nav.structures", section: "organisation" },
  lists: { label: "nav.lists", section: "organisation" },
  signatures: { label: "nav.signatures", section: "organisation" },
  mailboxes: { label: "nav.mailboxes", section: "organisation" },
  jobs: { label: "nav.jobs", section: "backup" },
  policies: { label: "nav.policies", section: "backup" },
  archives: { label: "nav.archives", section: "backup" },
  migrations: { label: "nav.migrations", section: "backup" },
  monitoring: { label: "nav.monitoring", section: "watch" },
  mail: { label: "nav.mail", section: "watch" },
  blocking: { label: "nav.blocking", section: "watch" },
  users: { label: "nav.users", section: "configuration" },
  standby: { label: "nav.standby", section: "configuration" },
  rebuild: { label: "nav.rebuild", section: "configuration" },
  "carbonio-upgrade": {
    label: "nav.carbonioUpgrade",
    section: "configuration",
  },
  logs: { label: "nav.logs", section: "configuration" },
  settings: { label: "nav.settings", section: "configuration" },
  me: { label: "nav.me", section: "configuration" },
  documentation: { label: "nav.documentation" },
};

/** Pages of their own that are also tabs of the settings: « Paramètres » is lit for them. */
const SETTINGS_PAGES = /^\/(settings|standby|rebuild|carbonio-upgrade)(\/|$)/;

/** Organisation › Comptes › Direction Générale: where the page sits in the menu. */
function Breadcrumb({ tree }: { tree: OrgTree | null }) {
  const { t } = useTranslation();
  const location = useLocation();
  const first = location.pathname.split("/")[1] ?? "";
  const section = SECTIONS[first];
  // Each level is a link, except the page itself (aria-current).
  const parts: { label: string; to: string }[] = [
    {
      label: t(section?.section ? `nav.${section.section}` : "nav.home"),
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

/** As the user left it; null: never touched. */
function loadOpen(): boolean | null {
  try {
    const saved = localStorage.getItem(NAV_ACCOUNTS_KEY);
    return saved === null ? null : saved !== "closed";
  } catch {
    return null;
  }
}

const NAV_CLOSED_KEY = "carborewind.nav.closed";

function loadClosed(): string[] {
  try {
    const saved: unknown = JSON.parse(
      localStorage.getItem(NAV_CLOSED_KEY) ?? "[]",
    );
    return Array.isArray(saved) ? saved.map(String) : [];
  } catch {
    return [];
  }
}

/** A heading of the menu and its pages. Closed, it stays lit on one of its pages. */
function NavSection({
  id,
  closed,
  current,
  onToggle,
  children,
}: {
  id: Section;
  closed: boolean;
  current: boolean;
  onToggle: (id: Section) => void;
  children: ReactNode;
}) {
  const { t } = useTranslation();
  return (
    <div className="nav-block">
      <button
        type="button"
        className={`nav-section${closed && current ? " current" : ""}`}
        aria-expanded={!closed}
        aria-controls={`nav-${id}`}
        onClick={() => onToggle(id)}
      >
        <span className="grow">{t(`nav.${id}`)}</span>
        <Icon name="expand" size={18} className={closed ? undefined : "flip-y"} />
      </button>
      {!closed && (
        <div id={`nav-${id}`} className="nav-items">
          {children}
        </div>
      )}
    </div>
  );
}

function AccountsGroup({ tree }: { tree: OrgTree | null }) {
  const { t } = useTranslation();
  const location = useLocation();
  const [choice, setChoice] = useState(loadOpen);
  // Until the user chooses: open on the accounts only, the menu is long enough.
  const open = choice ?? location.pathname === "/accounts";
  const toggle = () => {
    try {
      localStorage.setItem(NAV_ACCOUNTS_KEY, open ? "closed" : "open");
    } catch {
      /* not remembered */
    }
    setChoice(!open);
  };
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
  const [closed, setClosed] = useState(loadClosed);
  const toggleSection = (id: Section) => {
    const next = closed.includes(id)
      ? closed.filter((c) => c !== id)
      : [...closed, id];
    setClosed(next);
    try {
      localStorage.setItem(NAV_CLOSED_KEY, JSON.stringify(next));
    } catch {
      /* not remembered */
    }
  };
  const currentSection =
    SECTIONS[location.pathname.split("/")[1] ?? ""]?.section;
  const section = (id: Section, children: ReactNode) => (
    <NavSection
      id={id}
      closed={closed.includes(id)}
      current={currentSection === id}
      onToggle={toggleSection}
    >
      {children}
    </NavSection>
  );
  const item = (to: string, icon: IconName, label: string, end = false) => (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        isActive ||
        (to === "/settings" && SETTINGS_PAGES.test(location.pathname))
          ? "active"
          : undefined
      }
    >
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
          {entityOnly ? (
            item("/accounts", "mail", t("nav.accounts"))
          ) : (
            <>
              {item("/", "dashboard", t("nav.dashboard"), true)}
              {section(
                "organisation",
                <>
                  <AccountsGroup tree={tree} />
                  {item("/structures", "tree", t("nav.structures"))}
                  {item("/lists", "lists", t("nav.lists"))}
                  {canManageSettings &&
                    item("/signatures", "edit", t("nav.signatures"))}
                </>,
              )}
              {section(
                "backup",
                <>
                  {item("/policies", "policy", t("nav.policies"))}
                  {item("/jobs", "jobs", t("nav.jobs"))}
                  {canReadArchives &&
                    item("/archives", "archive", t("nav.archives"))}
                  {canManageMigrations &&
                    item("/migrations", "migration", t("nav.migrations"))}
                </>,
              )}
            </>
          )}
          {canManageSettings &&
            section(
              "watch",
              <>
                {item("/monitoring", "monitoring", t("nav.monitoring"))}
                {item("/mail", "traffic", t("nav.mail"))}
                {item("/blocking", "block", t("nav.blocking"))}
              </>,
            )}
          {(canManageUsers || canManageSettings) &&
            section(
              "configuration",
              <>
                {canManageUsers && item("/users", "user", t("nav.users"))}
                {canManageSettings && item("/logs", "logs", t("nav.logs"))}
                {canManageSettings &&
                  item("/settings", "settings", t("nav.settings"))}
              </>,
            )}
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
