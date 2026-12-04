import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { RebuildCheck, RebuildInfo, RebuildStep } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { LoadView, errorMessage, useLoad } from "../components/common";
import { NoticeBar, type Notice } from "../components/notices";
import { formatDate } from "../utils/format";

const BADGE: Record<string, string> = {
  done: "ok",
  running: "info",
  failed: "bad",
  pending: "",
};

/** Steps, their state and the log of the one in progress (or the one that failed). */
function Progress({ info }: { info: RebuildInfo }) {
  const { t } = useTranslation();
  const state = info.state;
  const steps = state.steps ?? {};
  const current =
    state.current && steps[state.current]
      ? state.current
      : (Object.entries(steps).find(([, s]) => s.status === "failed")?.[0] ??
        null);
  const [open, setOpen] = useState<string | null>(null);
  const shown = open ?? current;
  const p = state.progress;
  return (
    <div className="stack">
      <ol className="steps">
        {info.steps.map(({ id, label }) => {
          const s: RebuildStep = steps[id] ?? {
            status: "pending",
            log: [],
            error: null,
          };
          return (
            <li key={id}>
              <button
                type="button"
                className="link"
                onClick={() => setOpen(open === id ? null : id)}
              >
                {label}
              </button>{" "}
              <span className={`badge ${BADGE[s.status] ?? ""}`}>
                {t(`rebuild.stepStatus.${s.status}`, {
                  defaultValue: s.status,
                })}
              </span>
              {s.error && <span className="bad-text small"> {s.error}</span>}
            </li>
          );
        })}
      </ol>
      {p && (
        <p className="small" role="status">
          {t("rebuild.replay", {
            done: p.done,
            total: p.total,
            failed: p.failed,
            pending: p.pending_jobs,
          })}
        </p>
      )}
      {shown && (steps[shown]?.log?.length ?? 0) > 0 && (
        <details open>
          <summary>
            {t("rebuild.logOf", {
              step: info.steps.find((s) => s.id === shown)?.label ?? shown,
            })}
          </summary>
          <pre className="log small">
            {(steps[shown]?.log ?? []).slice(-60).join("\n")}
          </pre>
        </details>
      )}
    </div>
  );
}

/** Password (and key, while the agent is not installed) asked again to resume. */
function ResumeForm({ onDone }: { onDone: (n: Notice) => void }) {
  const { t } = useTranslation();
  const [password, setPassword] = useState("");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    api
      .rebuildResume(password, key.trim() || null)
      .then(() => {
        setPassword("");
        setKey("");
        onDone({ kind: "ok", text: t("rebuild.resumed") });
      })
      .catch((err: unknown) =>
        onDone({
          kind: "error",
          text: t("error", { message: errorMessage(err) }),
        }),
      )
      .finally(() => setBusy(false));
  };
  return (
    <form className="row" onSubmit={submit} aria-label={t("rebuild.resume")}>
      <label className="grow">
        {t("rebuild.password")}
        <input
          type="password"
          autoComplete="off"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </label>
      <label className="grow">
        {t("rebuild.keyAgain")}
        <input
          type="password"
          autoComplete="off"
          value={key}
          onChange={(e) => setKey(e.target.value)}
        />
      </label>
      <button type="submit" disabled={busy || !password}>
        {t("rebuild.resume")}
      </button>
    </form>
  );
}

