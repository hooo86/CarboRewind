import { useState } from "react";
import { Link } from "react-router-dom";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type {
  Blocklist,
  LoginFilter,
  LoginSecurity,
  MailPeriod,
  SpamSources,
} from "../api/types";
import { formatDate, formatRelative } from "../utils/format";
import { SenderBlockButtons } from "./Blocklist";
import { Icon } from "./Icon";
import { FirewallBlockButton } from "./Firewall";
import { LoadView, StatusBadge, errorMessage, useLoad } from "./common";
import { NoticeBar, type Notice } from "./notices";

const hhmm = (d: Date) =>
  d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** "il y a 5 minutes" when the time is exact, else the hour it happened in. */
function lastSeen(
  value: string,
  exact: boolean,
  t: TFunction,
): string {
  const at = new Date(value);
  if (exact)
    return formatRelative(
      new Date(Math.min(at.getTime(), Date.now())).toISOString(),
    );
  const end = new Date(at.getTime() + 3_600_000);
  return t("loginSecurity.inHour", {
    day: at.toLocaleDateString(),
    from: hhmm(at),
    to: hhmm(end),
  });
}

/** Trust (never block again) or untrust one address; asks first. */
function IpButton({
  ip,
  action,
  label,
  onDone,
}: {
  ip: string;
  action: "trust" | "untrust";
  label: string;
  onDone: (error: string | null) => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      className={`small${action === "trust" ? "" : " secondary"}`}
      disabled={busy}
      aria-label={t(`loginSecurity.${action}Title`, { ip })}
      onClick={() => {
        if (!window.confirm(t(`loginSecurity.${action}Confirm`, { ip })))
          return;
        // Unblocking: offer to restart the mailbox service so that it applies at once.
        const restart =
          action === "trust" &&
          window.confirm(t("loginSecurity.restartConfirm", { ip }));
        setBusy(true);
        api
          .ipAction(action, ip, restart)
          .then(() => onDone(null))
          .catch((err: unknown) => onDone(errorMessage(err)))
          .finally(() => setBusy(false));
      }}
    >
      {label}
    </button>
  );
}

