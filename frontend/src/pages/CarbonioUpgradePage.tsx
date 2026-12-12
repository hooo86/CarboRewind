import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type {
  CarbonioUpgradeCheck,
  CarbonioUpgradeInfo,
  RebuildStep,
} from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { LoadView, errorMessage, useLoad } from "../components/common";
import { NoticeBar, type Notice } from "../components/notices";
import { formatDate } from "../utils/format";

const USER_KEY = "carborewind.carbonioUpgrade.user";
const MAILBOX_KEY = "carborewind.carbonioUpgrade.mailbox";

/** What was typed last time in this browser: the SSH account (root, or a sudoer such as
 * hb86), the test mailbox. */
function remembered(key: string, fallback: string): string {
  try {
    return window.localStorage.getItem(key) || fallback;
  } catch {
    return fallback;
  }
}

function remember(key: string, value: string) {
  try {
    window.localStorage.setItem(key, value.trim());
  } catch {
    // private window: not remembered
  }
}

const BADGE: Record<string, string> = {
  done: "ok",
  running: "info",
  failed: "bad",
  pending: "",
};

/** The steps, their state, and the log of the one in progress (or that failed). */
function Progress({ info }: { info: CarbonioUpgradeInfo }) {
  const { t } = useTranslation();
  const steps = info.state.steps ?? {};
  const current =
    info.state.current && steps[info.state.current]
      ? info.state.current
      : (Object.entries(steps).find(([, s]) => s.status === "failed")?.[0] ??
        null);
  const [open, setOpen] = useState<string | null>(null);
  const shown = open ?? current;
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
      {shown && (steps[shown]?.log?.length ?? 0) > 0 && (
        <details open>
          <summary>
            {t("rebuild.logOf", {
              step: info.steps.find((s) => s.id === shown)?.label ?? shown,
            })}
          </summary>
          <pre className="log small">
            {(steps[shown]?.log ?? []).slice(-80).join("\n")}
          </pre>
        </details>
      )}
    </div>
  );
}

