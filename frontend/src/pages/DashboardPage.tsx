import { Fragment, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type {
  CarbonioServer,
  BackupType,
  Dashboard,
  Domain,
  Job,
  JobStatus,
  LoginSecurity,
  MailOverview,
  MailPeriod,
  Page,
  Policy,
  Widget,
  WidgetType,
  MonitoringOverview,
} from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { AnalyticsPanel } from "../components/Analytics";
import { Icon, type IconName } from "../components/Icon";
import { CarbonioServicesCard } from "../components/CarbonioServices";
import { CertificatePanel } from "../components/Certificate";
import { JobTable } from "../components/JobTable";
import { MailQueuePanel } from "../components/MailQueue";
import { ServerCertificateCard } from "../components/ServerCertificateCard";
import { StandbyAlert, StandbyCard } from "../components/StandbyCard";
import {
  BlockedIpsPanel,
  SpamSourcesPanel,
} from "../components/SecurityPanels";
import {
  LoadView,
  StatusBadge,
  errorMessage,
  useLoad,
} from "../components/common";
import { formatBytes, formatDate, formatRelative } from "../utils/format";

function Tile({
  label,
  value,
  tone,
  to,
  icon,
  sub,
  hero,
}: {
  label: string;
  value: string | number;
  tone?: string;
  /** Page showing exactly what the figure counts (filtered list). */
  to?: string;
  icon?: IconName;
  /** Caption under the figure (large tiles). */
  sub?: string;
  /** One of the four large tiles of the first row. */
  hero?: boolean;
}) {
  const body = (
    <>
      {icon && (
        <span className="tile-icon">
          <Icon name={icon} size={hero ? 20 : 16} />
        </span>
      )}
      <span className="tile-label">{label}</span>
      <span className="tile-value">{value}</span>
      {sub && <span className="tile-sub">{sub}</span>}
    </>
  );
  const cls = `tile${hero ? " hero" : ""} ${tone ?? ""}`;
  return to ? (
    <Link to={to} className={`${cls} tile-link`}>
      {body}
    </Link>
  ) : (
    <div className={cls}>{body}</div>
  );
}

/** Where each figure of the dashboard leads: the list filtered on what it counts. */
export const LINKS = {
  accounts: "/accounts",
  protected: "/accounts?f=protected_24h:is:true",
  unprotected: "/accounts?f=protected_24h:is:false",
  never: "/accounts?f=last_backup_at:not_set",
  partial: "/accounts?f=last_backup_status:in:partial",
  queued: "/jobs?status=queued",
  running: "/jobs?status=running",
  failed: "/jobs?status=failed&hours=24&unresolved=1",
  stored: "/accounts?sort=stored_bytes&order=desc",
  agents: "/monitoring",
  mail_volume: "/accounts?sort=used_bytes&order=desc",
  quota: "/accounts?sort=quota_bytes&order=desc",
  archived: "/archives",
} as const;

function Gauge({
  label,
  used,
  total,
  detail,
  error,
}: {
  label: string;
  used: number;
  total: number;
  detail?: string;
  error?: boolean;
}) {
  const { t } = useTranslation();
  const pct = total > 0 ? Math.min(100, Math.round((used / total) * 100)) : 0;
  const tone = error ? "bad" : pct >= 90 ? "bad" : pct >= 75 ? "warn" : "ok";
  return (
    <div className="gauge">
      <div className="gauge-head">
        <strong>{label}</strong>
        <span className={`${tone}-text`}>
          {error
            ? t("dashboard.storageUnreachable")
            : t("dashboard.usedOf", {
                used: formatBytes(used),
                total: formatBytes(total),
                pct,
              })}
        </span>
      </div>
      <div
        className="gauge-bar"
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
      >
        <span className={`gauge-fill ${tone}`} style={{ width: `${pct}%` }} />
      </div>
      {detail && <p className="muted gauge-detail">{detail}</p>}
    </div>
  );
}

/** Space really used on the backup NAS, as the agents measure it. */
function nasUsed(d: Dashboard): number | null {
  const nas = (d.storage ?? []).find(
    (s) => s.kind === "network" && s.total_bytes && !s.error,
  );
  return nas?.total_bytes ? nas.total_bytes - (nas.free_bytes ?? 0) : null;
}

function StorageOverview({ d }: { d: Dashboard }) {
  const { t, i18n } = useTranslation();
  const mail = d.mail_used_bytes ?? 0;
  const pctOf = (total?: number | null) =>
    total
      ? (Math.round((mail / total) * 1000) / 10).toLocaleString(i18n.language)
      : null;
  const reports = d.storage ?? [];
  const onNas = nasUsed(d);
  return (
    <div className="stack">
      <div className="tiles">
        <Tile
          label={t("dashboard.mailVolume")}
          value={formatBytes(mail)}
          to={LINKS.mail_volume}
          icon="mail"
        />
        {d.mail_quota_bytes ? (
          <Tile
            label={t("dashboard.quotaAllocated")}
            value={formatBytes(d.mail_quota_bytes)}
            to={LINKS.quota}
            icon="gauge"
          />
        ) : null}
        {d.archived_messages ? (
          <Tile
            label={t("dashboard.archived", {
              count: d.archived_messages,
              freed: formatBytes(d.archived_removed_bytes ?? 0),
            })}
            value={formatBytes(d.archived_bytes ?? 0)}
            to={LINKS.archived}
            icon="archive"
          />
        ) : null}
      </div>
      {onNas !== null && d.stored_bytes > 0 && (
        <p className="muted small">
          {t("dashboard.storedExplained", {
            written: formatBytes(d.stored_bytes),
            used: formatBytes(onNas),
          })}
        </p>
      )}
      {(d.mailboxes_nearly_full ?? 0) > 0 && (
        <p role="alert" className="alert warn">
          {t("dashboard.nearlyFull", {
            count: d.mailboxes_nearly_full,
            pct: d.mailbox_alert_percent,
          })}{" "}
          <Link
            to={
              d.mailbox_alert_percent
                ? `/accounts?f=usage_pct:ge:${d.mailbox_alert_percent}`
                : "/monitoring"
            }
          >
            {t("dashboard.seeThem")}
          </Link>
        </p>
      )}
      {reports.map((st, i) => {
        const server = st.mail_store;
        const standby = st.role === "standby";
        // Every agent reads the same backup share: show it once.
        const where = st.kind === "network" ? (st.source ?? st.path) : null;
        const nasShown =
          where !== null &&
          reports
            .slice(0, i)
            .some(
              (o) => o.kind === "network" && (o.source ?? o.path) === where,
            );
        const serverPct = pctOf(server?.total_bytes);
        const nasPct = pctOf(st.total_bytes);
        return (
          <div key={st.agent + st.path} className="split">
            {server?.total_bytes ? (
              <Gauge
                label={t(
                  standby ? "dashboard.standbyDisk" : "dashboard.serverDisk",
                  { agent: st.agent },
                )}
                used={server.total_bytes - (server.free_bytes ?? 0)}
                total={server.total_bytes}
                error={!!server.error}
                detail={
                  serverPct !== null && !standby
                    ? t("dashboard.mailShareServer", { pct: serverPct })
                    : undefined
                }
              />
            ) : null}
            {nasShown ? null : st.total_bytes ? (
              <Gauge
                label={
                  st.kind === "network"
                    ? t("dashboard.backupNas", { where: st.source ?? st.path })
                    : t("dashboard.backupLocal")
                }
                used={st.total_bytes - (st.free_bytes ?? 0)}
                total={st.total_bytes}
                error={!!st.error}
                detail={
                  nasPct !== null
                    ? t("dashboard.mailShareNas", { pct: nasPct })
                    : undefined
                }
              />
            ) : (
              st.error && (
                <p className="alert warn">
                  {t("dashboard.storageUnreachable")}
                </p>
              )
            )}
            {st.replica?.total_bytes ? (
              <Gauge
                label={t("dashboard.copy2", {
                  where: st.replica.source ?? st.replica.path,
                })}
                used={st.replica.total_bytes - (st.replica.free_bytes ?? 0)}
                total={st.replica.total_bytes}
                error={!!st.replica.error}
              />
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

function ManualBackup({ onQueued }: { onQueued: () => void }) {
  const { t } = useTranslation();
  const { canRunBackup } = useAuth();
  const [domains] = useLoad<Page<Domain>>(() => api.domains(), []);
  const [type, setType] = useState<BackupType>("incremental");
  const [domain, setDomain] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(
    null,
  );
  const allowed =
    domains.state === "ready"
      ? domains.data.items.filter((d) => canRunBackup(d.id))
      : [];
  if (domains.state !== "ready") return null;
  if (allowed.length === 0)
    return <p className="muted">{t("widgets.noBackupRight")}</p>;

  async function run() {
    const scope = domain
      ? (allowed.find((d) => d.id === domain)?.name ?? "")
      : t("manual.allDomains");
    if (
      !window.confirm(
        t("manual.confirm", { scope, type: t(`backupType.${type}`) }),
      )
    )
      return;
    setBusy(true);
    setNotice(null);
    try {
      const r = await api.backupAll(type, domain || undefined);
      setNotice({
        ok: true,
        text: t("manual.queued", { count: r.queued, busy: r.skipped_busy }),
      });
      onQueued();
    } catch (err) {
      setNotice({
        ok: false,
        text: t("error", { message: errorMessage(err) }),
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack">
      <p className="muted">{t("manual.help")}</p>
      <div className="row">
        <label>
          {t("manual.scope")}
          <select value={domain} onChange={(e) => setDomain(e.target.value)}>
            <option value="">{t("manual.allDomains")}</option>
            {allowed.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("manual.type")}
          <select
            value={type}
            onChange={(e) => setType(e.target.value as BackupType)}
          >
            <option value="incremental">{t("backupType.incremental")}</option>
            <option value="full">{t("backupType.full")}</option>
          </select>
        </label>
        <button
          type="button"
          className="align-end"
          disabled={busy}
          onClick={() => void run()}
        >
          {t("manual.run")}
        </button>
      </div>
      {notice && (
        <p
          role={notice.ok ? "status" : "alert"}
          className={`alert ${notice.ok ? "ok" : "error"}`}
        >
          {notice.text}
        </p>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ widgets */

export const KPIS = [
  "accounts",
  "protected",
  "never",
  "partial",
  "queued",
  "running",
  "failed",
  "stored",
  "agents",
  "mail_volume",
  "archived",
] as const;
type Kpi = (typeof KPIS)[number];
const HERO_KPIS = new Set<Kpi>(["accounts", "protected", "failed", "stored"]);

const ADMIN_WIDGETS = new Set<WidgetType>([
  "mail_top",
  "spam_sources",
  "blocked_ips",
]);
export const WIDGET_TYPES: WidgetType[] = [
  "kpis",
  "storage",
  "manual_backup",
  "jobs",
  "policies",
  "blocked_ips",
  "spam_sources",
  "mail_top",
];
const WIDGET_ICONS: Record<WidgetType, IconName> = {
  kpis: "chart",
  storage: "database",
  manual_backup: "backup",
  jobs: "jobs",
  policies: "policy",
  mail_top: "mail",
  spam_sources: "alert",
  blocked_ips: "block",
};
const PERIODS: MailPeriod[] = ["1h", "24h", "7d", "30d"];
const COUNTS = [5, 10, 20, 50];
const JOB_STATUSES = ["", "failed", "running", "queued", "succeeded"];
const JOB_KINDS = [
  "",
  "backup",
  "restore",
  "archive",
  "migrate",
  "verify",
  "purge",
];

/** Default options of a widget type (also the editor's starting values). */
export function defaultOptions(type: WidgetType): Record<string, unknown> {
  switch (type) {
    case "kpis":
      return { items: [...KPIS] };
    case "jobs":
      return { count: 10, status: "", kind: "" };
    case "mail_top":
    case "spam_sources":
      return { period: "24h", count: 10 };
    case "blocked_ips":
      return { period: "24h", count: 10, only_blocked: false };
    default:
      return {};
  }
}

export function defaultLayout(admin: boolean): Widget[] {
  const w = (
    id: string,
    type: WidgetType,
    size: Widget["size"] = "full",
    options: Record<string, unknown> = defaultOptions(type),
  ): Widget => ({ id, type, size, options });
  return [
    w("kpis", "kpis"),
    w("storage", "storage"),
    ...(admin
      ? [w("blocked", "blocked_ips", "half"), w("spam", "spam_sources", "half")]
      : []),
    w("manual", "manual_backup", "half"),
    w("jobs", "jobs"),
  ];
}

/** Tabs of the dashboard; every widget lives in one (its type's, or the one chosen). */
export type DashTab =
  | "overview"
  | "jobs"
  | "storage"
  | "security"
  | "services"
  | "updates"
  | "analytics";
export const WIDGET_TABS: DashTab[] = [
  "overview",
  "jobs",
  "storage",
  "security",
  "services",
  "updates",
  "analytics",
];
const TYPE_TAB: Record<WidgetType, DashTab> = {
  kpis: "overview",
  manual_backup: "overview",
  jobs: "jobs",
  policies: "jobs",
  storage: "storage",
  mail_top: "security",
  spam_sources: "security",
  blocked_ips: "security",
};

export function widgetTab(w: Widget): DashTab {
  const chosen = w.options.tab as DashTab | undefined;
  return chosen && WIDGET_TABS.includes(chosen) ? chosen : TYPE_TAB[w.type];
}

/** Options with the tab set (dropped when it is the type's own). */
function withTab(w: Widget, tab: DashTab): Record<string, unknown> {
  const { tab: _old, ...rest } = w.options;
  void _old;
  return tab === TYPE_TAB[w.type] ? rest : { ...rest, tab };
}

/** Vue d'ensemble: the disks at a glance, the Stockage tab has the details. */
function DiskCapacity({
  d,
  onDetails,
}: {
  d: Dashboard;
  onDetails: () => void;
}) {
  const { t } = useTranslation();
  const rows: { key: string; label: string; used: number; total: number }[] =
    [];
  const seen = new Set<string>();
  for (const st of d.storage ?? []) {
    const server = st.mail_store;
    if (server?.total_bytes)
      rows.push({
        key: `s-${st.agent}`,
        label: t(
          st.role === "standby"
            ? "dashboard.capacity.standby"
            : "dashboard.capacity.server",
          {
            agent: st.agent,
          },
        ),
        used: server.total_bytes - (server.free_bytes ?? 0),
        total: server.total_bytes,
      });
    const where = st.source ?? st.path;
    if (st.total_bytes && !seen.has(where)) {
      seen.add(where);
      rows.push({
        key: `n-${where}`,
        label:
          st.kind === "network"
            ? t("dashboard.capacity.nas")
            : t("dashboard.backupLocal"),
        used: st.total_bytes - (st.free_bytes ?? 0),
        total: st.total_bytes,
      });
    }
    const rep = st.replica;
    if (rep?.total_bytes && !seen.has(`r-${rep.source ?? rep.path}`)) {
      seen.add(`r-${rep.source ?? rep.path}`);
      rows.push({
        key: `r-${rep.source ?? rep.path}`,
        label: t("dashboard.capacity.copy2"),
        used: rep.total_bytes - (rep.free_bytes ?? 0),
        total: rep.total_bytes,
      });
    }
  }
  if (rows.length === 0) return null;
  return (
    <section className="widget half" aria-label={t("dashboard.capacity.title")}>
      <div className="widget-head">
        <h2>
          <span className="widget-icon">
            <Icon name="hard_drive" size={18} />
          </span>
          {t("dashboard.capacity.title")}
        </h2>
        <button type="button" className="link with-icon" onClick={onDetails}>
          {t("dashboard.capacity.details")}
          <Icon name="arrow_forward" size={16} />
        </button>
      </div>
      <div className="capacity">
        {rows.map((r) => {
          const pct = r.total
            ? Math.min(100, Math.round((100 * r.used) / r.total))
            : 0;
          const tone = pct >= 90 ? "bad" : pct >= 75 ? "warn" : "ok";
          return (
            <div key={r.key} className="capacity-row">
              <div className="capacity-head">
                <span>{r.label}</span>
                <span className="mono muted">
                  {formatBytes(r.used)} / {formatBytes(r.total)} ({pct} %)
                </span>
              </div>
              <div
                className="gauge-bar"
                role="meter"
                aria-label={r.label}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={pct}
              >
                <span
                  className={`gauge-fill ${tone}`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}

const opt = <T,>(w: Widget, key: string, fallback: T): T =>
  (w.options[key] as T | undefined) ?? fallback;

/** Full page behind a widget, with the widget's own filters. */
function widgetLink(w: Widget): string | null {
  switch (w.type) {
    case "jobs": {
      const q = new URLSearchParams();
      const status = opt(w, "status", "");
      const kind = opt(w, "kind", "");
      if (status) q.set("status", status);
      if (kind) q.set("kind", kind);
      return q.size ? `/jobs?${q.toString()}` : "/jobs";
    }
    case "policies":
      return "/policies";
    case "mail_top":
      return "/mail";
    case "spam_sources":
      return "/blocking?tab=spam";
    case "blocked_ips":
      return "/blocking?tab=ips";
    default:
      return null;
  }
}

function KpiTiles({ d, items }: { d: Dashboard; items: Kpi[] }) {
  const { t } = useTranslation();
  const onNas = nasUsed(d);
  const tiles: Record<Kpi, ReactNode> = {
    accounts: (
      <Tile
        label={t("dashboard.accounts")}
        to={LINKS.accounts}
        icon="users"
        value={d.accounts}
        hero
        sub={t("dashboard.sub.accounts")}
      />
    ),
    protected: (
      <Tile
        label={t("dashboard.protected")}
        to={LINKS.protected}
        icon="check"
        value={d.protected_24h}
        tone="ok"
        hero
        sub={t("dashboard.sub.protected", {
          pct: d.accounts
            ? Math.round((100 * d.protected_24h) / d.accounts)
            : 0,
        })}
      />
    ),
    never: (
      <Tile
        label={t("dashboard.never")}
        to={LINKS.never}
        icon="never"
        value={d.never_backed_up}
        tone={d.never_backed_up ? "warn" : undefined}
      />
    ),
    partial: (
      <Tile
        label={t("dashboard.partial")}
        to={LINKS.partial}
        icon="alert"
        value={d.partial_last}
        tone={d.partial_last ? "warn" : undefined}
      />
    ),
    queued: (
      <Tile
        label={t("dashboard.queued")}
        to={LINKS.queued}
        icon="clock"
        value={d.jobs_queued}
      />
    ),
    running: (
      <Tile
        label={t("dashboard.running")}
        to={LINKS.running}
        icon="play"
        value={d.jobs_running}
      />
    ),
    failed: (
      <Tile
        label={t("dashboard.failed")}
        to={LINKS.failed}
        icon="failed"
        value={d.jobs_failed_24h}
        tone={d.jobs_failed_24h ? "bad" : undefined}
        hero
        sub={
          d.jobs_recovered_24h
            ? t("dashboard.sub.recovered", { count: d.jobs_recovered_24h })
            : d.jobs_failed_24h
              ? t("dashboard.sub.failed")
              : t("dashboard.sub.noFailure")
        }
      />
    ),
    stored: (
      <Tile
        label={t("dashboard.stored")}
        to={LINKS.stored}
        icon="database"
        value={formatBytes(d.stored_bytes)}
        tone="accent"
        hero
        sub={
          onNas !== null
            ? t("dashboard.sub.storedNas", { used: formatBytes(onNas) })
            : d.mail_used_bytes
              ? t("dashboard.sub.stored", {
                  mail: formatBytes(d.mail_used_bytes),
                })
              : undefined
        }
      />
    ),
    agents:
      d.agents_active !== null ? (
        <Tile
          label={t("dashboard.agents")}
          to={LINKS.agents}
          icon="server"
          value={d.agents_active}
          tone={d.agents_active ? "ok" : "bad"}
        />
      ) : null,
    mail_volume: (
      <Tile
        label={t("dashboard.mailVolume")}
        to={LINKS.mail_volume}
        icon="mail"
        value={formatBytes(d.mail_used_bytes ?? 0)}
      />
    ),
    archived: (
      <Tile
        label={t("widgets.kpi.archived")}
        to={LINKS.archived}
        icon="archive"
        value={formatBytes(d.archived_bytes ?? 0)}
      />
    ),
  };
  const heroes = items.filter((k) => HERO_KPIS.has(k));
  const others = items.filter((k) => !HERO_KPIS.has(k));
  return (
    <>
      {d.last_agent_heartbeat && (
        <p className="muted small kpi-heartbeat">
          {t("dashboard.heartbeat", {
            when: formatRelative(d.last_agent_heartbeat),
          })}
        </p>
      )}
      {heroes.length > 0 && (
        <section className="tiles hero" aria-label={t("dashboard.title")}>
          {heroes.map((k) => (
            <Fragment key={k}>{tiles[k]}</Fragment>
          ))}
        </section>
      )}
      {others.length > 0 && (
        <section
          className="tiles small"
          aria-label={
            heroes.length ? t("dashboard.moreFigures") : t("dashboard.title")
          }
        >
          {others.map((k) => (
            <Fragment key={k}>{tiles[k]}</Fragment>
          ))}
        </section>
      )}
    </>
  );
}

function JobsWidget({ w, refresh }: { w: Widget; refresh: number }) {
  const count = opt(w, "count", 10);
  const status = opt(w, "status", "");
  const kind = opt(w, "kind", "");
  const [jobs, reload] = useLoad<Page<Job>>(
    () =>
      api.jobs({
        limit: count,
        status: (status || undefined) as JobStatus | undefined,
        kind: kind || undefined,
      }),
    [count, status, kind, refresh],
    5000,
  );
  return (
    <LoadView load={jobs} reload={reload}>
      {(page) => <JobTable jobs={page.items.slice(0, count)} />}
    </LoadView>
  );
}

function PoliciesWidget() {
  const { t } = useTranslation();
  const [policies, reload] = useLoad<Policy[]>(() => api.policies(), [], 30000);
  return (
    <LoadView load={policies} reload={reload}>
      {(list) =>
        list.length === 0 ? (
          <p className="muted">{t("policies.none")}</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("policies.name")}</th>
                  <th>{t("policies.last")}</th>
                  <th>{t("policies.next")}</th>
                  <th className="num">{t("policies.volume")}</th>
                </tr>
              </thead>
              <tbody>
                {list.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <Link to="/policies">{p.name}</Link>
                    </td>
                    <td>
                      {p.last_run ? (
                        <>
                          <StatusBadge status={p.last_run.status} />{" "}
                          <span className="muted small">
                            {formatDate(p.last_run.started_at)}
                          </span>
                        </>
                      ) : (
                        <span className="muted">{t("accounts.never")}</span>
                      )}
                    </td>
                    <td>
                      {p.enabled && p.next_run_at
                        ? formatRelative(p.next_run_at)
                        : "—"}
                    </td>
                    <td className="num">
                      {formatBytes(p.protected_bytes ?? 0)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      }
    </LoadView>
  );
}

function MailTopWidget({ w }: { w: Widget }) {
  const { t } = useTranslation();
  const period = opt<MailPeriod>(w, "period", "24h");
  const count = opt(w, "count", 10);
  const [load, reload] = useLoad<MailOverview>(
    () => api.mailOverview(period),
    [period],
    60000,
  );
  return (
    <LoadView load={load} reload={reload}>
      {(d) =>
        d.top_senders.length === 0 ? (
          <p className="muted">{t("widgets.noMail")}</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("mail.sender")}</th>
                  <th className="num">{t("widgets.messages")}</th>
                  <th className="num">{t("widgets.recipients")}</th>
                </tr>
              </thead>
              <tbody>
                {d.top_senders.slice(0, count).map((s) => (
                  <tr key={s.email}>
                    <td className="wrap">{s.email}</td>
                    <td className="num">{s.messages.toLocaleString()}</td>
                    <td className="num">{s.recipients.toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      }
    </LoadView>
  );
}

function WidgetBody({
  w,
  stats,
  reloadStats,
  onQueued,
  refresh,
}: {
  w: Widget;
  stats: ReturnType<typeof useLoad<Dashboard>>[0];
  reloadStats: () => void;
  onQueued: () => void;
  refresh: number;
}) {
  const { t } = useTranslation();
  switch (w.type) {
    case "kpis": {
      const items = opt<string[]>(w, "items", [...KPIS]).filter((k): k is Kpi =>
        (KPIS as readonly string[]).includes(k),
      );
      return (
        <LoadView load={stats} reload={reloadStats}>
          {(d) => <KpiTiles d={d} items={items} />}
        </LoadView>
      );
    }
    case "storage":
      return (
        <LoadView load={stats} reload={reloadStats}>
          {(d) => <StorageOverview d={d} />}
        </LoadView>
      );
    case "manual_backup":
      return <ManualBackup onQueued={onQueued} />;
    case "jobs":
      return <JobsWidget w={w} refresh={refresh} />;
    case "policies":
      return <PoliciesWidget />;
    case "mail_top":
      return <MailTopWidget w={w} />;
    case "spam_sources":
      return (
        <SpamSourcesPanel
          period={opt<MailPeriod>(w, "period", "24h")}
          limit={opt(w, "count", 10)}
          compact={w.size === "half"}
        />
      );
    case "blocked_ips":
      return (
        <BlockedIpsPanel
          period={opt<MailPeriod>(w, "period", "24h")}
          onlyBlocked={opt(w, "only_blocked", false)}
          limit={opt(w, "count", 10)}
          compact={w.size === "half"}
        />
      );
    default:
      return <p className="muted">{t("widgets.unknown")}</p>;
  }
}

/** Options of one widget, edited in place. */
function WidgetOptions({
  w,
  onChange,
}: {
  w: Widget;
  onChange: (options: Record<string, unknown>) => void;
}) {
  const { t } = useTranslation();
  const set = (key: string, value: unknown) =>
    onChange({ ...w.options, [key]: value });
  const select = (key: string, values: (string | number)[], label: string) => (
    <label>
      {label}
      <select
        value={String(w.options[key] ?? "")}
        onChange={(e) =>
          set(
            key,
            typeof values[0] === "number"
              ? Number(e.target.value)
              : e.target.value,
          )
        }
      >
        {values.map((v) => (
          <option key={v} value={v}>
            {key === "period"
              ? t(`mail.periods.${v}`)
              : key === "status"
                ? v
                  ? t(`status.${v}`)
                  : t("jobs.all")
                : key === "kind"
                  ? v
                    ? t(`kind.${v}`)
                    : t("jobs.allKinds")
                  : v}
          </option>
        ))}
      </select>
    </label>
  );
  switch (w.type) {
    case "kpis": {
      const items = opt<string[]>(w, "items", [...KPIS]);
      return (
        <fieldset className="choices">
          <legend>{t("widgets.shownFigures")}</legend>
          {KPIS.map((k) => (
            <label key={k} className="check">
              <input
                type="checkbox"
                checked={items.includes(k)}
                onChange={() =>
                  set(
                    "items",
                    items.includes(k)
                      ? items.filter((x) => x !== k)
                      : KPIS.filter((x) => x === k || items.includes(x)),
                  )
                }
              />
              {t(`widgets.kpi.${k}`)}
            </label>
          ))}
        </fieldset>
      );
    }
    case "jobs":
      return (
        <div className="row">
          {select("count", COUNTS, t("widgets.count"))}
          {select("status", JOB_STATUSES, t("jobs.filter"))}
          {select("kind", JOB_KINDS, t("jobs.kindFilter"))}
        </div>
      );
    case "mail_top":
    case "spam_sources":
      return (
        <div className="row">
          {select("period", PERIODS, t("mail.period"))}
          {select("count", COUNTS, t("widgets.count"))}
        </div>
      );
    case "blocked_ips":
      return (
        <div className="row">
          {select("period", PERIODS, t("mail.period"))}
          {select("count", COUNTS, t("widgets.count"))}
          <label className="check">
            <input
              type="checkbox"
              checked={opt(w, "only_blocked", false)}
              onChange={(e) => set("only_blocked", e.target.checked)}
            />
            {t("widgets.onlyBlocked")}
          </label>
        </div>
      );
    default:
      return <p className="muted small">{t("widgets.noOptions")}</p>;
  }
}

function newId(type: WidgetType, taken: Widget[]): string {
  let n = 1;
  while (taken.some((w) => w.id === `${type.replace("_", "-")}-${n}`)) n++;
  return `${type.replace("_", "-")}-${n}`;
}

/** Packages to update, each counted once: the two servers wait for the same ones. */
function distinctPackages(servers: CarbonioServer[]) {
  const byName = new Map(
    servers.flatMap((s) => s.packages).map((p) => [p.name, p]),
  );
  const packages = [...byName.values()];
  // An agent may send only the first packages of a long list, with the real total.
  const total = Math.max(packages.length, ...servers.map((s) => s.available));
  return { packages, total };
}

/** « Mise à jour Carbonio CE disponible », with the packages and the procedure. */
/** Carbonio CE update: a card that opens on click (servers, packages, what is new). */
export function CarbonioUpdateWidget({
  servers,
  versionsDiffer,
  defaultOpen = false,
}: {
  servers: CarbonioServer[];
  versionsDiffer: boolean;
  /** Details shown from the start (the « Mise à jour Carbonio » tab). */
  defaultOpen?: boolean;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(defaultOpen);
  const { packages: pkgs, total } = distinctPackages(servers);
  const waiting = servers.filter((s) => s.available > 0).length;
  if (total === 0 && !versionsDiffer) return null;
  const roleLabel = (s: CarbonioServer) =>
    t(`carbonioUpdate.role.${s.role}`, { defaultValue: s.role });
  // « carbonio-core 4.6.7-3 → 4.6.7-4 · … (+2) », as in the design
  const shown = pkgs.slice(0, 3);
  const preview =
    shown.map((p) => `${p.name} ${p.installed} → ${p.candidate}`).join(" · ") +
    (total > shown.length ? ` (+${total - shown.length})` : "");
  const checkedAt =
    servers
      .map((s) => s.checked_at)
      .filter((d): d is string => !!d)
      .sort()
      .at(-1) ?? null;
  return (
    <section
      className="carbonio-update stack"
      aria-label={t("carbonioUpdate.title")}
    >
      <div className="carbonio-update-head">
        <Icon name="download" size={20} />
        <button
          type="button"
          className="widget-toggle"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          <span className="carbonio-update-line">
            <strong>
              {t("carbonioUpdate.title")}
              {total > 0 && t("carbonioUpdate.count", { count: total })}
              {waiting > 1 && t("carbonioUpdate.onServers", { n: waiting })}
            </strong>
            {checkedAt && <span className="mono">{formatDate(checkedAt)}</span>}
          </span>
          <span className="carbonio-update-line small">
            {servers
              .filter((s) => s.available > 0)
              .map((s) =>
                t("carbonioUpdate.summary", {
                  count: s.available,
                  agent: s.agent,
                  role: roleLabel(s),
                }),
              )
              .join(" · ")}
          </span>
          {preview && (
            <span className="mono carbonio-update-pkgs">{preview}</span>
          )}
          <span className="carbonio-update-more">
            <Icon name={open ? "arrowUp" : "arrowDown"} size={14} />
            {open ? t("carbonioUpdate.hide") : t("carbonioUpdate.show")}
          </span>
        </button>
        <Link
          className="carbonio-update-link"
          to="/documentation#carbonio-update"
        >
          {t("alerts.carbonioUpdateHow")}
          <Icon name="chevronRight" size={16} />
        </Link>
        <Link className="carbonio-update-link" to="/carbonio-upgrade">
          {t("carbonioUpgrade.launch")}
          <Icon name="chevronRight" size={16} />
        </Link>
      </div>
      {versionsDiffer && (
        <p role="alert" className="alert warn small">
          {t("carbonioUpdate.versionsDiffer", {
            list: servers
              .filter((s) => s.core_version)
              .map((s) => `${s.agent} (${roleLabel(s)}) : ${s.core_version}`)
              .join(", "),
          })}
        </p>
      )}
      {open && (
        <div className="stack carbonio-update-details">
          {servers.map((s) => (
            <div key={s.agent} className="stack">
              <h3>
                {s.agent}{" "}
                <span
                  className={`badge ${s.role === "standby" ? "info" : "ok"}`}
                >
                  {roleLabel(s)}
                </span>{" "}
                <span className="muted small">
                  {t("carbonioUpdate.version", {
                    version: s.core_version ?? "?",
                  })}
                </span>
              </h3>
              {s.available === 0 ? (
                <p className="muted small">{t("carbonioUpdate.upToDate")}</p>
              ) : (
                <div className="table-wrap">
                  <table
                    aria-label={t("carbonioUpdate.packagesOf", {
                      agent: s.agent,
                    })}
                  >
                    <thead>
                      <tr>
                        <th>{t("carbonioUpdate.package")}</th>
                        <th>{t("carbonioUpdate.installed")}</th>
                        <th>{t("carbonioUpdate.candidate")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {s.packages.map((p) => (
                        <tr key={p.name}>
                          <td>
                            <code>{p.name}</code>
                          </td>
                          <td>{p.installed}</td>
                          <td>{p.candidate}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
              {s.available > s.packages.length && (
                <p className="muted small">
                  {t("carbonioUpdate.more", {
                    count: s.available - s.packages.length,
                  })}
                </p>
              )}
              {s.available > 0 && (
                <>
                  <h4>{t("carbonioUpdate.news")}</h4>
                  {s.changes.length === 0 ? (
                    <p className="muted small">{t("carbonioUpdate.noNews")}</p>
                  ) : (
                    s.changes.map((c) => (
                      <details key={c.name}>
                        <summary>
                          <code>{c.name}</code> {c.candidate}
                        </summary>
                        <pre className="small">{c.text}</pre>
                      </details>
                    ))
                  )}
                </>
              )}
              {s.lists_at && (
                <p className="muted small">
                  {t("alerts.carbonioUpdateLists", {
                    when: formatDate(s.lists_at),
                  })}
                </p>
              )}
            </div>
          ))}
          <p className="small">{t("carbonioUpdate.standbyNote")}</p>
        </div>
      )}
    </section>
  );
}

/** « Mise à jour Carbonio » tab: the pending packages, or each server's version. */
function CarbonioUpdates({ d }: { d: Dashboard }) {
  const { t } = useTranslation();
  const servers = d.carbonio_servers ?? [];
  const pending =
    servers.some((s) => s.available > 0) || !!d.carbonio_versions_differ;
  if (pending)
    return (
      <CarbonioUpdateWidget
        servers={servers}
        versionsDiffer={d.carbonio_versions_differ ?? false}
        defaultOpen
      />
    );
  return (
    <section className="card stack" aria-label={t("carbonioUpdate.tabTitle")}>
      <div className="widget-head">
        <h2>
          <span className="widget-icon">
            <Icon name="check" size={18} />
          </span>
          {t("carbonioUpdate.allUpToDate")}
        </h2>
        <Link to="/carbonio-upgrade" className="small">
          {t("carbonioUpdate.openPage")}
        </Link>
      </div>
      {servers.length === 0 ? (
        <p className="muted">{t("carbonioUpdate.noReport")}</p>
      ) : (
        <ul className="plain-list">
          {servers.map((s) => (
            <li key={s.agent}>
              <strong>{s.agent}</strong> (
              {t(`carbonioUpdate.role.${s.role}`, { defaultValue: s.role })}) —{" "}
              {t("carbonioUpdate.version", { version: s.core_version ?? "?" })}
              {s.checked_at && (
                <span className="muted">
                  {" "}
                  ·{" "}
                  {t("carbonioUpdate.checked", {
                    when: formatRelative(s.checked_at),
                  })}
                </span>
              )}
              {s.error && <span className="bad-text"> · {s.error}</span>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** « Services & file d'attente » tab: each Carbonio server's services, then the queue. */
function ServicesPanel() {
  const { t } = useTranslation();
  const [load, reload] = useLoad<MonitoringOverview>(
    () => api.monitoring(),
    [],
    60000,
  );
  return (
    <div className="dash-services">
      <LoadView load={load} reload={reload}>
        {(m) =>
          (m.services ?? []).length === 0 ? (
            <p className="muted">{t("monitoring.noServices")}</p>
          ) : (
            <>
              {(m.services ?? []).map((v) => (
                <CarbonioServicesCard
                  key={v.agent}
                  view={v}
                  queueAlert={m.settings.mail_queue_alert}
                  footer={
                    <CertificatePanel
                      compact
                      view={v}
                      agentId={v.agent_id ?? null}
                      onChange={reload}
                    />
                  }
                />
              ))}
            </>
          )
        }
      </LoadView>
      <MailQueuePanel />
    </div>
  );
}

export function DashboardPage() {
  const { t } = useTranslation();
  const { canManageSettings, user } = useAuth();
  const [stats, reloadStats] = useLoad<Dashboard>(
    () => api.dashboard(),
    [],
    15000,
  );
  const [policies] = useLoad<Policy[]>(() => api.policies(), []);
  const [blocked] = useLoad<LoginSecurity | null>(
    () =>
      canManageSettings
        ? api.mailSecurity("24h", true, 20)
        : Promise.resolve(null),
    [canManageSettings],
    60000,
  );
  const blockedNow =
    blocked.state === "ready" && blocked.data
      ? blocked.data.ips.filter((ip) => ip.recently_blocked && !ip.trusted)
      : [];
  const [saved, setSaved] = useState<Widget[] | null | undefined>(undefined);
  const [draft, setDraft] = useState<Widget[] | null>(null);
  const [adding, setAdding] = useState<WidgetType>("jobs");
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab") as DashTab | null;
  const tab: DashTab =
    asked && WIDGET_TABS.includes(asked) ? asked : "overview";
  const setTab = (next: DashTab) =>
    setParams(next === "overview" ? {} : { tab: next }, { replace: true });

  useEffect(() => {
    api
      .dashboardLayout()
      .then((r) => setSaved(r.widgets))
      .catch(() => setSaved(null)); // the default layout still works
  }, []);

  const allowed = (type: WidgetType) =>
    canManageSettings || !ADMIN_WIDGETS.has(type);
  const layout = (draft ?? saved ?? defaultLayout(canManageSettings)).filter(
    (w) => allowed(w.type),
  );
  const editing = draft !== null;

  const change = (id: string, patch: Partial<Widget>) =>
    setDraft((d) =>
      (d ?? layout).map((w) => (w.id === id ? { ...w, ...patch } : w)),
    );
  const move = (index: number, delta: number) =>
    setDraft((d) => {
      const list = [...(d ?? layout)];
      const [item] = list.splice(index, 1);
      if (item) list.splice(Math.max(0, index + delta), 0, item);
      return list;
    });

  async function save(widgets: Widget[] | null) {
    setError(null);
    try {
      const r = await api.saveDashboardLayout(widgets);
      setSaved(r.widgets);
      setDraft(null);
    } catch (err) {
      setError(t("error", { message: errorMessage(err) }));
    }
  }

  const d = stats.state === "ready" ? stats.data : null;
  const failed = d?.jobs_failed_24h ?? 0;
  const updatesAvailable = distinctPackages(d?.carbonio_servers ?? []).total;
  const without2fa = d?.admins_without_2fa ?? 0;
  const securityIssues = (d?.blacklisted?.length ?? 0) + blockedNow.length;
  const servicesDown = d?.services_down?.length ?? 0;
  const storageIssues = d?.server_disk_alerts?.length ?? 0;
  const shown = editing ? layout : layout.filter((w) => widgetTab(w) === tab);
  const tabs: {
    id: DashTab;
    icon: IconName;
    badge?: { text: string; tone: string };
  }[] = [
    { id: "overview", icon: "dashboard" },
    {
      id: "jobs",
      icon: "swap_horiz",
      badge: failed ? { text: String(failed), tone: "bad" } : undefined,
    },
    {
      id: "storage",
      icon: "hard_drive",
      badge: storageIssues
        ? { text: String(storageIssues), tone: "warn" }
        : undefined,
    },
    {
      id: "security",
      icon: "shield",
      badge: securityIssues
        ? { text: String(securityIssues), tone: "bad" }
        : without2fa
          ? { text: String(without2fa), tone: "warn" }
          : d
            ? { text: t("dashboard.tabs.securityOk"), tone: "ok" }
            : undefined,
    },
    ...(canManageSettings
      ? [
          {
            id: "services" as const,
            icon: "server" as const,
            badge: servicesDown
              ? { text: String(servicesDown), tone: "bad" }
              : d?.mail_queue_total
                ? { text: String(d.mail_queue_total), tone: "warn" }
                : d
                  ? { text: t("dashboard.tabs.securityOk"), tone: "ok" }
                  : undefined,
          },
        ]
      : []),
    {
      id: "updates",
      icon: "download",
      badge: updatesAvailable
        ? { text: String(updatesAvailable), tone: "warn" }
        : d?.carbonio_versions_differ
          ? { text: "≠", tone: "warn" }
          : undefined,
    },
    { id: "analytics", icon: "chart" },
  ];

  return (
    <>
      <div className="page-head">
        <div>
          <h1>{t("dashboard.title")}</h1>
          <p className="muted page-sub">{t("dashboard.subtitle")}</p>
        </div>
        {!editing ? (
          <button
            type="button"
            className="secondary with-icon"
            disabled={saved === undefined}
            onClick={() => setDraft(layout)}
          >
            <Icon name="tune" size={18} />
            {t("widgets.customize")}
          </button>
        ) : (
          <span className="actions">
            <button type="button" onClick={() => void save(draft)}>
              {t("widgets.save")}
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() => {
                if (window.confirm(t("widgets.confirmReset"))) void save(null);
              }}
            >
              {t("widgets.reset")}
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() => setDraft(null)}
            >
              {t("widgets.cancel")}
            </button>
          </span>
        )}
      </div>
      {stats.state === "ready" && stats.data.maintenance_until && (
        <p role="status" className="alert warn">
          {t("maintenance.banner", {
            date: formatDate(stats.data.maintenance_until),
          })}{" "}
          {canManageSettings && (
            <Link to="/settings?tab=storage">{t("maintenance.title")}</Link>
          )}
        </p>
      )}
      {stats.state === "ready" &&
        (stats.data.services_down?.length ?? 0) > 0 && (
          <p role="alert" className="alert error">
            {t("alerts.servicesDown", {
              list: stats.data.services_down?.join(", "),
            })}{" "}
            <Link to="/monitoring">{t("alerts.seeMonitoring")}</Link>
          </p>
        )}
      {d?.standby && (
        <StandbyAlert s={d.standby} canManage={canManageSettings} />
      )}
      {stats.state === "ready" &&
        (stats.data.server_disk_alerts ?? []).map((a) => (
          <p key={a.agent} role="alert" className="alert error">
            {a.disk &&
              t("alerts.serverDisk", {
                agent: a.agent,
                pct: a.pct,
                free: formatBytes(a.free),
              })}{" "}
            {a.logs &&
              t("alerts.serverLogs", {
                agent: a.agent,
                size: formatBytes(a.log_bytes),
                largest: a.largest ?? "?",
              })}{" "}
            <Link to="/documentation#monitoring--disque-des-serveurs-carbonio">
              {t("alerts.serverDiskHow")}
            </Link>
          </p>
        ))}
      {stats.state === "ready" && stats.data.stuck_mail && (
        <p role="alert" className="alert warn">
          {t(
            stats.data.stuck_mail.partial
              ? "alerts.stuckMailPartial"
              : "alerts.stuckMail",
            {
              count: stats.data.stuck_mail.count,
              oldest: formatDate(stats.data.stuck_mail.oldest),
            },
          )}{" "}
          <Link to="/monitoring">{t("alerts.seeQueue")}</Link>
        </p>
      )}
      {stats.state === "ready" && (stats.data.blacklisted?.length ?? 0) > 0 && (
        <p role="alert" className="alert error">
          {t("alerts.blacklisted", {
            list: stats.data.blacklisted?.join(", "),
          })}{" "}
          <Link to="/monitoring">{t("alerts.seeMonitoring")}</Link>
        </p>
      )}
      {blockedNow.length > 0 && (
        <p role="alert" className="alert error">
          {t("alerts.ipBlocked", {
            count: blockedNow.length,
            list: blockedNow.map((ip) => ip.ip).join(", "),
          })}{" "}
          <Link to="/blocking?tab=ips">{t("alerts.seeBlocked")}</Link>
        </p>
      )}
      {policies.state === "ready" && !policies.data.some((p) => p.enabled) && (
        <p role="alert" className="alert warn">
          {t("alerts.noPolicy")}{" "}
          <Link to="/policies">{t("alerts.createPolicy")}</Link>
        </p>
      )}
      {stats.state === "ready" && (stats.data.passwords_expiring ?? 0) > 0 && (
        <p role="alert" className="alert warn">
          {t("alerts.passwords", {
            count: stats.data.passwords_expiring,
            days: stats.data.password_alert_days,
          })}{" "}
          <Link
            to={
              "/accounts?" +
              new URLSearchParams(
                (stats.data.password_filter ?? []).map((f) => ["f", f]),
              ).toString()
            }
          >
            {t("alerts.seeAccounts")}
          </Link>
        </p>
      )}
      {stats.state === "ready" &&
        stats.data.accounts - stats.data.protected_24h > 0 && (
          <p role="alert" className="alert warn">
            {t("alerts.unprotected", {
              count: stats.data.accounts - stats.data.protected_24h,
            })}{" "}
            <Link to={LINKS.unprotected}>{t("alerts.seeAccounts")}</Link>
          </p>
        )}
      {error && (
        <p role="alert" className="alert error">
          {error}
        </p>
      )}
      {!editing && (
        <div
          className="dash-tabs"
          role="tablist"
          aria-label={t("dashboard.tabs.label")}
        >
          {tabs.map((x) => (
            <button
              key={x.id}
              type="button"
              role="tab"
              id={`dash-tab-${x.id}`}
              aria-selected={tab === x.id}
              aria-controls="dash-panel"
              onClick={() => setTab(x.id)}
            >
              <Icon name={x.icon} size={18} />
              {t(`dashboard.tabs.${x.id}`)}
              {x.badge && (
                <span className={`tab-badge ${x.badge.tone}`}>
                  {x.badge.text}
                </span>
              )}
            </button>
          ))}
        </div>
      )}
      {!editing && tab === "security" && without2fa > 0 && (
        <p role="alert" className="alert warn">
          {t("alerts.no2fa", { count: without2fa })}{" "}
          {!user?.totp_enabled && (
            <>
              <Link to="/me">{t("alerts.enable2fa")}</Link> ·{" "}
            </>
          )}
          <Link to="/users">{t("alerts.seeUsers")}</Link>
        </p>
      )}
      <div
        id="dash-panel"
        role={editing ? undefined : "tabpanel"}
        aria-labelledby={editing ? undefined : `dash-tab-${tab}`}
      >
        {editing && (
          <div className="card row widget-add">
            <label>
              {t("widgets.add")}
              <select
                value={adding}
                onChange={(e) => setAdding(e.target.value as WidgetType)}
              >
                {WIDGET_TYPES.filter(allowed).map((type) => (
                  <option key={type} value={type}>
                    {t(`widgets.types.${type}`)}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className="align-end"
              onClick={() =>
                setDraft((d) => {
                  const list = d ?? layout;
                  return [
                    ...list,
                    {
                      id: newId(adding, list),
                      type: adding,
                      size: "full",
                      options: defaultOptions(adding),
                    },
                  ];
                })
              }
            >
              {t("widgets.addButton")}
            </button>
            <p className="muted small grow">{t("widgets.help")}</p>
          </div>
        )}
        {!editing && tab === "analytics" ? (
          <AnalyticsPanel />
        ) : (
          <>
            {!editing && tab === "updates" && d && <CarbonioUpdates d={d} />}
            {!editing && tab === "services" && canManageSettings && (
              <ServicesPanel />
            )}
            {shown.length === 0 &&
              tab !== "overview" &&
              tab !== "updates" &&
              tab !== "services" &&
              !editing && <p className="muted">{t("widgets.emptyTab")}</p>}
            {layout.length === 0 && editing && (
              <p className="muted">{t("widgets.empty")}</p>
            )}
            <div className="dash-grid">
              {shown.map((w) => {
                const index = layout.indexOf(w);
                const title = w.title || t(`widgets.types.${w.type}`);
                return (
                  <section
                    key={w.id}
                    className={`widget widget-${w.type} ${w.size === "half" ? "half" : "full"}${editing ? " editing" : ""}`}
                    aria-label={title}
                  >
                    <div className="widget-head">
                      <h2>
                        <span className="widget-icon">
                          <Icon
                            name={WIDGET_ICONS[w.type] ?? "dashboard"}
                            size={18}
                          />
                        </span>
                        {title}
                      </h2>
                      {!editing && widgetLink(w) && (
                        <Link to={widgetLink(w) ?? "/"} className="small">
                          {t("widgets.seeAll")}
                        </Link>
                      )}
                      {editing && (
                        <span className="actions">
                          <button
                            type="button"
                            className="small secondary"
                            disabled={index === 0}
                            aria-label={t("widgets.up", { title })}
                            onClick={() => move(index, -1)}
                          >
                            ↑
                          </button>
                          <button
                            type="button"
                            className="small secondary"
                            disabled={index === layout.length - 1}
                            aria-label={t("widgets.down", { title })}
                            onClick={() => move(index, 1)}
                          >
                            ↓
                          </button>
                          <button
                            type="button"
                            className="small secondary"
                            onClick={() =>
                              change(w.id, {
                                size: w.size === "half" ? "full" : "half",
                              })
                            }
                          >
                            {w.size === "half"
                              ? t("widgets.fullWidth")
                              : t("widgets.halfWidth")}
                          </button>
                          <button
                            type="button"
                            className="small secondary"
                            aria-label={t("widgets.remove", { title })}
                            onClick={() =>
                              setDraft((d) =>
                                (d ?? layout).filter((x) => x.id !== w.id),
                              )
                            }
                          >
                            {t("widgets.removeShort")}
                          </button>
                        </span>
                      )}
                    </div>
                    {editing && (
                      <div className="widget-options">
                        <label>
                          {t("widgets.tab")}
                          <select
                            value={widgetTab(w)}
                            onChange={(e) =>
                              change(w.id, {
                                options: withTab(w, e.target.value as DashTab),
                              })
                            }
                          >
                            {WIDGET_TABS.map((x) => (
                              <option key={x} value={x}>
                                {t(`dashboard.tabs.${x}`)}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label>
                          {t("widgets.title")}
                          <input
                            value={w.title ?? ""}
                            maxLength={80}
                            placeholder={t(`widgets.types.${w.type}`)}
                            onChange={(e) =>
                              change(w.id, { title: e.target.value || null })
                            }
                          />
                        </label>
                        <WidgetOptions
                          w={w}
                          onChange={(options) => change(w.id, { options })}
                        />
                      </div>
                    )}
                    <WidgetBody
                      w={w}
                      refresh={tick}
                      stats={stats}
                      reloadStats={reloadStats}
                      onQueued={() => setTick((n) => n + 1)}
                    />
                  </section>
                );
              })}
              {!editing && tab === "overview" && d?.standby && (
                <StandbyCard s={d.standby} canManage={canManageSettings} />
              )}
              {!editing &&
                tab === "overview" &&
                d &&
                (d.storage?.length ?? 0) > 0 && (
                  <DiskCapacity d={d} onDetails={() => setTab("storage")} />
                )}
            </div>
            {!editing && tab === "security" && (
              <>
                <ServerCertificateCard />
                {d && <Versions d={d} />}
              </>
            )}
          </>
        )}
      </div>
    </>
  );
}

/** CarboRewind's own version and each agent's, against the package the server offers. */
function Versions({ d }: { d: Dashboard }) {
  const { t } = useTranslation();
  const v = d.server_version;
  if (!v) return null;
  const agents = d.agent_versions ?? [];
  return (
    <section className="card versions" aria-label={t("versions.title")}>
      <div className="card-head">
        <h2>
          <span className="card-icon">
            <Icon name="server" size={20} />
          </span>
          {t("versions.title")}
        </h2>
        <p className="versions-server small">
          <strong className="mono">CarboRewind {v.version}</strong>
          {v.commit && (
            <span className="muted">
              {" "}
              · {t("versions.build", { commit: v.commit })}
              {v.commit_date && (
                <> {t("versions.of", { date: formatDate(v.commit_date) })}</>
              )}
            </span>
          )}
          {v.installed_at && (
            <span className="muted">
              {" "}
              · {t("versions.installed", { date: formatDate(v.installed_at) })}
            </span>
          )}
        </p>
      </div>
      {agents.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("versions.agent")}</th>
                <th>{t("versions.version")}</th>
                <th>{t("versions.state")}</th>
              </tr>
            </thead>
            <tbody>
              {agents.map((a) => (
                <tr key={a.agent}>
                  <td>
                    {a.agent}{" "}
                    <span className="muted small">
                      {t(`versions.role.${a.role}`, { defaultValue: a.role })}
                    </span>
                  </td>
                  <td>
                    <span className="mono">{a.release ?? "—"}</span>
                    {a.commit && (
                      <span className="muted small">
                        {" "}
                        {t("versions.build", { commit: a.commit })}
                        {a.built && <> · {a.built}</>}
                      </span>
                    )}
                  </td>
                  <td>
                    {a.up_to_date === true && (
                      <span className="pill dot ok">
                        {t("versions.upToDate")}
                      </span>
                    )}
                    {a.up_to_date === false && (
                      <span
                        className="pill dot warn"
                        title={a.update_error ?? undefined}
                      >
                        {a.update_error
                          ? t("versions.updateFailed")
                          : t("versions.updatePending")}
                      </span>
                    )}
                    {a.up_to_date === null && (
                      <span className="muted small">
                        {t("versions.noPackage")}
                      </span>
                    )}
                    {a.update_error && (
                      <span className="muted small"> {a.update_error}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {d.agent_package && (
        <p className="muted small">
          {t("versions.package", { version: d.agent_package })}
        </p>
      )}
    </section>
  );
}