/** IPs with failed logins, and those Carbonio blocked after repeated failures. */
export function BlockedIpsPanel({
  period,
  onlyBlocked = false,
  limit = 100,
  compact = false,
  onChange,
}: {
  period: MailPeriod;
  onlyBlocked?: boolean;
  limit?: number;
  compact?: boolean;
  onChange?: () => void;
}) {
  const { t } = useTranslation();
  const [load, reload] = useLoad<LoginSecurity>(
    () => api.mailSecurity(period, onlyBlocked, limit),
    [period, onlyBlocked, limit],
    60000,
  );
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(
    null,
  );
  const done =
    (ip: string, action: "trust" | "untrust") => (error: string | null) => {
      setNotice(
        error
          ? { ok: false, text: t("error", { message: error }) }
          : { ok: true, text: t(`loginSecurity.${action}Queued`, { ip }) },
      );
      reload();
      onChange?.();
    };
  return (
    <LoadView load={load} reload={reload}>
      {(d) => (
        <div className="stack">
          {compact ? (
            <dl className="mini-stats">
              <div>
                <dt>{t("loginSecurity.statIps")}</dt>
                <dd>{d.totals.ips.toLocaleString()}</dd>
              </div>
              <div>
                <dt>{t("loginSecurity.statFailed")}</dt>
                <dd>{d.totals.failed.toLocaleString()}</dd>
              </div>
              <div className={d.totals.blocked > 0 ? "bad" : undefined}>
                <dt>{t("loginSecurity.statBlocked")}</dt>
                <dd>{d.totals.blocked.toLocaleString()}</dd>
              </div>
            </dl>
          ) : (
            <p className="muted small">
              {t("loginSecurity.totals", {
                ips: d.totals.ips,
                failed: d.totals.failed,
                blocked: d.totals.blocked,
              })}
            </p>
          )}
          {d.log_status && d.log_status !== "ok" ? (
            <p role="alert" className="alert warn small">
              {t(`loginSecurity.logStatus.${d.log_status}`, {
                path: d.log_path ?? "/opt/zextras/log/mailbox.log",
              })}
            </p>
          ) : (
            d.totals.blocked === 0 && (
              <p role="status" className="alert ok small with-icon">
                <Icon name="shield" size={18} />
                {compact && d.totals.ips === 0
                  ? t("loginSecurity.noBlockNoFail")
                  : t("loginSecurity.noBlock")}
              </p>
            )
          )}
          {notice && (
            <p
              role={notice.ok ? "status" : "alert"}
              className={`alert small ${notice.ok ? "ok" : "error"}`}
            >
              {notice.text}
            </p>
          )}
          {d.ips.length === 0 ? (
            onlyBlocked ? (
              d.totals.ips > 0 && (
                <p className="muted small">
                  {t("loginSecurity.failedNotBlocked", { count: d.totals.ips })}{" "}
                  <Link to="/blocking?tab=ips">
                    {t("loginSecurity.seeAll")}
                  </Link>
                </p>
              )
            ) : (
              !compact && <p className="muted">{t("loginSecurity.none")}</p>
            )
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t("loginSecurity.ip")}</th>
                    <th>{t("loginSecurity.state")}</th>
                    <th className="num">{t("loginSecurity.failed")}</th>
                    {!compact && <th>{t("loginSecurity.accounts")}</th>}
                    <th>{t("loginSecurity.lastSeen")}</th>
                    <th>{t("accounts.actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {d.ips.map((ip) => {
                    const until = ip.blocked_until
                      ? new Date(ip.blocked_until)
                      : null;
                    return (
                      <tr key={ip.ip}>
                        <td className="wrap">
                          <code>{ip.ip}</code>
                          {ip.ptr && (
                            <>
                              <br />
                              <span className="muted small" title={ip.ptr}>
                                {compact ? ip.domain : ip.ptr}
                              </span>
                            </>
                          )}
                        </td>
                        <td>
                          {ip.trusted ? (
                            <span className="badge ok">
                              {t("loginSecurity.trusted")}
                            </span>
                          ) : ip.suspended > 0 ? (
                            <span
                              className={`badge ${ip.recently_blocked ? "bad" : "warn"}`}
                              title={formatDate(ip.last_suspended_at)}
                            >
                              {ip.recently_blocked
                                ? t("loginSecurity.blockedNow")
                                : t("loginSecurity.blocked", {
                                    count: ip.suspended,
                                  })}
                            </span>
                          ) : (
                            <span className="muted">
                              {t("loginSecurity.notBlocked")}
                            </span>
                          )}
                          {until && until.getTime() > Date.now() && (
                            <>
                              <br />
                              <span className="muted small">
                                {t("loginSecurity.until", {
                                  time: until.toLocaleTimeString([], {
                                    hour: "2-digit",
                                    minute: "2-digit",
                                  }),
                                })}
                              </span>
                            </>
                          )}
                          {ip.last_suspended_at && !compact && !until && (
                            <>
                              <br />
                              <span className="muted small">
                                {formatRelative(ip.last_suspended_at)}
                              </span>
                            </>
                          )}
                        </td>
                        <td className="num">
                          {(
                            ip.failed_mailbox + ip.failed_smtp
                          ).toLocaleString()}
                          {!compact && (
                            <>
                              <br />
                              <span className="muted small">
                                {t("loginSecurity.split", {
                                  mailbox: ip.failed_mailbox,
                                  smtp: ip.failed_smtp,
                                })}
                              </span>
                            </>
                          )}
                        </td>
                        {!compact && (
                          <td className="wrap small">
                            {ip.accounts.join(", ") || "—"}
                          </td>
                        )}
                        <td title={formatDate(ip.last_seen)}>
                          {lastSeen(
                            ip.last_seen,
                            ip.last_seen_exact !== false,
                            t,
                          )}
                        </td>
                        <td>
                          {ip.pending ? (
                            <span className="badge info">
                              {t(`loginSecurity.pending.${ip.pending}`)}
                            </span>
                          ) : ip.trusted ? (
                            <IpButton
                              ip={ip.ip}
                              action="untrust"
                              label={t("loginSecurity.untrust")}
                              onDone={done(ip.ip, "untrust")}
                            />
                          ) : (
                            ip.recently_blocked && (
                              <IpButton
                                ip={ip.ip}
                                action="trust"
                                label={t("loginSecurity.unblock")}
                                onDone={done(ip.ip, "trust")}
                              />
                            )
                          )}
                          {!ip.trusted && (
                            <>
                              {" "}
                              <FirewallBlockButton
                                ip={ip.ip}
                                blocked={ip.firewall}
                                reason={t("firewall.fromLogins")}
                                onDone={(n) => {
                                  setNotice(
                                    n && {
                                      ok: n.kind === "ok",
                                      text: n.text,
                                    },
                                  );
                                  reload();
                                  onChange?.();
                                }}
                              />
                            </>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </LoadView>
  );
}

/** Carbonio's blocking rule, trusted addresses (never blocked) and the latest changes. */
export function TrustedIpsPanel({ refresh = 0 }: { refresh?: number }) {
  const { t } = useTranslation();
  const [load, reload] = useLoad<LoginFilter>(
    () => api.loginFilter(),
    [refresh],
    30000,
  );
  const [ip, setIp] = useState("");
  const [restart, setRestart] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function add() {
    setBusy(true);
    setError(null);
    try {
      await api.ipAction("trust", ip.trim(), restart);
      setIp("");
      setRestart(false);
      reload();
    } catch (err) {
      setError(t("error", { message: errorMessage(err) }));
    } finally {
      setBusy(false);
    }
  }

  return (
    <LoadView load={load} reload={reload}>
      {(d) => {
        const pending = d.actions.filter((a) => a.status === "pending");
        return (
          <div className="stack">
            {d.config ? (
              <p className="muted small">
                {t("loginSecurity.rule", {
                  max: d.config.max_failed ?? "?",
                  minutes: d.config.block_minutes ?? "?",
                })}
              </p>
            ) : (
              <p className="alert warn small">{t("loginSecurity.noConfig")}</p>
            )}
            {d.config && (
              <>
                {d.config.safe_ips.length === 0 ? (
                  <p className="muted">{t("loginSecurity.noTrusted")}</p>
                ) : (
                  <ul className="trusted-list">
                    {d.config.safe_ips.map((s) => {
                      const waiting = pending.find((a) => a.ip === s);
                      return (
                        <li key={s}>
                          <code>{s}</code>
                          {waiting ? (
                            <span className="badge info">
                              {t(`loginSecurity.pending.${waiting.action}`)}
                            </span>
                          ) : (
                            <IpButton
                              ip={s}
                              action="untrust"
                              label={t("loginSecurity.untrust")}
                              onDone={(err) =>
                                err
                                  ? setError(t("error", { message: err }))
                                  : reload()
                              }
                            />
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
                <form
                  className="row"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (ip.trim()) void add();
                  }}
                >
                  <label className="grow">
                    {t("loginSecurity.addTrusted")}
                    <input
                      value={ip}
                      placeholder="203.0.113.9 ou 192.168.8.0/24"
                      onChange={(e) => setIp(e.target.value)}
                    />
                  </label>
                  <button
                    type="submit"
                    className="align-end"
                    disabled={busy || !ip.trim()}
                  >
                    {t("loginSecurity.addButton")}
                  </button>
                </form>
                <label className="inline small">
                  <input
                    type="checkbox"
                    checked={restart}
                    onChange={(e) => setRestart(e.target.checked)}
                  />
                  {t("loginSecurity.restartMailbox")}
                </label>
              </>
            )}
            {error && (
              <p role="alert" className="alert error small">
                {error}
              </p>
            )}
            {d.actions.length > 0 && (
              <details>
                <summary>{t("loginSecurity.history")}</summary>
                <ul className="plain small">
                  {d.actions.map((a) => (
                    <li key={a.id}>
                      {formatDate(a.created_at)} ·{" "}
                      {t(`loginSecurity.actions.${a.action}`)}{" "}
                      <code>{a.ip}</code>
                      {a.restart_mailbox && (
                        <> · {t("loginSecurity.withRestart")}</>
                      )}{" "}
                      · <StatusBadge status={a.status} />
                      {a.error && <span className="bad-text"> {a.error}</span>}
                    </li>
                  ))}
                </ul>
              </details>
            )}
            <p className="muted small">{t("loginSecurity.trustHelp")}</p>
          </div>
        );
      }}
    </LoadView>
  );
}

/** Where spam comes from: client IPs grouped by the domain of their reverse DNS name. */
export function SpamSourcesPanel({
  period,
  limit = 100,
  compact = false,
  onBlocked,
}: {
  period: MailPeriod;
  limit?: number;
  compact?: boolean;
  onBlocked?: () => void;
}) {
  const { t } = useTranslation();
  const [load, reload] = useLoad<SpamSources>(
    () => api.spamSources(period),
    [period],
    60000,
  );
  const [blockedLoad, reloadBlocked] = useLoad<Blocklist>(
    () => api.blocklist(),
    [],
  );
  const [notice, setNotice] = useState<Notice>(null);
  const blocked = new Set(
    blockedLoad.state === "ready"
      ? blockedLoad.data.entries.map((e) => e.value)
      : [],
  );
  const done = (n: Notice) => {
    setNotice(n);
    reloadBlocked();
    onBlocked?.();
  };
  return (
    <>
      <NoticeBar notice={notice} />
      <LoadView load={load} reload={reload}>
        {(d) =>
          d.sources.length === 0 ? (
            <p className="muted">{t("mail.noSpam")}</p>
          ) : (
            <div className="stack">
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>{t("spamSources.network")}</th>
                      <th className="num">{t("mail.count")}</th>
                      <th>{t("spamSources.sendersAndIps")}</th>
                      {!compact && <th>{t("spamSources.senders")}</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {d.sources.slice(0, limit).map((s) => (
                      <tr key={s.domain ?? "?"}>
                        <td className="wrap">
                          {s.domain ? (
                            compact ? (
                              <span className="mono">{s.domain}</span>
                            ) : (
                              <strong>{s.domain}</strong>
                            )
                          ) : (
                            <span className="muted">
                              {t("spamSources.noPtr")}
                            </span>
                          )}
                        </td>
                        <td className="num">
                          {compact ? (
                            <span className="pill bad">
                              {s.count.toLocaleString()}
                            </span>
                          ) : (
                            s.count.toLocaleString()
                          )}
                        </td>
                        <td className="wrap small">
                          {(s.senders ?? []).length > 0 && (
                            <ul className="plain senders">
                              {(s.senders ?? [])
                                .slice(0, compact ? 3 : 10)
                                .map((snd) => (
                                  <li key={snd.address}>
                                    <span
                                      title={t("spamSources.spamCount", {
                                        count: snd.count,
                                      })}
                                    >
                                      {snd.address === "<>" ? (
                                        <abbr
                                          title={t("spamSources.bounceHelp")}
                                        >
                                          {t("spamSources.bounce")}
                                        </abbr>
                                      ) : (
                                        snd.address
                                      )}{" "}
                                      <span className="muted">
                                        ({snd.count})
                                      </span>
                                    </span>{" "}
                                    {(snd.recipients ?? []).length > 0 && (
                                      <span className="muted">
                                        {t("spamSources.to", {
                                          list: (snd.recipients ?? []).join(
                                            ", ",
                                          ),
                                        })}{" "}
                                      </span>
                                    )}
                                    <SenderBlockButtons
                                      address={snd.address}
                                      blocked={blocked}
                                      onDone={done}
                                    />
                                  </li>
                                ))}
                            </ul>
                          )}
                          {s.ips.slice(0, compact ? 3 : 20).map((ip) => (
                            <span
                              key={ip.ip}
                              className="ip-chip"
                              title={ip.ptr ?? ""}
                            >
                              <code>{ip.ip}</code>
                              {!compact && ip.ptr && (
                                <span className="muted"> {ip.ptr}</span>
                              )}
                              {!compact && (
                                <>
                                  {" "}
                                  <FirewallBlockButton
                                    ip={ip.ip}
                                    blocked={ip.firewall}
                                    reason={t("firewall.fromSpam")}
                                    link
                                    onDone={(n) => {
                                      done(n);
                                      reload();
                                    }}
                                  />
                                </>
                              )}
                            </span>
                          ))}
                          {s.ips.length > (compact ? 3 : 20) && " …"}
                        </td>
                        {!compact && (
                          <td className="wrap small">
                            {s.sender_domains.join(", ") || "—"}
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {!compact && (
                <div className="split">
                  {d.sources.some((src) =>
                    (src.senders ?? []).some((x) => x.address === "<>"),
                  ) && (
                    <p className="muted small">{t("spamSources.bounceHelp")}</p>
                  )}
                  {d.sender_domains.length > 0 && (
                    <section>
                      <h3>{t("spamSources.senderDomains")}</h3>
                      <div className="table-wrap">
                        <table>
                          <tbody>
                            {d.sender_domains.slice(0, 20).map((s) => (
                              <tr key={s.domain}>
                                <td className="wrap">{s.domain}</td>
                                <td className="num">
                                  {s.count.toLocaleString()}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </section>
                  )}
                </div>
              )}
            </div>
          )
        }
      </LoadView>
    </>
  );
}
