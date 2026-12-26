/** Top bar: the agents' last signal and the notification centre (bell + side drawer),
 * after the Stitch mockup « tableau de bord notifications ». Administrators only: the
 * notifications are global. */

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { Dashboard, FeedItem } from "../api/types";
import { Icon, type IconName } from "./Icon";
import { useLoad } from "./common";
import { formatRelative } from "../utils/format";
import {
  groupNotifications,
  type NotificationGroup,
} from "../utils/notifications";

const SEEN_KEY = "carborewind.notifications.seen";
const READ_KEY = "carborewind.notifications.read";
type Filter = "all" | FeedItem["category"];

function readSeen(): number {
  try {
    return Number(localStorage.getItem(SEEN_KEY) ?? 0) || 0;
  } catch {
    return 0;
  }
}

function writeSeen(id: number): void {
  try {
    localStorage.setItem(SEEN_KEY, String(id));
  } catch {
    /* not remembered: everything reads as new next time */
  }
}

/** Notifications opened one by one (above the « Tout lire » mark), newest last. */
function readOpened(): number[] {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(READ_KEY) ?? "[]");
    return Array.isArray(raw) ? raw.filter((x) => typeof x === "number") : [];
  } catch {
    return [];
  }
}

function writeOpened(ids: number[]): void {
  try {
    localStorage.setItem(READ_KEY, JSON.stringify(ids.slice(-200)));
  } catch {
    /* not remembered */
  }
}

/** Page that shows what a notification is about. */
export function notificationLink(event: string): string {
  if (/^server_certificate_/.test(event)) return "/?tab=security";
  if (/^carbonio_(upgrade|autostart)/.test(event)) return "/carbonio-upgrade";
  if (
    /failed$/.test(event) &&
    /^(job|restore|integrity|restore_test)/.test(event)
  )
    return "/jobs?status=failed";
  if (event === "backup_partial")
    return "/accounts?f=last_backup_status:in:partial";
  if (/^(backup_run|restore_run)$/.test(event)) return "/jobs";
  if (event === "migration_done") return "/migrations";
  if (event === "archive_report") return "/archives";
  if (event === "ip_blocked") return "/blocking?tab=ips";
  if (/^mail_(limit|test)/.test(event)) return "/mail";
  if (event === "password_expiring")
    return "/accounts?sort=password_expires_at&order=asc";
  if (event === "mailbox_quota") return "/accounts?sort=usage_pct&order=desc";
  if (event === "daily_digest") return "/?tab=analytics";
  return "/monitoring";
}

const EVENT_ICONS: [RegExp, IconName][] = [
  [/certificate/, "lock"],
  [/carbonio_upgrade|carbonio_autostart/, "server"],
  [/agent/, "server"],
  [/archive/, "archive"],
  [/migration/, "migration"],
  [/backup|restore|job|integrity/, "backup"],
  [/mail|blacklist|ip_blocked/, "mail"],
  [/storage|disk|logs|quota/, "hard_drive"],
];

function iconOf(item: FeedItem): IconName {
  if (item.severity === "critical") return "alert";
  for (const [re, icon] of EVENT_ICONS) if (re.test(item.event)) return icon;
  return item.severity === "ok" ? "check" : "notifications";
}

function timeOf(iso: string): string {
  const d = new Date(iso);
  const today = new Date();
  return d.toDateString() === today.toDateString()
    ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString([], { day: "2-digit", month: "2-digit" });
}

export function AgentSignal() {
  const { t } = useTranslation();
  const [stats] = useLoad<Dashboard>(() => api.dashboard(), [], 60000);
  if (stats.state !== "ready") return null;
  const last = stats.data.last_agent_heartbeat;
  const fresh =
    last !== null && Date.now() - new Date(last).getTime() < 10 * 60e3;
  return (
    <Link to="/monitoring" className={`signal-pill ${fresh ? "ok" : "bad"}`}>
      <span className="dot" aria-hidden="true" />
      {last
        ? t("agentSignal", { when: formatRelative(last) })
        : t("agentSignalNone")}
    </Link>
  );
}

/** One entry of the list: a message, or several about the same thing. */
function NotificationEntry({
  group,
  unread,
  onOpen,
}: {
  group: NotificationGroup;
  unread: boolean;
  onOpen: () => void;
}) {
  const { t } = useTranslation();
  const { latest: n, items, services } = group;
  // A restart is over once every service is up again.
  const severity = services
    ? services.down.length
      ? "critical"
      : "ok"
    : n.severity;
  const title = services
    ? t(
        services.down.length
          ? "notifCenter.servicesDown"
          : "notifCenter.servicesUp",
        { count: services.down.length || services.all.length },
      )
    : n.subject;
  return (
    <button
      type="button"
      className={`notif ${severity}${unread ? " unread" : ""}`}
      onClick={onOpen}
    >
      <span className={`notif-icon ${severity}`}>
        <Icon name={iconOf({ ...n, severity })} size={20} />
      </span>
      <span className="notif-main">
        <span className="notif-head">
          <strong>
            {title}
            {unread && (
              <span
                className="unread-dot"
                title={t("notifCenter.unreadMark")}
              />
            )}
          </strong>
          <time className="mono muted" dateTime={n.created_at}>
            {timeOf(n.created_at)}
          </time>
        </span>
        <span className="notif-body">
          {services
            ? (services.down.length ? services.down : services.all).join(", ")
            : n.body}
        </span>
        {severity !== "ok" && (
          <span className={`pill ${severity === "critical" ? "bad" : "warn"}`}>
            {t(`notifCenter.${severity}`)}
          </span>
        )}
        {items.length > 1 && (
          <span className="pill">
            {t("notifCenter.grouped", {
              count: items.length,
              since: timeOf(items.at(-1)?.created_at ?? n.created_at),
            })}
          </span>
        )}
      </span>
      <span className="notif-go" aria-hidden="true">
        <Icon name="chevronRight" size={18} />
      </span>
    </button>
  );
}

