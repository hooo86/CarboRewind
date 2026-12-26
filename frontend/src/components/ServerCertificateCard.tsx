import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import { ApiError } from "../api/client";
import { api } from "../api/endpoints";
import type { CarbonioCertificate, ServerCertificate } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { formatDate } from "../utils/format";
import { errorMessage } from "./common";
import { Icon } from "./Icon";

const BADGE = { ok: "ok", warning: "warn", error: "bad" } as const;
const RANK = { ok: 0, warning: 1, error: 2 } as const;

/** HTTPS certificate of the CarboRewind server: what the proxy serves, its expiry and, with
 * Let's Encrypt through Cloudflare, the automatic renewals (dashboard). */
export function ServerCertificateCard() {
  const { t } = useTranslation();
  const { canManageSettings } = useAuth();
  const [view, setView] = useState<ServerCertificate | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [force, setForce] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const load = useCallback(() => {
    api
      .serverCertificate()
      .then((v) => {
        setView(v);
        setError(null);
      })
      .catch((e: unknown) => {
        // An older server (no such route) or no access: no card rather than an error.
        if (e instanceof ApiError && (e.status === 403 || e.status === 404))
          return;
        setError(errorMessage(e));
      });
  }, []);

  useEffect(load, [load]);
  // While a renewal is pending, follow it (the acme service polls every 30 s).
  useEffect(() => {
    if (!view?.renew_pending) return;
    const id = window.setInterval(load, 15000);
    return () => window.clearInterval(id);
  }, [view?.renew_pending, load]);

  if (error) {
    return (
      <section className="card server-cert" aria-label={t("serverCert.title")}>
        <h2>{t("serverCert.title")}</h2>
        <p className="error">{t("error", { message: error })}</p>
      </section>
    );
  }
  if (!view) return null;
  const attempt = view.acme?.last_attempt ?? null;
  // Renewed by the acme service: Let's Encrypt, or the local CA again.
  const renewable = view.mode === "cloudflare" || view.mode === "local_ca";
  const carbonio = view.carbonio ?? [];
  const severity =
    RANK[view.carbonio_severity ?? "ok"] > RANK[view.severity]
      ? (view.carbonio_severity ?? "ok")
      : view.severity;

  const renew = () => {
    setBusy(true);
    setMessage(null);
    api
      .renewServerCertificate(force)
      .then(() => {
        setMessage(t("serverCert.requested"));
        setForce(false);
        load();
      })
      .catch((e: unknown) => setMessage(errorMessage(e)))
      .finally(() => setBusy(false));
  };

  return (
    <section className="card server-cert" aria-label={t("serverCert.title")}>
      <div className="card-head">
        <h2>
          <span className="card-icon">
            <Icon name="lock" size={20} />
          </span>
          {t("serverCert.title")}{" "}
          <span className={`pill dot ${BADGE[severity]}`}>
            {t(`serverCert.severity.${severity}`)}
          </span>
        </h2>
        <p className="muted small">
          {t(`serverCert.mode.${view.mode}`)}
          {view.acme?.staging && <> · {t("serverCert.staging")}</>}
        </p>
      </div>
      <div className="cert-grid">
        {view.certificates.map((entry) => (
          <ServedCertificate key={entry.role} entry={entry} />
        ))}
        {carbonio.map((entry) => (
          <CarbonioCert
            key={entry.agent_id}
            entry={entry}
            admin={canManageSettings}
          />
        ))}
      </div>
      {attempt && !attempt.ok && view.acme?.output && (
        <details>
          <summary>{t("serverCert.output")}</summary>
          <pre className="server-cert-output">{view.acme.output}</pre>
        </details>
      )}
      {renewable && view.renew_pending && (
        <p className="muted" role="status">
          {t("serverCert.pending", {
            date: formatDate(view.renew_pending.at),
            by: view.renew_pending.by,
          })}
        </p>
      )}
      {message && (
        <p className="muted" role="status">
          {message}
        </p>
      )}
      {view.mode === "local_ca" && (
        <p className="muted small">{t("serverCert.localHint")}</p>
      )}
      {view.mode === "custom" && (
        <p className="muted small">{t("serverCert.customHint")}</p>
      )}
      {renewable &&
        view.acme &&
        (attempt ||
          view.acme.last_success ||
          view.acme.next_check ||
          (canManageSettings && !view.renew_pending)) && (
          <footer className="cert-foot">
            <div className="cert-foot-facts small">
              {attempt && (
                <span>
                  <span className="muted">
                    {t("serverCert.labelled", {
                      label: t("serverCert.lastAttempt"),
                    })}
                  </span>{" "}
                  <span className="mono">
                    {attempt.at ? formatDate(attempt.at) : "—"}
                  </span>{" "}
                  <span className={`pill ${attempt.ok ? "ok" : "bad"}`}>
                    {attempt.ok
                      ? attempt.renewed
                        ? t("serverCert.attemptRenewed")
                        : t("serverCert.attemptOk")
                      : t("serverCert.attemptFailed")}
                  </span>
                  {attempt.error && (
                    <span className="muted"> {attempt.error}</span>
                  )}
                </span>
              )}
              {view.acme.last_success && (
                <span>
                  <span className="muted">
                    {t("serverCert.labelled", {
                      label: t("serverCert.lastSuccess"),
                    })}
                  </span>{" "}
                  <span className="mono">
                    {formatDate(view.acme.last_success)}
                  </span>
                </span>
              )}
              {view.acme.next_check && (
                <span>
                  <span className="muted">
                    {t("serverCert.labelled", {
                      label: t("serverCert.nextCheck"),
                    })}
                  </span>{" "}
                  <span className="mono">
                    {formatDate(view.acme.next_check)}
                  </span>
                </span>
              )}
            </div>
            {canManageSettings && !view.renew_pending && (
              <div className="server-cert-actions">
                <label title={t("serverCert.forceHint")}>
                  <input
                    type="checkbox"
                    checked={force}
                    onChange={(e) => setForce(e.target.checked)}
                  />{" "}
                  {t("serverCert.force")}
                </label>
                <button
                  type="button"
                  className="with-icon"
                  disabled={busy}
                  onClick={renew}
                >
                  <Icon name="resume" /> {t("serverCert.renew")}
                </button>
              </div>
            )}
          </footer>
        )}
    </section>
  );
}

