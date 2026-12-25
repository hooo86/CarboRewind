import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { ServerBackup } from "../api/types";
import { formatBytes, formatDate } from "../utils/format";
import { LoadView, StatusBadge, errorMessage, useLoad } from "./common";
import { NoticeBar, type Notice } from "./notices";
import { TimezoneSelect } from "./TimezoneSelect";
import { ErrorText } from "./ErrorText";
import { CronHint } from "./CronText";

const PRESETS = [
  { cron: "20 2 * * *", key: "daily" },
  { cron: "20 2,14 * * *", key: "twice" },
  { cron: "20 2 * * 0", key: "weekly" },
] as const;

/** The private key, shown once after its creation: copy or download, then confirm. */
function KeyReveal({
  privateKey,
  keyId,
  onDone,
}: {
  privateKey: string;
  keyId: string;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  const [saved, setSaved] = useState(false);
  const download = () => {
    const blob = new Blob(
      [`${t("serverBackup.keyFileHeader", { id: keyId })}\n${privateKey}\n`],
      { type: "text/plain" },
    );
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `carborewind-server-backup-key-${keyId}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  };
  return (
    <div className="stack" role="alert">
      <p className="alert warn">{t("serverBackup.keyOnce")}</p>
      <label>
        {t("serverBackup.privateKey", { id: keyId })}
        <textarea
          readOnly
          rows={2}
          value={privateKey}
          onFocus={(e) => e.target.select()}
          style={{ fontFamily: "monospace" }}
        />
      </label>
      <div className="actions">
        <button
          type="button"
          className="secondary"
          onClick={() => {
            void navigator.clipboard?.writeText(privateKey);
            setCopied(true);
          }}
        >
          {copied ? t("serverBackup.copied") : t("serverBackup.copy")}
        </button>
        <button type="button" className="secondary" onClick={download}>
          {t("serverBackup.download")}
        </button>
      </div>
      <label className="check">
        <input
          type="checkbox"
          checked={saved}
          onChange={(e) => setSaved(e.target.checked)}
        />
        {t("serverBackup.keySaved")}
      </label>
      <div>
        <button type="button" disabled={!saved} onClick={onDone}>
          {t("serverBackup.keyDone")}
        </button>
      </div>
    </div>
  );
}

/** Paramètres → Sauvegarde du serveur: key, schedule, run now, history, restore help. */
export function ServerBackupTab() {
  const { t } = useTranslation();
  const [load, reload] = useLoad<ServerBackup>(
    () => api.serverBackup(),
    [],
    15000,
  );
  const [form, setForm] = useState({
    enabled: false,
    schedule: "20 2 * * *",
    timezone: "UTC",
    keep: 14,
  });
  const [revealed, setRevealed] = useState<{
    private_key: string;
    key_id: string;
  } | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);
  const data = load.state === "ready" ? load.data : null;
  useEffect(() => {
    if (data)
      setForm({
        enabled: data.enabled,
        schedule: data.schedule,
        timezone: data.timezone,
        keep: data.keep,
      });
    // Only when the saved values change, not on every refresh.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.enabled, data?.schedule, data?.timezone, data?.keep]);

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

  const save = (event: FormEvent) => {
    event.preventDefault();
    void run(() => api.saveServerBackup(form), t("serverBackup.saved"));
  };

  return (
    <LoadView load={load} reload={reload}>
      {(d) => (
        <>
          <section className="card stack" aria-labelledby="sb-title">
            <h2 id="sb-title">{t("serverBackup.title")}</h2>
            <p className="muted small">{t("serverBackup.help")}</p>
            <NoticeBar notice={notice} />

            <h3>{t("serverBackup.keyTitle")}</h3>
            {revealed ? (
              <KeyReveal
                privateKey={revealed.private_key}
                keyId={revealed.key_id}
                onDone={() => setRevealed(null)}
              />
            ) : (
              <>
                <p className="small">
                  {d.key_set
                    ? t("serverBackup.keySet", {
                        id: d.key_id ?? "",
                        date: formatDate(d.key_created_at),
                      })
                    : t("serverBackup.noKey")}
                </p>
                <div>
                  <button
                    type="button"
                    className={d.key_set ? "secondary" : ""}
                    disabled={busy}
                    onClick={() => {
                      if (
                        d.key_set &&
                        !window.confirm(t("serverBackup.newKeyConfirm"))
                      )
                        return;
                      void run(async () => {
                        setRevealed(await api.serverBackupKey());
                      }, null);
                    }}
                  >
                    {d.key_set
                      ? t("serverBackup.newKey")
                      : t("serverBackup.createKey")}
                  </button>
                </div>
              </>
            )}

            <h3>{t("serverBackup.scheduleTitle")}</h3>
            <form className="stack" onSubmit={save}>
              <label className="check">
                <input
                  type="checkbox"
                  checked={form.enabled}
                  disabled={!d.key_set}
                  onChange={(e) =>
                    setForm({ ...form, enabled: e.target.checked })
                  }
                />
                {t("serverBackup.enabled")}
              </label>
              <div className="row">
                <label>
                  {t("serverBackup.frequency")}
                  <select
                    value={
                      PRESETS.find((p) => p.cron === form.schedule)?.cron ??
                      "custom"
                    }
                    onChange={(e) =>
                      e.target.value !== "custom" &&
                      setForm({ ...form, schedule: e.target.value })
                    }
                  >
                    {PRESETS.map((p) => (
                      <option key={p.cron} value={p.cron}>
                        {t(`serverBackup.presets.${p.key}`)}
                      </option>
                    ))}
                    <option value="custom">
                      {t("serverBackup.presets.custom")}
                    </option>
                  </select>
                </label>
                <label className="grow">
                  {t("serverBackup.cron")}
                  <input
                    value={form.schedule}
                    onChange={(e) =>
                      setForm({ ...form, schedule: e.target.value })
                    }
                  />
                  <CronHint cron={form.schedule} />
                </label>
                <label>
                  {t("monitoring.timezone")}
                  <TimezoneSelect
                    value={form.timezone}
                    onChange={(timezone) => setForm({ ...form, timezone })}
                  />
                </label>
                <label>
                  {t("serverBackup.keep")}
                  <input
                    type="number"
                    min={1}
                    max={365}
                    value={form.keep}
                    onChange={(e) =>
                      setForm({ ...form, keep: Number(e.target.value) || 1 })
                    }
                    style={{ width: "6rem" }}
                  />
                </label>
              </div>
              <div className="actions">
                <button type="submit" disabled={busy}>
                  {t("save")}
                </button>
                <button
                  type="button"
                  className="secondary"
                  disabled={busy || !d.key_set}
                  onClick={() =>
                    void run(
                      () => api.runServerBackup(),
                      t("serverBackup.queued"),
                    )
                  }
                >
                  {t("serverBackup.runNow")}
                </button>
              </div>
            </form>
            <p className="muted small">
              {d.enabled && d.next_run
                ? t("serverBackup.next", { date: formatDate(d.next_run) })
                : t("serverBackup.off")}{" "}
              {d.copy2 ? t("serverBackup.copy2On") : t("serverBackup.copy2Off")}
            </p>
            {d.last && (
              <p
                className={
                  d.last.status === "failed"
                    ? "alert error small"
                    : "alert ok small"
                }
                role="status"
              >
                {d.last.status === "failed"
                  ? t("serverBackup.lastFailed", {
                      date: formatDate(String(d.last.at)),
                      error: String(d.last.error ?? "?"),
                    })
                  : t("serverBackup.lastOk", {
                      date: formatDate(String(d.last.at)),
                      file: String(d.last.file ?? ""),
                      size: formatBytes(Number(d.last.bytes ?? 0)),
                      location: String(d.last.location ?? ""),
                    })}
              </p>
            )}
          </section>

          <section className="card stack" aria-labelledby="sb-history">
            <h2 id="sb-history">{t("serverBackup.history")}</h2>
            {d.runs.length === 0 ? (
              <p className="muted">{t("serverBackup.noRun")}</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>{t("serverBackup.date")}</th>
                      <th>{t("serverBackup.state")}</th>
                      <th>{t("serverBackup.file")}</th>
                      <th className="num">{t("serverBackup.size")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.runs.map((r) => (
                      <tr key={r.id}>
                        <td>
                          {formatDate(r.finished_at ?? r.created_at)}
                          <br />
                          <span className="muted small">
                            {r.manual
                              ? t("serverBackup.manual")
                              : t("serverBackup.scheduled")}
                          </span>
                        </td>
                        <td>
                          <StatusBadge status={r.status} />
                          {r.error && (
                            <div className="bad-text small">
                              <ErrorText error={r.error} />
                            </div>
                          )}
                        </td>
                        <td className="wrap small">
                          <code>{r.file ?? "—"}</code>
                          {r.sha256 && (
                            <>
                              <br />
                              <span className="muted" title={r.sha256}>
                                SHA-256 {r.sha256.slice(0, 16)}…
                              </span>
                            </>
                          )}
                        </td>
                        <td className="num">
                          {r.bytes != null ? formatBytes(r.bytes) : "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="card stack" aria-labelledby="sb-restore">
            <h2 id="sb-restore">{t("serverBackup.restoreTitle")}</h2>
            <ol className="small">
              {[1, 2, 3, 4].map((n) => (
                <li key={n}>{t(`serverBackup.restoreSteps.s${n}`)}</li>
              ))}
            </ol>
            <pre className="small wrap">
              sudo ./deploy/install-server.sh --server-name {"<nom>"} --restore
              carborewind-AAAAMMJJ-HHMMSS.crsb
            </pre>
          </section>
        </>
      )}
    </LoadView>
  );
}
