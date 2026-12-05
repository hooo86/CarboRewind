import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { Firewall } from "../api/types";
import { formatDate, formatRelative } from "../utils/format";
import { LoadView, errorMessage, useLoad } from "./common";
import { NoticeBar, type Notice } from "./notices";

const DURATIONS = [0, 1, 7, 30, 90] as const;
const STEPS = [1, 2, 3, 4, 5, 6] as const;

const lines = (text: string) =>
  text
    .split(/[\s,;]+/)
    .map((v) => v.trim())
    .filter(Boolean);

/** "Bloquer" next to an address: adds it to the firewall list (pfBlockerNG feed). */
export function FirewallBlockButton({
  ip,
  blocked,
  reason,
  link = false,
  onDone,
}: {
  ip: string;
  blocked?: boolean;
  reason: string;
  link?: boolean;
  onDone: (notice: Notice) => void;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  if (blocked)
    return (
      <span className="badge bad small" title={t("firewall.inFeed")}>
        {t("firewall.isBlocked")}
      </span>
    );
  return (
    <button
      type="button"
      className={link ? "link small" : "small secondary"}
      disabled={busy}
      aria-label={t("firewall.blockTitle", { ip })}
      onClick={() => {
        if (!window.confirm(t("firewall.blockConfirm", { ip }))) return;
        setBusy(true);
        api
          .firewallBlock(ip, reason)
          .then(() =>
            onDone({ kind: "ok", text: t("firewall.blocked", { ip }) }),
          )
          .catch((err: unknown) =>
            onDone({
              kind: "error",
              text: t("error", { message: errorMessage(err) }),
            }),
          )
          .finally(() => setBusy(false));
      }}
    >
      {t("firewall.block")}
    </button>
  );
}

/** Addresses blocked by hand, the feed pfBlockerNG downloads, and its settings. */
export function FirewallPanel() {
  const { t } = useTranslation();
  const [load, reload] = useLoad<Firewall>(() => api.firewall(), [], 60000);
  const [ip, setIp] = useState("");
  const [reason, setReason] = useState("");
  const [days, setDays] = useState(0);
  const [token, setToken] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<unknown>, ok: string | null) {
    setBusy(true);
    setNotice(null);
    try {
      await action();
      if (ok) setNotice({ kind: "ok", text: ok });
      reload();
    } catch (err) {
      setNotice({
        kind: "error",
        text: t("error", { message: errorMessage(err) }),
      });
    } finally {
      setBusy(false);
    }
  }

  const add = (event: FormEvent) => {
    event.preventDefault();
    const v = ip.trim();
    if (!v) return;
    void run(
      async () => {
        await api.firewallBlock(v, reason.trim(), days || null);
        setIp("");
        setReason("");
      },
      t("firewall.blocked", { ip: v }),
    );
  };

  return (
    <LoadView load={load} reload={reload}>
      {(d) => (
        <>
          <section className="card stack" aria-labelledby="fw-title">
            <h2 id="fw-title">{t("firewall.title")}</h2>
            <p className="muted small">{t("firewall.help")}</p>
            <form className="row" onSubmit={add} aria-label={t("firewall.add")}>
              <label className="grow">
                {t("firewall.ip")}
                <input
                  value={ip}
                  placeholder="203.0.113.7 / 203.0.113.0/24"
                  onChange={(e) => setIp(e.target.value)}
                />
              </label>
              <label className="grow">
                {t("firewall.reason")}
                <input
                  value={reason}
                  maxLength={300}
                  onChange={(e) => setReason(e.target.value)}
                />
              </label>
              <label>
                {t("firewall.duration")}
                <select
                  value={days}
                  onChange={(e) => setDays(Number(e.target.value))}
                >
                  {DURATIONS.map((n) => (
                    <option key={n} value={n}>
                      {n === 0
                        ? t("firewall.permanent")
                        : t("firewall.days", { count: n })}
                    </option>
                  ))}
                </select>
              </label>
              <button type="submit" disabled={busy || !ip.trim()}>
                {t("firewall.add")}
              </button>
            </form>
            <NoticeBar notice={notice} />
            <p className="muted small">
              {t("firewall.counts", {
                manual: d.counts.manual ?? 0,
                automatic: d.counts.automatic ?? 0,
                excluded: d.counts.excluded ?? 0,
                ipv4: d.counts.ipv4 ?? 0,
                ipv6: d.counts.ipv6 ?? 0,
              })}
            </p>
            {d.blocks.length === 0 ? (
              <p className="muted">{t("firewall.empty")}</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>{t("firewall.ip")}</th>
                      <th>{t("firewall.reason")}</th>
                      <th>{t("firewall.by")}</th>
                      <th>{t("firewall.until")}</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {d.blocks.map((b) => (
                      <tr key={b.id}>
                        <td className="wrap">
                          <code>{b.network}</code>
                          {b.whitelisted && (
                            <>
                              <br />
                              <span className="badge ok">
                                {t("firewall.whitelisted")}
                              </span>
                            </>
                          )}
                        </td>
                        <td className="small wrap">{b.reason ?? "—"}</td>
                        <td className="small">
                          {b.created_by ?? "—"} — {formatDate(b.created_at)}
                        </td>
                        <td className="small">
                          {b.expired ? (
                            <span className="badge warn">
                              {t("firewall.expired")}
                            </span>
                          ) : b.expires_at ? (
                            formatDate(b.expires_at)
                          ) : (
                            t("firewall.permanent")
                          )}
                        </td>
                        <td>
                          <button
                            type="button"
                            className="small secondary"
                            disabled={busy}
                            onClick={() =>
                              void run(
                                () => api.firewallUnblock(b.network),
                                t("firewall.unblocked", { ip: b.network }),
                              )
                            }
                          >
                            {t("firewall.unblock")}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
          <FeedCard
            data={d}
            token={token}
            busy={busy}
            onToken={() =>
              void run(async () => {
                if (
                  d.settings.token_set &&
                  !window.confirm(t("firewall.regenerateConfirm"))
                )
                  return;
                setToken((await api.firewallToken()).token);
              }, null)
            }
            onRevoke={() => {
              if (!window.confirm(t("firewall.revokeConfirm"))) return;
              void run(async () => {
                await api.firewallRevoke();
                setToken(null);
              }, t("firewall.revoked"));
            }}
          />
          <FeedSettingsCard data={d} onSaved={reload} />
        </>
      )}
    </LoadView>
  );
}

function FeedCard({
  data,
  token,
  busy,
  onToken,
  onRevoke,
}: {
  data: Firewall;
  token: string | null;
  busy: boolean;
  onToken: () => void;
  onRevoke: () => void;
}) {
  const { t } = useTranslation();
  const s = data.settings;
  const url = (family: string, value: string) =>
    window.location.origin +
    (data.paths[family] ?? "").replace("{token}", value);
  return (
    <section className="card stack" aria-labelledby="fw-feed-title">
      <h2 id="fw-feed-title">{t("firewall.feedTitle")}</h2>
      <p className="muted small">{t("firewall.feedHelp")}</p>
      {token ? (
        <div className="stack" role="status">
          <p className="alert warn small">{t("firewall.tokenOnce")}</p>
          {(["ipv4", "ipv6"] as const).map((f) => (
            <label key={f}>
              {t(`firewall.url.${f}`)}
              <input
                readOnly
                value={url(f, token)}
                onFocus={(e) => e.target.select()}
              />
            </label>
          ))}
        </div>
      ) : s.token_set ? (
        <p className="small">
          {t("firewall.tokenSet", {
            hint: s.token_hint ?? "",
            date: formatDate(s.token_created_at),
          })}
          <br />
          <code className="small wrap">
            {url("ipv4", `…${s.token_hint ?? ""}`)}
          </code>
        </p>
      ) : (
        <p className="muted small">{t("firewall.noToken")}</p>
      )}
      <div className="actions">
        <button type="button" disabled={busy} onClick={onToken}>
          {s.token_set ? t("firewall.regenerate") : t("firewall.generate")}
        </button>
        {s.token_set && (
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={onRevoke}
          >
            {t("firewall.revoke")}
          </button>
        )}
      </div>
      <p className={s.last_fetch ? "small" : "muted small"}>
        {s.last_fetch
          ? t("firewall.lastFetch", {
              when: formatRelative(s.last_fetch.at),
              ip: s.last_fetch.ip ?? "?",
              family: s.last_fetch.family,
              count: s.last_fetch.count,
            })
          : t("firewall.neverFetched")}
      </p>
      <details>
        <summary>{t("firewall.howTo")}</summary>
        <ol className="small">
          {STEPS.map((n) => (
            <li key={n}>{t(`firewall.steps.s${n}`)}</li>
          ))}
        </ol>
      </details>
    </section>
  );
}

function FeedSettingsCard({
  data,
  onSaved,
}: {
  data: Firewall;
  onSaved: () => void;
}) {
  const { t } = useTranslation();
  const s = data.settings;
  const [include, setInclude] = useState(s.include_suspended);
  const [daysBack, setDaysBack] = useState(String(s.suspended_days));
  const [exclude, setExclude] = useState(s.exclude.join("\n"));
  const [sources, setSources] = useState(s.allowed_sources.join("\n"));
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setInclude(s.include_suspended);
    setDaysBack(String(s.suspended_days));
  }, [s.include_suspended, s.suspended_days]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      await api.firewallSettings({
        include_suspended: include,
        suspended_days: Number(daysBack) || 7,
        exclude: lines(exclude),
        allowed_sources: lines(sources),
      });
      setNotice({ kind: "ok", text: t("firewall.settingsSaved") });
      onSaved();
    } catch (err) {
      setNotice({
        kind: "error",
        text: t("error", { message: errorMessage(err) }),
      });
    } finally {
      setBusy(false);
    }
  }

  const carbonio = data.whitelist.filter((w) => !s.exclude.includes(w));
  return (
    <section className="card stack" aria-labelledby="fw-settings-title">
      <h2 id="fw-settings-title">{t("firewall.settingsTitle")}</h2>
      <form className="stack" onSubmit={(e) => void save(e)}>
        <div className="row">
          <label className="check">
            <input
              type="checkbox"
              checked={include}
              onChange={(e) => setInclude(e.target.checked)}
            />
            {t("firewall.includeSuspended")}
          </label>
          <label>
            {t("firewall.suspendedDays")}
            <input
              type="number"
              min={1}
              max={90}
              value={daysBack}
              disabled={!include}
              onChange={(e) => setDaysBack(e.target.value)}
              style={{ width: "6rem" }}
            />
          </label>
        </div>
        <p className="muted small">{t("firewall.whitelistHelp")}</p>
        <p className="small">
          {t("firewall.carbonioWhitelist")}{" "}
          {carbonio.length ? (
            carbonio.map((w) => (
              <span key={w}>
                <code>{w}</code>{" "}
              </span>
            ))
          ) : (
            <span className="muted">—</span>
          )}
        </p>
        <label>
          {t("firewall.exclude")}
          <textarea
            rows={3}
            value={exclude}
            placeholder="192.168.0.0/16"
            onChange={(e) => setExclude(e.target.value)}
          />
        </label>
        <label>
          {t("firewall.allowedSources")}
          <textarea
            rows={2}
            value={sources}
            placeholder="192.168.3.254"
            onChange={(e) => setSources(e.target.value)}
          />
        </label>
        <p className="muted small">{t("firewall.allowedHelp")}</p>
        <div>
          <button type="submit" disabled={busy}>
            {t("save")}
          </button>
        </div>
      </form>
      <NoticeBar notice={notice} />
    </section>
  );
}
