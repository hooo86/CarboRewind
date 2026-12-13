import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "../api/client";
import { api } from "../api/endpoints";
import type { ServerCertificate } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { formatDate } from "../utils/format";
import { errorMessage } from "./common";
import { Icon } from "./Icon";

const BADGE = { ok: "ok", warning: "warn", error: "bad" } as const;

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
      <h2>
        <Icon name="lock" /> {t("serverCert.title")}{" "}
        <span className={`badge ${BADGE[view.severity]}`}>
          {t(`serverCert.severity.${view.severity}`)}
        </span>
      </h2>
      <p className="muted">
        {t(`serverCert.mode.${view.mode}`)}
        {view.acme?.staging && <> · {t("serverCert.staging")}</>}
      </p>
      {view.certificates.map((entry) => (
        <ServedCertificate key={entry.role} entry={entry} />
      ))}
      {renewable && view.acme && (
        <dl className="server-cert-facts">
          {attempt && (
            <>
              <dt>{t("serverCert.lastAttempt")}</dt>
              <dd>
                {attempt.at ? formatDate(attempt.at) : "—"}{" "}
                <span className={`badge ${attempt.ok ? "ok" : "bad"}`}>
                  {attempt.ok
                    ? attempt.renewed
                      ? t("serverCert.attemptRenewed")
                      : t("serverCert.attemptOk")
                    : t("serverCert.attemptFailed")}
                </span>
                {attempt.error && (
                  <span className="muted small"> {attempt.error}</span>
                )}
              </dd>
            </>
          )}
          {view.acme.last_success && (
            <>
              <dt>{t("serverCert.lastSuccess")}</dt>
              <dd>{formatDate(view.acme.last_success)}</dd>
            </>
          )}
          {view.acme.next_check && (
            <>
              <dt>{t("serverCert.nextCheck")}</dt>
              <dd>{formatDate(view.acme.next_check)}</dd>
            </>
          )}
        </dl>
      )}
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
      {renewable && canManageSettings && !view.renew_pending && (
        <div className="server-cert-actions">
          <button
            type="button"
            className="with-icon"
            disabled={busy}
            onClick={renew}
          >
            <Icon name="resume" /> {t("serverCert.renew")}
          </button>
          <label title={t("serverCert.forceHint")}>
            <input
              type="checkbox"
              checked={force}
              onChange={(e) => setForce(e.target.checked)}
            />{" "}
            {t("serverCert.force")}
          </label>
        </div>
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
  return (
    <div className="server-cert-entry">
      <h3>
        <span className="mono">{entry.name}</span>{" "}
        <span className="muted small">
          {t(`serverCert.role.${entry.role}`)} ·{" "}
          {t(`serverCert.kind.${entry.kind}`)}
        </span>{" "}
        <span className={`badge ${level}`}>
          {cert
            ? cert.days_left <= 0
              ? t("serverCert.expired")
              : t("serverCert.daysLeft", { days: Math.floor(cert.days_left) })
            : t("serverCert.attemptFailed")}
        </span>
      </h3>
      {cert ? (
        <dl className="server-cert-facts">
          <dt>{t("serverCert.names")}</dt>
          <dd className="mono">{cert.names.join(", ") || cert.subject}</dd>
          <dt>{t("serverCert.issuer")}</dt>
          <dd>
            {cert.issuer}
            {cert.issuer_org && cert.issuer_org !== cert.issuer && (
              <> ({cert.issuer_org})</>
            )}
          </dd>
          <dt>{t("serverCert.expires")}</dt>
          <dd>
            {formatDate(cert.not_after)}{" "}
            <span className="muted small">
              {t("serverCert.alertAt", { days: entry.alert_days })}
            </span>
          </dd>
        </dl>
      ) : (
        <p className="error">
          {t("serverCert.unreachable", { error: entry.error ?? "?" })}
        </p>
      )}
    </div>
  );
}