function StartForm({
  info,
  onStarted,
}: {
  info: RebuildInfo;
  onStarted: (n: Notice) => void;
}) {
  const { t } = useTranslation();
  const d = info.defaults;
  const [access, setAccess] = useState({
    ip: "",
    port: 22,
    username: "root",
    password: "",
  });
  const [check, setCheck] = useState<RebuildCheck | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [hostname, setHostname] = useState(d.hostname ?? "");
  const [apiIp, setApiIp] = useState(d.api_ip ?? "");
  const [key, setKey] = useState("");
  const [packages, setPackages] = useState(d.packages.join("\n"));
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);

  const test = (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setNotice(null);
    setCheck(null);
    setConfirmed(false);
    api
      .rebuildCheck(access)
      .then(setCheck)
      .catch((err: unknown) =>
        setNotice({
          kind: "error",
          text: t("error", { message: errorMessage(err) }),
        }),
      )
      .finally(() => setBusy(false));
  };

  const start = () => {
    if (!check?.fingerprint) return;
    if (!window.confirm(t("rebuild.confirm", { ip: access.ip, hostname })))
      return;
    setBusy(true);
    api
      .rebuildStart({
        ...access,
        hostname,
        api_ip: apiIp.trim() || null,
        fingerprint: check.fingerprint,
        repository_key: key.trim(),
        packages: packages
          .split(/\s+/)
          .map((p) => p.trim())
          .filter(Boolean),
      })
      .then(() => {
        setKey("");
        setAccess({ ...access, password: "" });
        onStarted({ kind: "ok", text: t("rebuild.started") });
      })
      .catch((err: unknown) =>
        setNotice({
          kind: "error",
          text: t("error", { message: errorMessage(err) }),
        }),
      )
      .finally(() => setBusy(false));
  };

  const ready =
    !!check?.fingerprint &&
    confirmed &&
    !!hostname.trim() &&
    !!key.trim() &&
    !!access.password &&
    d.storage_ready &&
    d.agent_package;

  return (
    <div className="stack">
      {!d.storage_ready && (
        <p role="alert" className="alert error">
          {t("rebuild.noStorage")}{" "}
          <Link to="/settings?tab=storage">{t("rebuild.toStorage")}</Link>
        </p>
      )}
      {!d.agent_package && (
        <p role="alert" className="alert warn">
          {t("rebuild.noPackage")}
        </p>
      )}
      <section className="card stack" aria-labelledby="rb-vm">
        <h2 id="rb-vm">{t("rebuild.vmTitle")}</h2>
        <p className="muted small">{t("rebuild.vmHelp")}</p>
        <form className="row" onSubmit={test}>
          <label>
            {t("rebuild.ip")}
            <input
              value={access.ip}
              placeholder="192.168.8.50"
              onChange={(e) => setAccess({ ...access, ip: e.target.value })}
            />
          </label>
          <label>
            {t("rebuild.port")}
            <input
              type="number"
              min={1}
              max={65535}
              value={access.port}
              style={{ width: "6rem" }}
              onChange={(e) =>
                setAccess({ ...access, port: Number(e.target.value) || 22 })
              }
            />
          </label>
          <label>
            {t("rebuild.username")}
            <input
              value={access.username}
              autoComplete="off"
              onChange={(e) =>
                setAccess({ ...access, username: e.target.value })
              }
            />
          </label>
          <label className="grow">
            {t("rebuild.password")}
            <input
              type="password"
              autoComplete="off"
              value={access.password}
              onChange={(e) =>
                setAccess({ ...access, password: e.target.value })
              }
            />
          </label>
          <button
            type="submit"
            className="secondary"
            disabled={busy || !access.ip.trim() || !access.password}
          >
            {t("rebuild.test")}
          </button>
        </form>
        <NoticeBar notice={notice} />
        {check && (
          <div className="stack" role="status">
            <p className="small">
              {t("rebuild.checkResult", {
                system: check.system,
                memory: check.memory_gb,
                disk: check.disk_gb,
                hostname: check.current_hostname,
              })}
            </p>
            {check.carbonio_installed && (
              <p className="alert warn small">{t("rebuild.carbonioThere")}</p>
            )}
            {check.problems.map((p) => (
              <p key={p} className="alert error small">
                {p}
              </p>
            ))}
            <p className="small">
              {t("rebuild.fingerprint", { type: check.key_type ?? "" })}{" "}
              <code>{check.fingerprint}</code>
            </p>
            <label className="check">
              <input
                type="checkbox"
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
              />
              {t("rebuild.fingerprintOk")}
            </label>
          </div>
        )}
      </section>

      <section className="card stack" aria-labelledby="rb-carbonio">
        <h2 id="rb-carbonio">{t("rebuild.carbonioTitle")}</h2>
        <div className="row">
          <label className="grow">
            {t("rebuild.hostname")}
            <input
              value={hostname}
              placeholder="mail.lnhc.dz"
              onChange={(e) => setHostname(e.target.value)}
            />
          </label>
          <label>
            {t("rebuild.apiIp", { host: d.api_host ?? "CarboRewind" })}
            <input value={apiIp} onChange={(e) => setApiIp(e.target.value)} />
          </label>
        </div>
        <p className="muted small">
          {t("rebuild.domains", { list: d.domains.join(", ") || "—" })}
        </p>
        <label>
          {t("rebuild.key")}
          <textarea
            rows={2}
            value={key}
            autoComplete="off"
            spellCheck={false}
            style={{ fontFamily: "monospace" }}
            onChange={(e) => setKey(e.target.value)}
          />
        </label>
        <p className="muted small">{t("rebuild.keyHelp")}</p>
        <details>
          <summary>{t("rebuild.packages")}</summary>
          <textarea
            rows={6}
            value={packages}
            aria-label={t("rebuild.packages")}
            onChange={(e) => setPackages(e.target.value)}
          />
        </details>
        <p className="alert warn small">{t("rebuild.warning")}</p>
        <div>
          <button type="button" disabled={busy || !ready} onClick={start}>
            {t("rebuild.start")}
          </button>
        </div>
      </section>
    </div>
  );
}

