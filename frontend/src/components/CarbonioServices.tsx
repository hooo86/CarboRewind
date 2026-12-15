import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { TFunction } from "i18next";

import type { ServiceState, ServicesView } from "../api/types";
import { formatDate } from "../utils/format";

const isCheck = (svc: ServiceState) =>
  svc.source === "mta" || svc.source === "guard";

function serviceName(svc: ServiceState, t: TFunction): string {
  if (svc.source === "port") return `port ${svc.name.replace(/^port:/, "")}`;
  if (isCheck(svc))
    return t(`monitoring.check.${svc.name.replace(/[:.]/g, "_")}`, {
      defaultValue: svc.name,
    });
  return svc.name;
}

function serviceState(svc: ServiceState, t: TFunction): string {
  if (svc.ok === null) return t("monitoring.unknown");
  if (isCheck(svc))
    return svc.ok ? t("monitoring.checkOk") : t("monitoring.checkBad");
  return svc.ok ? t("monitoring.running") : t("monitoring.stopped");
}

/** The services of one Carbonio server: a two-column list, the mail queue in the header. */
export function CarbonioServicesCard({
  view,
  queueAlert,
  footer,
}: {
  view: ServicesView;
  /** Queue size from which it shows in red (0 = never). */
  queueAlert: number;
  /** Shown under the list (the TLS certificate on the dashboard). */
  footer?: ReactNode;
}) {
  const { t } = useTranslation();
  const known = view.services.filter((s) => s.ok !== null);
  const up = known.filter((s) => s.ok).length;
  const allUp = !view.stale && up === view.services.length;
  const queueBad =
    view.queue_total !== null &&
    queueAlert > 0 &&
    view.queue_total >= queueAlert;
  return (
    <section
      className="card svc-card"
      aria-label={t("monitoring.servicesOf", {
        agent: view.agent,
        date: "",
      })}
    >
      <header className="svc-head">
        <div className="svc-info">
          <div className="svc-title">
            <h2>{t("monitoring.services")}</h2>
            <span className="host-badge">{view.agent}</span>
          </div>
          <p className="svc-meta">
            {view.checked_at
              ? t("monitoring.checkedAt", { date: formatDate(view.checked_at) })
              : t("monitoring.noCheck")}
            {view.queue_total !== null && (
              <>
                {" — "}
                <span className={queueBad ? "bad-text" : undefined}>
                  {t("monitoring.queueLabel")}{" "}
                  <strong>
                    {t("monitoring.queueCount", { count: view.queue_total })}
                  </strong>
                </span>{" "}
                <span className="muted">
                  (
                  {Object.entries(view.queue ?? {})
                    .map(([k, n]) => `${k} ${n}`)
                    .join(", ")}
                  )
                </span>
              </>
            )}
          </p>
        </div>
        <span className={`pill dot ${allUp ? "ok" : "bad"}`}>
          {t("monitoring.activeCount", {
            up,
            total: view.services.length,
          })}
        </span>
      </header>
      {view.stale && (
        <p className="alert warn svc-alert">{t("monitoring.servicesStale")}</p>
      )}
      <ul className="svc-list">
        {view.services.map((svc) => {
          const tone = svc.ok === false ? "bad" : svc.ok ? "ok" : "muted";
          const state = serviceState(svc, t);
          return (
            <li
              key={svc.name}
              className={`svc-row ${tone}`}
              title={
                svc.ok === false && svc.since
                  ? t("monitoring.downSince", { date: formatDate(svc.since) })
                  : undefined
              }
            >
              <span className="svc-left">
                <span className={`svc-dot ${tone}`} aria-hidden="true" />
                <span className="svc-name">{serviceName(svc, t)}</span>
                {svc.detail && (svc.ok === false || svc.source === "guard") && (
                  <span className="muted small svc-detail">{svc.detail}</span>
                )}
              </span>
              <span className="svc-right">
                {svc.source === "port" && svc.port != null && (
                  <span className="port-tag">{svc.port}</span>
                )}
                <span className={`pill dot ${tone}`}>{state}</span>
              </span>
            </li>
          );
        })}
      </ul>
      {view.errors.length > 0 && (
        <p className="muted small svc-alert">{view.errors.join(" ; ")}</p>
      )}
      {footer}
    </section>
  );
}