function ResumeForm({
  onDone,
  keyReady,
}: {
  onDone: (n: Notice) => void;
  keyReady: boolean;
}) {
  const { t } = useTranslation();
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    api
      .carbonioUpgradeResume(password)
      .then(() => {
        setPassword("");
        onDone({ kind: "ok", text: t("carbonioUpgrade.resumed") });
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
    <form
      className="row"
      onSubmit={submit}
      aria-label={t("carbonioUpgrade.resume")}
    >
      <label className="grow">
        {t("carbonioUpgrade.password")}
        <input
          type="password"
          autoComplete="off"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
      </label>
      <button type="submit" disabled={busy || (!password && !keyReady)}>
        {t("carbonioUpgrade.resume")}
      </button>
    </form>
  );
}

function StartForm({
  info,
  onStarted,
}: {
  info: CarbonioUpgradeInfo;
  onStarted: (n: Notice) => void;
}) {
  const { t } = useTranslation();
  const [access, setAccess] = useState({
    port: 22,
    username: remembered(USER_KEY, "root"),
    password: "",
  });
  const [agentId, setAgentId] = useState<string>(
    info.agents.find((a) => a.role === "standby")?.id ??
      info.agents[0]?.id ??
      "",
  );
  const [check, setCheck] = useState<CarbonioUpgradeCheck | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [snapshot, setSnapshot] = useState(false);
  const [options, setOptions] = useState({
    reboot: true,
    agent: info.agent_package !== null,
    custom: info.custom.length > 0,
    mailtest: true,
    rollback: true,
  });
  const [mailbox, setMailbox] = useState(remembered(MAILBOX_KEY, ""));
  // The server is chosen by its agent: its address is the one the agent calls from.
  const server = info.agents.find((a) => a.id === agentId) ?? null;
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);

  const test = (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setNotice(null);
    setCheck(null);
    setConfirmed(false);
    api
      .carbonioUpgradeCheck({ ...access, agent_id: agentId })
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
    if (
      !window.confirm(
        t("carbonioUpgrade.confirm", {
          ip: server?.ip ?? "",
          hostname: check.hostname,
        }),
      )
    )
      return;
    setBusy(true);
    api
      .carbonioUpgradeStart({
        ...access,
        agent_id: agentId,
        fingerprint: check.fingerprint,
        ...options,
        snapshot_taken: snapshot,
        test_mailbox: options.mailtest ? mailbox.trim() : "",
      })
      .then(() => {
        setAccess({ ...access, password: "" });
        onStarted({ kind: "ok", text: t("carbonioUpgrade.started") });
      })
      .catch((err: unknown) =>
        setNotice({
          kind: "error",
          text: t("error", { message: errorMessage(err) }),
        }),
      )
      .finally(() => setBusy(false));
  };

  // The key opens root only; another account needs its password for sudo.
  const keyReady =
    !!info.ssh_public_key && (access.username.trim() || "root") === "root";
  const ready =
    !!check?.fingerprint &&
    check.problems.length === 0 &&
    confirmed &&
    snapshot &&
    (!options.mailtest || mailbox.includes("@")) &&
    (!!access.password || keyReady);

  return (
    <div className="stack">
      {info.stale_accounts > 0 && (
        <p role="alert" className="alert warn">
          {t("carbonioUpgrade.stale", { count: info.stale_accounts })}
        </p>
      )}
      <section className="card stack" aria-labelledby="cu-server">
        <h2 id="cu-server">{t("carbonioUpgrade.serverTitle")}</h2>
        <p className="muted small">{t("carbonioUpgrade.serverHelp")}</p>
        {info.ssh_public_key ? (
          <details>
            <summary>{t("carbonioUpgrade.keyTitle")}</summary>
            <div className="stack small">
              <p>{t("carbonioUpgrade.keyHelp")}</p>
              <pre className="log" aria-label={t("carbonioUpgrade.keyTitle")}>
                {info.ssh_public_key}
              </pre>
              <p>{t("carbonioUpgrade.keyCommand")}</p>
              <pre className="log">
                {`sudo install -d -m 700 /root/.ssh && echo '${info.ssh_public_key}' | sudo tee -a /root/.ssh/authorized_keys`}
              </pre>
            </div>
          </details>
        ) : (
          <p className="alert warn small">{t("carbonioUpgrade.noKey")}</p>
        )}
        <form className="row" onSubmit={test}>
          <label>
            {t("carbonioUpgrade.agent")}
            <select
              value={agentId}
              onChange={(e) => {
                setAgentId(e.target.value);
                setCheck(null);
                setConfirmed(false);
              }}
            >
              {info.agents.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} — {a.ip ?? t("carbonioUpgrade.ipUnknown")} (
                  {t(`carbonioUpdate.role.${a.role}`)})
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("carbonioUpgrade.port")}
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
            {t("carbonioUpgrade.username")}
            <input
              value={access.username}
              autoComplete="off"
              style={{ width: "8rem" }}
              onChange={(e) => {
                setAccess({ ...access, username: e.target.value });
                remember(USER_KEY, e.target.value);
              }}
            />
          </label>
          <label className="grow">
            {keyReady
              ? t("carbonioUpgrade.password")
              : t("carbonioUpgrade.passwordOf", {
                  user: access.username.trim() || "root",
                })}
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
            disabled={busy || !server?.ip || (!access.password && !keyReady)}
          >
            {t("carbonioUpgrade.test")}
          </button>
        </form>
        {server && !server.ip && (
          <p className="alert warn small">{t("carbonioUpgrade.noIp")}</p>
        )}
        <NoticeBar notice={notice} />
        {check && (
          <div className="stack" role="status">
            <p className="small">
              {t("carbonioUpgrade.checkResult", {
                hostname: check.hostname,
                version: check.version ?? "?",
                free: check.free_gb,
                agent: check.agent_version ?? "—",
              })}
            </p>
            {check.problems.map((p) => (
              <p key={p} className="alert error small">
                {p}
              </p>
            ))}
            {check.packages.length === 0 ? (
              <p className="alert ok small">{t("carbonioUpgrade.upToDate")}</p>
            ) : (
              <div className="table-wrap">
                <table aria-label={t("carbonioUpgrade.packages")}>
                  <thead>
                    <tr>
                      <th>{t("carbonioUpdate.package")}</th>
                      <th>{t("carbonioUpdate.installed")}</th>
                      <th>{t("carbonioUpdate.candidate")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {check.packages.slice(0, 60).map((p) => (
                      <tr key={p.name}>
                        <td>
                          <code>{p.name}</code>
                        </td>
                        <td>{p.from}</td>
                        <td>{p.to}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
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

      <section className="card stack" aria-labelledby="cu-what">
        <h2 id="cu-what">{t("carbonioUpgrade.whatTitle")}</h2>
        <ol className="small">
          {info.steps.map((s) => (
            <li key={s.id}>{s.label}</li>
          ))}
        </ol>
        {info.replication && (
          <p className="muted small">{t("carbonioUpgrade.replication")}</p>
        )}
        <label className="check">
          <input
            type="checkbox"
            checked={options.agent}
            disabled={info.agent_package === null}
            onChange={(e) =>
              setOptions({ ...options, agent: e.target.checked })
            }
          />
          {info.agent_package
            ? t("carbonioUpgrade.optAgent", { version: info.agent_package })
            : t("carbonioUpgrade.noPackage")}
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={options.custom}
            disabled={info.custom.length === 0}
            onChange={(e) =>
              setOptions({ ...options, custom: e.target.checked })
            }
          />
          {info.custom.length > 0
            ? t("carbonioUpgrade.optCustom", { list: info.custom.join(", ") })
            : t("carbonioUpgrade.noCustom")}
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={options.reboot}
            onChange={(e) =>
              setOptions({ ...options, reboot: e.target.checked })
            }
          />
          {t("carbonioUpgrade.optReboot")}
        </label>
        <fieldset className="stack">
          <legend>{t("carbonioUpgrade.mailTitle")}</legend>
          <label className="check">
            <input
              type="checkbox"
              checked={options.mailtest}
              onChange={(e) =>
                setOptions({ ...options, mailtest: e.target.checked })
              }
            />
            {t("carbonioUpgrade.optMailtest")}
          </label>
          {options.mailtest && (
            <>
              <label>
                {t("carbonioUpgrade.mailbox")}
                <input
                  type="email"
                  value={mailbox}
                  placeholder="hb86@lnhc.dz"
                  autoComplete="off"
                  onChange={(e) => {
                    setMailbox(e.target.value);
                    remember(MAILBOX_KEY, e.target.value);
                  }}
                />
              </label>
              <p className="muted small">
                {info.external_address
                  ? t("carbonioUpgrade.mailboxHelp", {
                      external: info.external_address,
                    })
                  : t("carbonioUpgrade.externalNone")}
              </p>
              {info.external_address && server?.role === "standby" && (
                <p className="muted small">
                  {t("carbonioUpgrade.inboundStandby")}
                </p>
              )}
              <label className="check">
                <input
                  type="checkbox"
                  checked={options.rollback}
                  onChange={(e) =>
                    setOptions({ ...options, rollback: e.target.checked })
                  }
                />
                {t("carbonioUpgrade.optRollback")}
              </label>
            </>
          )}
        </fieldset>
        <label className="check">
          <input
            type="checkbox"
            checked={snapshot}
            onChange={(e) => setSnapshot(e.target.checked)}
          />
          {t("carbonioUpgrade.snapshot")}
        </label>
        <p className="alert warn small">{t("carbonioUpgrade.warning")}</p>
        <div>
          <button type="button" disabled={busy || !ready} onClick={start}>
            {t("carbonioUpgrade.start")}
          </button>
        </div>
      </section>
    </div>
  );
}

/** Paramètres › Mise à jour Carbonio: update Carbonio CE on a server over root SSH. */
export function CarbonioUpgradePage({
  embedded = false,
}: {
  embedded?: boolean;
}) {
  const { t } = useTranslation();
  const { canManageSettings } = useAuth();
  const [load, reload] = useLoad<CarbonioUpgradeInfo>(
    () => api.carbonioUpgrade(),
    [],
    5000,
  );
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
  const simple = (action: () => Promise<unknown>, confirm: string) => {
    if (!window.confirm(confirm)) return;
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
      {!embedded && <h1>{t("carbonioUpgrade.title")}</h1>}
      <p className="muted">
        {t("carbonioUpgrade.intro")}{" "}
        <Link to="/documentation#carbonio-update">
          {t("carbonioUpgrade.procedure")}
        </Link>
      </p>
      <NoticeBar notice={notice} />
      <LoadView load={load} reload={reload}>
        {(info) => {
          const st = info.state.status;
          if (st === "idle") return <StartForm info={info} onStarted={done} />;
          return (
            <section className="card stack" aria-labelledby="cu-progress">
              <div className="toolbar">
                <h2 id="cu-progress" className="grow">
                  {t("carbonioUpgrade.progressTitle", {
                    server: info.state.hostname ?? info.state.target?.ip ?? "",
                  })}
                </h2>
                <span
                  className={`badge ${st === "failed" ? "bad" : st === "done" ? "ok" : "info"}`}
                >
                  {t(`carbonioUpgrade.status.${st}`, { defaultValue: st })}
                </span>
              </div>
              <p className="muted small">
                {t("rebuild.startedBy", {
                  user: info.state.created_by ?? "",
                  date: formatDate(info.state.created_at ?? null),
                })}
                {info.state.version_before &&
                  ` · ${info.state.version_before}${
                    info.state.version_after
                      ? ` → ${info.state.version_after}`
                      : ""
                  }`}
              </p>
              {info.state.error && (
                <p role="alert" className="alert error">
                  {info.state.error}
                </p>
              )}
              {info.state.replication_paused && st !== "running" && (
                <p className="alert warn small">
                  {t("carbonioUpgrade.paused")}
                </p>
              )}
              <Progress info={info} />
              {st === "done" && (
                <p className="alert ok">{t("carbonioUpgrade.doneHelp")}</p>
              )}
              {(st === "failed" ||
                st === "interrupted" ||
                st === "cancelled") && (
                <>
                  <p className="small">{t("carbonioUpgrade.resumeHelp")}</p>
                  <ResumeForm
                    onDone={done}
                    keyReady={
                      !!info.ssh_public_key &&
                      (info.state.target?.username ?? "root") === "root"
                    }
                  />
                </>
              )}
              <div className="actions">
                {(st === "queued" || st === "running") && (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() =>
                      simple(
                        () => api.carbonioUpgradeCancel(),
                        t("carbonioUpgrade.cancelConfirm"),
                      )
                    }
                  >
                    {t("carbonioUpgrade.cancel")}
                  </button>
                )}
                {st !== "queued" && st !== "running" && (
                  <button
                    type="button"
                    className="secondary"
                    onClick={() =>
                      simple(
                        () => api.carbonioUpgradeFinish(),
                        t("carbonioUpgrade.finishConfirm"),
                      )
                    }
                  >
                    {t("carbonioUpgrade.finish")}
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