/** Menu Reconstruction: rebuild the Carbonio server from zero on a new VM. */
export function RebuildPage({ embedded = false }: { embedded?: boolean }) {
  const { t } = useTranslation();
  const { canManageSettings } = useAuth();
  const [load, reload] = useLoad<RebuildInfo>(() => api.rebuild(), [], 5000);
  const [notice, setNotice] = useState<Notice>(null);
  if (!canManageSettings) {
    return (
      <p role="alert" className="alert error">
        {t("settings.forbidden")}
      </p>
    );
  }
  const done = (n: Notice) => {
    setNotice(n);
    reload();
  };
  const simple = (action: () => Promise<unknown>, confirm?: string) => {
    if (confirm && !window.confirm(confirm)) return;
    action()
      .then(() => reload())
      .catch((err: unknown) =>
        setNotice({
          kind: "error",
          text: t("error", { message: errorMessage(err) }),
        }),
      );
  };
  return (
    <>
      {!embedded && <h1>{t("rebuild.title")}</h1>}
      <p className="muted">{t("rebuild.intro")}</p>
      <NoticeBar notice={notice} />
      <LoadView load={load} reload={reload}>
        {(info) => {
          const st = info.state.status;
          if (st === "idle") return <StartForm info={info} onStarted={done} />;
          return (
            <section className="card stack" aria-labelledby="rb-progress">
              <div className="toolbar">
                <h2 id="rb-progress" className="grow">
                  {t("rebuild.progressTitle", {
                    ip: info.state.target?.ip ?? "",
                    hostname: info.state.target?.hostname ?? "",
                  })}
                </h2>
                <span
                  className={`badge ${st === "failed" ? "bad" : st === "ready" ? "ok" : "info"}`}
                >
                  {t(`rebuild.status.${st}`, { defaultValue: st })}
                </span>
              </div>
              <p className="muted small">
                {t("rebuild.startedBy", {
                  user: info.state.created_by ?? "",
                  date: formatDate(info.state.created_at ?? null),
                })}
              </p>
              {info.state.error && (
                <p role="alert" className="alert error">
                  {info.state.error}
                </p>
              )}
              <Progress info={info} />
              {(st === "failed" ||
                st === "interrupted" ||
                st === "cancelled") && (
                <>
                  <p className="small">{t("rebuild.resumeHelp")}</p>
                  <ResumeForm onDone={done} />
                </>
              )}
              {st === "ready" && (
                <div className="alert ok stack">
                  <strong>{t("rebuild.readyTitle")}</strong>
                  <span>{t("rebuild.readyHelp")}</span>
                  <Link to="/standby">{t("rebuild.toStandby")}</Link>
                </div>
              )}
              <div className="actions">
                {(st === "queued" || st === "running" || st === "ready") && (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() =>
                      simple(
                        () => api.rebuildCancel(),
                        t("rebuild.cancelConfirm"),
                      )
                    }
                  >
                    {t("rebuild.cancel")}
                  </button>
                )}
                {st !== "queued" && st !== "running" && (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() =>
                      simple(
                        () => api.rebuildFinish(),
                        t("rebuild.finishConfirm"),
                      )
                    }
                  >
                    {t("rebuild.finish")}
                  </button>
                )}
              </div>
            </section>
          );
        }}
      </LoadView>
    </>
  );
}
