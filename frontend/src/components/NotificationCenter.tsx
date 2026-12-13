/** Top bar: the agents' last signal and the notification centre (bell + side drawer),
 * after the Stitch mockup « tableau de bord notifications ». Administrators only: the
 * notifications are global. */

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { Dashboard, FeedItem } from "../api/types";
import { Icon, type IconName } from "./Icon";
import { useLoad } from "./common";
import { formatRelative } from "../utils/format";

const SEEN_KEY = "carborewind.notifications.seen";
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

export function NotificationCenter() {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState<Filter>("all");
  const [seen, setSeen] = useState(readSeen);
  const [feed, reload] = useLoad<{ items: FeedItem[] }>(
    () => api.notificationFeed(),
    [],
    60000,
  );
  const panel = useRef<HTMLDivElement>(null);
  const items = feed.state === "ready" ? feed.data.items : [];
  const unread = items.filter((i) => i.id > seen).length;
  const count = (c: Filter) =>
    c === "all" ? items.length : items.filter((i) => i.category === c).length;
  const shown =
    filter === "all" ? items : items.filter((i) => i.category === filter);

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
                  {shown.map((n) => (
                    <li
                      key={n.id}
                      className={`notif ${n.severity}${n.id > seen ? " unread" : ""}`}
                    >
                      <span className={`notif-icon ${n.severity}`}>
                        <Icon name={iconOf(n)} size={20} />
                      </span>
                      <div className="notif-main">
                        <div className="notif-head">
                          <strong>
                            {n.subject}
                            {n.id > seen && (
                              <span
                                className="unread-dot"
                                title={t("notifCenter.unreadMark")}
                              />
                            )}
                          </strong>
                          <time className="mono muted" dateTime={n.created_at}>
                            {timeOf(n.created_at)}
                          </time>
                        </div>
                        <p className="notif-body">{n.body}</p>
                        {n.severity !== "ok" && (
                          <span
                            className={`pill ${n.severity === "critical" ? "bad" : "warn"}`}
                          >
                            {t(`notifCenter.${n.severity}`)}
                          </span>
                        )}
                      </div>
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
