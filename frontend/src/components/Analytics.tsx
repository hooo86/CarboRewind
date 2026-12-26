/** Dashboard → Analytique: backup trends of the last 7 / 30 / 90 days and the breakdown by
 * direction (DG / DR), after the Stitch mockup « tableau de bord analytique ». */

import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { Analytics, AnalyticsDays } from "../api/types";
import { Icon } from "./Icon";
import { LoadView, useLoad } from "./common";
import { formatBytes, formatDate } from "../utils/format";

const DAYS: AnalyticsDays[] = [7, 30, 90];

function pct(value: number | null, digits = 2): string {
  if (value === null) return "—";
  return `${value.toLocaleString(undefined, { maximumFractionDigits: digits })} %`;
}

function rateTone(rate: number | null): string {
  if (rate === null) return "";
  return rate >= 99 ? "ok" : rate >= 95 ? "warn" : "bad";
}

function VolumeChart({ a }: { a: Analytics }) {
  const { t } = useTranslation();
  const points = a.volume;
  const W = 520;
  const H = 150;
  const PAD_L = 64;
  const PAD_B = 22;
  const values = points.map((p) => p.stored_bytes);
  const max = Math.max(...values, 1);
  const rawMin = Math.min(...values);
  // Keep a margin under the curve so a slow growth still reads as a slope.
  const min = Math.max(0, rawMin - (max - rawMin || max) * 0.25);
  const span = max - min || 1;
  const x = (i: number) =>
    PAD_L + (i * (W - PAD_L - 8)) / Math.max(points.length - 1, 1);
  const y = (v: number) => 8 + (1 - (v - min) / span) * (H - PAD_B - 16);
  const line = points
    .map((p, i) => `${i ? "L" : "M"}${x(i)},${y(p.stored_bytes)}`)
    .join(" ");
  const area = `${line} L${x(points.length - 1)},${H - PAD_B} L${x(0)},${H - PAD_B} Z`;
  const ticks = [max, min + span / 2, min];
  const labels = [0, Math.floor((points.length - 1) / 2), points.length - 1];
  const first = points[0]?.stored_bytes ?? 0;
  const last = points[points.length - 1]?.stored_bytes ?? 0;
  return (
    <section className="card an-card" aria-label={t("analytics.volume")}>
      <div className="an-card-head">
        <div>
          <h3>{t("analytics.volume")}</h3>
          <p className="muted small">
            {t("analytics.volumeSub", {
              days: a.days,
              from: formatBytes(first),
              to: formatBytes(last),
            })}
          </p>
        </div>
        <span className="mono accent-text">{formatBytes(last)}</span>
      </div>
      <svg
        className="an-chart"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={t("analytics.volumeSub", {
          days: a.days,
          from: formatBytes(first),
          to: formatBytes(last),
        })}
      >
        {ticks.map((v) => (
          <g key={v}>
            <line
              x1={PAD_L}
              x2={W - 8}
              y1={y(v)}
              y2={y(v)}
              className="an-grid"
            />
            <text
              x={PAD_L - 8}
              y={y(v) + 4}
              className="an-axis"
              textAnchor="end"
            >
              {formatBytes(v)}
            </text>
          </g>
        ))}
        <path d={area} className="an-area" />
        <path d={line} className="an-line" />
        {labels.map((i) =>
          points[i] ? (
            <g key={i}>
              <circle
                cx={x(i)}
                cy={y(points[i].stored_bytes)}
                r={3.5}
                className="an-dot"
              />
              <text
                x={x(i)}
                y={H - 4}
                className="an-axis"
                textAnchor={
                  i === 0 ? "start" : i === points.length - 1 ? "end" : "middle"
                }
              >
                {new Date(points[i].day).toLocaleDateString(undefined, {
                  day: "2-digit",
                  month: "2-digit",
                })}
              </text>
            </g>
          ) : null,
        )}
      </svg>
    </section>
  );
}