export function NotificationCenter() {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState<Filter>("all");
  const [seen, setSeen] = useState(readSeen);
  const [opened, setOpened] = useState<number[]>(readOpened);
  const navigate = useNavigate();
  const isUnread = (n: FeedItem) => n.id > seen && !opened.includes(n.id);
  const [feed, reload] = useLoad<{ items: FeedItem[] }>(
    () => api.notificationFeed(),
    [],
    60000,
  );
  const panel = useRef<HTMLDivElement>(null);
  const items = feed.state === "ready" ? feed.data.items : [];
  const groups = groupNotifications(items);
  const unread = groups.filter((g) => g.items.some(isUnread)).length;
  const count = (c: Filter) =>
    c === "all"
      ? groups.length
      : groups.filter((g) => g.latest.category === c).length;
  const shown =
    filter === "all"
      ? groups
      : groups.filter((g) => g.latest.category === filter);

  useEffect(() => {
    if (!open) return;
    panel.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  const markRead = () => {
    const top = Math.max(seen, ...items.map((i) => i.id));
    writeSeen(top);
    setSeen(top);
    writeOpened([]);
    setOpened([]);
  };

  const follow = (g: NotificationGroup) => {
    const fresh = g.items.filter(isUnread).map((n) => n.id);
    if (fresh.length) {
      const next = [...opened, ...fresh];
      writeOpened(next);
      setOpened(next);
    }
    setOpen(false);
    navigate(notificationLink(g.latest.event));
  };

  return (
    <>
      <button
        type="button"
        className="secondary icon-only bell"
        aria-label={
          unread
            ? `${t("notifCenter.open")} — ${t("notifCenter.unread", { count: unread })}`
            : t("notifCenter.open")
        }
        aria-expanded={open}
        aria-controls="notification-center"
        onClick={() => {
          setOpen((o) => !o);
          if (!open) reload();
        }}
      >
        <Icon name="notifications" size={20} />
        {unread > 0 && (
          <span className="bell-count">{unread > 99 ? "99+" : unread}</span>
        )}
      </button>
      {open &&
        createPortal(
          <>
            <div className="drawer-scrim" onClick={() => setOpen(false)} />
            <div
              id="notification-center"
              className="drawer"
              role="dialog"
              aria-modal="true"
              aria-label={t("notifCenter.title")}
              tabIndex={-1}
              ref={panel}
            >
              <div className="drawer-head">
                <h2>
                  <Icon name="notifications" size={22} />
                  {t("notifCenter.title")}
                  {unread > 0 && (
                    <span className="pill accent">
                      {t("notifCenter.unread", { count: unread })}
                    </span>
                  )}
                </h2>
                <span className="actions">
                  {unread > 0 && (
                    <button type="button" className="link" onClick={markRead}>
                      {t("notifCenter.markRead")}
                    </button>
                  )}
                  <button
                    type="button"
                    className="secondary icon-only"
                    aria-label={t("notifCenter.close")}
                    onClick={() => setOpen(false)}
                  >
                    <Icon name="close" size={20} />
                  </button>
                </span>
              </div>
              <div className="segmented wide" role="group">
                {(["all", "alert", "job", "system"] as Filter[]).map((f) => (
                  <button
                    key={f}
                    type="button"
                    aria-pressed={filter === f}
                    onClick={() => setFilter(f)}
                  >
                    {t(`notifCenter.${f}`, { count: count(f) })}
                  </button>
                ))}
              </div>
              <div className="drawer-body">
                {feed.state === "error" && (
                  <p className="alert error">{feed.message}</p>
                )}
                {feed.state === "ready" && shown.length === 0 && (
                  <div className="muted drawer-empty">
                    <p>{t("notifCenter.empty")}</p>
                    {items.length === 0 && (
                      <p className="small">{t("notifCenter.emptyHelp")}</p>
                    )}
                  </div>
                )}
                <ul className="notif-list">
                  {shown.map((g) => (
                    <li key={g.latest.id}>
                      <NotificationEntry
                        group={g}
                        unread={g.items.some(isUnread)}
                        onOpen={() => follow(g)}
                      />
                    </li>
                  ))}
                </ul>
              </div>
              <div className="drawer-foot">
                <Link to="/logs" onClick={() => setOpen(false)}>
                  {t("notifCenter.logs")}
                </Link>
                <Link
                  to="/settings"
                  className="muted"
                  onClick={() => setOpen(false)}
                >
                  {t("notifCenter.prefs")}
                </Link>
              </div>
            </div>
          </>,
          document.body,
        )}
    </>
  );
}