type Served = ServerCertificate["certificates"][number];

/** One certificate nginx serves: for the public name (browsers) or the server name (agents). */
function ServedCertificate({ entry }: { entry: Served }) {
  const { t } = useTranslation();
  const cert = entry.certificate;
  const level =
    !cert || cert.days_left <= 0
      ? "bad"
      : cert.days_left <= entry.alert_days
        ? "warn"
        : "ok";
  const others = cert ? cert.names.filter((n) => n !== entry.name) : [];
  return (
    <div className="server-cert-entry">
      <div className="cert-top">
        <div>
          <div className="mono cert-name">{entry.name}</div>
          <div className="muted small">
            {t(`serverCert.role.${entry.role}`)} ·{" "}
            {t(`serverCert.kind.${entry.kind}`)}
          </div>
        </div>
        <span className={`pill ${level}`}>
          {cert
            ? cert.days_left <= 0
              ? t("serverCert.expired")
              : t("serverCert.daysLeft", { days: Math.floor(cert.days_left) })
            : t("serverCert.attemptFailed")}
        </span>
      </div>
      {cert ? (
        <dl className="cert-facts">
          <div>
            <dt>{t("serverCert.issuer")}</dt>
            <dd>
              {cert.issuer}
              {cert.issuer_org && cert.issuer_org !== cert.issuer && (
                <> ({cert.issuer_org})</>
              )}
            </dd>
          </div>
          <div>
            <dt>{t("serverCert.expires")}</dt>
            <dd>
              <span className="mono">{formatDate(cert.not_after)}</span>
              <br />
              <span className="muted small">
                {t("serverCert.alertAt", { days: entry.alert_days })}
              </span>
            </dd>
          </div>
          {others.length > 0 && (
            <div className="wide">
              <dt>{t("serverCert.names")}</dt>
              <dd className="mono">{cert.names.join(", ")}</dd>
            </div>
          )}
        </dl>
      ) : (
        <p className="error">
          {t("serverCert.unreachable", { error: entry.error ?? "?" })}
        </p>
      )}
    </div>
  );
}

/** Carbonio's certificate on one agent (reported every hour, renewed by the agent). */
function CarbonioCert({
  entry,
  admin,
}: {
  entry: CarbonioCertificate;
  admin: boolean;
}) {
  const { t } = useTranslation();
  const days = entry.days_left;
  const level =
    days === null || days <= 0
      ? "bad"
      : days <= entry.alert_days
        ? "warn"
        : "ok";
  const result = entry.last_result;
  return (
    <div className="server-cert-entry">
      <div className="cert-top">
        <div>
          <div className="mono cert-name">{entry.name}</div>
          <div className="muted small">
            {t("serverCert.carbonio", { agent: entry.agent })} ·{" "}
            {entry.renew_enabled
              ? t("serverCert.carbonioAuto")
              : t("serverCert.carbonioManual")}
          </div>
        </div>
        <span className={`pill ${level}`}>
          {days === null
            ? t("serverCert.carbonioUnknown")
            : days <= 0
              ? t("serverCert.expired")
              : t("serverCert.daysLeft", { days: Math.floor(days) })}
        </span>
      </div>
      <dl className="cert-facts">
        <div>
          <dt>{t("serverCert.issuer")}</dt>
          <dd>
            {entry.self_signed
              ? t("serverCert.selfSigned")
              : (entry.issuer ?? "—")}
          </dd>
        </div>
        <div>
          <dt>{t("serverCert.expires")}</dt>
          <dd>
            <span className="mono">
              {entry.not_after ? formatDate(entry.not_after) : "—"}
            </span>
            <br />
            <span className="muted small">
              {t("serverCert.alertAt", { days: entry.alert_days })}
            </span>
          </dd>
        </div>
        {result && !result.dry_run && (
          <div className="wide">
            <dt>{t("serverCert.lastRenewal")}</dt>
            <dd>
              <span className="mono">
                {result.at ? formatDate(result.at) : "—"}
              </span>{" "}
              <span className={`pill ${result.ok ? "ok" : "bad"}`}>
                {result.ok
                  ? result.renewed
                    ? t("serverCert.attemptRenewed")
                    : t("serverCert.attemptOk")
                  : t("serverCert.attemptFailed")}
              </span>
              {result.error && (
                <span className="muted small"> {result.error}</span>
              )}
            </dd>
          </div>
        )}
      </dl>
      {entry.error && <p className="muted small">{entry.error}</p>}
      {admin && (
        <p className="small cert-link">
          <Link to="/monitoring">{t("serverCert.carbonioActions")} →</Link>
        </p>
      )}
    </div>
  );
}