function Runs({ a }: { a: Analytics }) {
  const { t } = useTranslation();
  const { succeeded, failed, partial } = a.current;
  const total = succeeded + failed + partial;
  const rows = [
    { key: "ok", label: t("analytics.succeeded"), value: succeeded },
    { key: "warn", label: t("analytics.partial"), value: partial },
    { key: "bad", label: t("analytics.failed"), value: failed },
  ];
  const rate = a.current.success_rate;
  return (
    <section
      className="card an-card"
      aria-label={t("analytics.runs", { days: a.days })}
    >
      <div className="an-card-head">
        <div>
          <h3>{t("analytics.runs", { days: a.days })}</h3>
          <p className="muted small">
            {t("analytics.runsSub", {
              count: succeeded + failed,
              n: (succeeded + failed).toLocaleString(),
            })}
          </p>
        </div>
        {rate !== null && (
          <span className={`pill ${rateTone(rate)}`}>
            {rate >= 99 ? t("analytics.slaOk") : t("analytics.slaKo")}
          </span>
        )}
      </div>
      <div className="an-bars">
        {rows.map((r) => {
          const share = total ? (100 * r.value) / total : 0;
          return (
            <div key={r.key} className="an-bar">
              <div className="an-bar-head">
                <span>{r.label}</span>
                <span className={`mono ${r.key}-text`}>
                  {r.value.toLocaleString()} (
                  {pct(Math.round(share * 100) / 100)})
                </span>
              </div>
              <div className="gauge-bar">
                <span
                  className={`gauge-fill ${r.key}`}
                  style={{ width: `${Math.max(share, r.value ? 2 : 0)}%` }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}

function AnalyticsBody({ a }: { a: Analytics }) {
  const { t } = useTranslation();
  const rate = a.current.success_rate;
  const prev = a.previous.success_rate;
  const delta = rate !== null && prev !== null ? rate - prev : null;
  const growthPct =
    a.stored_bytes - a.growth_bytes > 0
      ? (100 * a.growth_bytes) / (a.stored_bytes - a.growth_bytes)
      : null;
  const totals = a.entities.reduce(
    (s, e) => ({
      accounts: s.accounts + e.accounts,
      stored: s.stored + e.stored_bytes,
    }),
    { accounts: 0, stored: 0 },
  );
  return (
    <>
      <section className="tiles hero" aria-label={t("analytics.title")}>
        <div className={`tile hero ${rateTone(rate)}`}>
          <span className="tile-icon">
            <Icon name="check" size={20} />
          </span>
          <span className="tile-label">{t("analytics.successRate")}</span>
          <span className="tile-value">{pct(rate)}</span>
          <span className="tile-sub">
            {delta === null
              ? t("analytics.noPrevious")
              : t("analytics.vsPrevious", {
                  delta: `${delta >= 0 ? "+" : ""}${pct(Math.round(delta * 100) / 100)}`,
                })}
          </span>
        </div>
        <div className="tile hero">
          <span className="tile-icon">
            <Icon name="speed" size={20} />
          </span>
          <span className="tile-label">{t("analytics.throughput")}</span>
          <span className="tile-value">
            {a.throughput_bps === null
              ? "—"
              : `${formatBytes(a.throughput_bps)}/s`}
          </span>
          <span className="tile-sub">{t("analytics.throughputSub")}</span>
        </div>
        <div className="tile hero">
          <span className="tile-icon">
            <Icon name="timer" size={20} />
          </span>
          <span className="tile-label">{t("analytics.duration")}</span>
          <span className="tile-value">
            {a.avg_duration_s === null
              ? "—"
              : a.avg_duration_s < 120
                ? `${a.avg_duration_s.toLocaleString(undefined, { maximumFractionDigits: 1 })} s`
                : `${Math.round(a.avg_duration_s / 60)} min`}
          </span>
          <span className="tile-sub">{t("analytics.durationSub")}</span>
        </div>
        <div className="tile hero">
          <span className="tile-icon">
            <Icon name="traffic" size={20} />
          </span>
          <span className="tile-label">{t("analytics.growth")}</span>
          <span className="tile-value">+{formatBytes(a.growth_bytes)}</span>
          <span className="tile-sub">
            {growthPct === null
              ? t("analytics.growthSubNone")
              : t("analytics.growthSub", {
                  pct: growthPct.toLocaleString(undefined, {
                    maximumFractionDigits: 1,
                  }),
                })}
          </span>
        </div>
      </section>
      <div className="an-grid2">
        <VolumeChart a={a} />
        <Runs a={a} />
      </div>
      <div className="section-head">
        <h2>{t("analytics.byDirection")}</h2>
        <span className="mono muted small">
          {t("analytics.totals", {
            accounts: totals.accounts.toLocaleString(),
            stored: formatBytes(totals.stored),
          })}
        </span>
      </div>
      <div className="table-wrap card flush">
        <table className="an-table">
          <thead>
            <tr>
              <th>{t("analytics.entity")}</th>
              <th className="num">{t("analytics.accounts")}</th>
              <th className="num">{t("analytics.mailVolume")}</th>
              <th className="num">{t("analytics.stored")}</th>
              <th>{t("analytics.success")}</th>
              <th>{t("analytics.lastSync")}</th>
            </tr>
          </thead>
          <tbody>
            {a.entities.map((e) => (
              <tr key={e.id ?? "none"}>
                <td>
                  {e.name ?? (
                    <span className="muted">{t("analytics.noUnit")}</span>
                  )}
                </td>
                <td className="num mono">{e.accounts.toLocaleString()}</td>
                <td className="num mono">{formatBytes(e.used_bytes)}</td>
                <td className="num mono">{formatBytes(e.stored_bytes)}</td>
                <td>
                  <span className={`pill ${rateTone(e.success_rate)}`}>
                    {pct(e.success_rate, 1)}
                  </span>
                </td>
                <td className="mono">
                  {e.last_backup_at ? formatDate(e.last_backup_at) : "—"}
                </td>
              </tr>
            ))}
            {a.entities.length === 0 && (
              <tr>
                <td colSpan={6} className="muted">
                  {t("analytics.empty")}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}

export function AnalyticsPanel() {
  const { t } = useTranslation();
  const [days, setDays] = useState<AnalyticsDays>(30);
  const [unit, setUnit] = useState<string>("");
  const [state] = useLoad<Analytics>(
    () => api.analytics(days, unit || null),
    [days, unit],
    60000,
  );
  const directions = state.state === "ready" ? state.data.directions : [];
  return (
    <>
      <div className="section-head">
        <h2>
          <Icon name="chart" size={20} /> {t("analytics.title")}
        </h2>
        <div className="row-inline">
          <div
            className="segmented"
            role="group"
            aria-label={t("analytics.period")}
          >
            {DAYS.map((d) => (
              <button
                key={d}
                type="button"
                aria-pressed={days === d}
                onClick={() => setDays(d)}
              >
                {t("analytics.days", { count: d })}
              </button>
            ))}
          </div>
          <select
            aria-label={t("analytics.direction")}
            value={unit}
            onChange={(e) => setUnit(e.target.value)}
          >
            <option value="">
              {t("analytics.allDirections", {
                count: directions.reduce<number>((s, e) => s + e.accounts, 0),
              })}
            </option>
            {directions.map((e) => (
              <option key={e.id} value={e.id ?? ""}>
                {e.name} ({e.accounts})
              </option>
            ))}
          </select>
        </div>
      </div>
      <LoadView load={state}>{(a) => <AnalyticsBody a={a} />}</LoadView>
    </>
  );
}
