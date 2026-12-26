import { useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type {
  AgentToken,
  AgentUpdate,
  StandbyAgent,
  StandbyOverview,
} from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { LoadView, errorMessage, useLoad } from "../components/common";
import { NoticeBar, type Notice } from "../components/notices";
import { formatDate, formatRelative } from "../utils/format";
import { useLagText } from "../utils/lag";
import { ErrorText } from "../components/ErrorText";
import { RowMenu } from "../components/RowMenu";

/** Standby server: a clone of the Carbonio VM kept in line for a disaster. */
export function StandbyPage({ embedded = false }: { embedded?: boolean }) {
  const { t } = useTranslation();
  const { canManageUsers } = useAuth();
  const [data, reload] = useLoad<StandbyOverview>(
    () => api.standby(),
    [],
    30_000,
  );
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<string>) {
    setBusy(true);
    setNotice(null);
    try {
      setNotice({ kind: "ok", text: await action() });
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

  if (!canManageUsers) return <p className="muted">{t("standby.forbidden")}</p>;
  return (
    <>
      {!embedded && <h1>{t("standby.title")}</h1>}
      <p className="muted">{t("standby.intro")}</p>
      <NoticeBar notice={notice} />
      <LoadView load={data} reload={reload}>
        {(view) => <Content view={view} busy={busy} run={(a) => void run(a)} />}
      </LoadView>
    </>
  );
}

function Content({
  view,
  busy,
  run,
}: {
  view: StandbyOverview;
  busy: boolean;
  run: (action: () => Promise<string>) => void;
}) {
  const { t } = useTranslation();
  const lagText = useLagText();
  const [enabled, setEnabled] = useState(view.config.enabled);
  const [minutes, setMinutes] = useState(view.config.interval_minutes);
  const standbys = view.agents.filter((a) => a.role === "standby");
  const active = standbys.find((a) => a.status === "active");
  const [token, setToken] = useState<AgentToken | null>(null);

  const save = (event: FormEvent) => {
    event.preventDefault();
    run(async () => {
      await api.saveStandby(enabled, minutes);
      return t("standby.saved");
    });
  };

  return (
    <>
      <section className="card stack" aria-labelledby="standby-state">
        <h2 id="standby-state">{t("standby.state")}</h2>
        {!active ? (
          <p className="warn-text">{t("standby.noAgent")}</p>
        ) : !view.config.enabled ? (
          <p className="warn-text">{t("standby.disabled")}</p>
        ) : null}
        <dl className="facts">
          <div>
            <dt>{t("standby.lag")}</dt>
            <dd>
              {active && view.config.enabled ? lagText(view.lag_seconds) : "—"}
            </dd>
          </div>
          <div>
            <dt>{t("standby.synced")}</dt>
            <dd>
              {t("standby.syncedValue", {
                synced: view.synced,
                total: view.accounts,
              })}
            </dd>
          </div>
          <div>
            <dt>{t("standby.behind")}</dt>
            <dd>{view.behind}</dd>
          </div>
          <div>
            <dt>{t("standby.failed")}</dt>
            <dd className={view.failed ? "bad-text" : undefined}>
              {view.failed}
            </dd>
          </div>
          <div>
            <dt>{t("standby.pending")}</dt>
            <dd>{view.pending_jobs}</dd>
          </div>
          <div>
            <dt>{t("standby.lastApplied")}</dt>
            <dd title={formatDate(view.last_applied_at)}>
              {formatRelative(view.last_applied_at)}
            </dd>
          </div>
        </dl>
        <div className="actions">
          <button
            type="button"
            className="secondary"
            disabled={busy || !view.config.enabled}
            onClick={() =>
              run(async () => {
                const r = await api.standbySyncNow();
                return t("standby.syncQueued", { count: r.queued });
              })
            }
          >
            {t("standby.syncNow")}
          </button>
        </div>
        {view.problems.length > 0 && (
          <details>
            <summary className="bad-text">
              {t("standby.problems", { count: view.problems.length })}
            </summary>
            <table>
              <thead>
                <tr>
                  <th>{t("standby.account")}</th>
                  <th>{t("standby.status")}</th>
                  <th>{t("standby.error")}</th>
                  <th>{t("standby.when")}</th>
                </tr>
              </thead>
              <tbody>
                {view.problems.map((p) => (
                  <tr key={p.email}>
                    <td>{p.email}</td>
                    <td>{t(`standby.statusValue.${p.status}`)}</td>
                    <td className="small">
                      {p.error ? <ErrorText error={p.error} /> : "—"}
                    </td>
                    <td>{formatDate(p.applied_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        )}
      </section>

      <section className="card stack" aria-labelledby="standby-settings">
        <h2 id="standby-settings">{t("standby.settings")}</h2>
        <form
          className="stack"
          onSubmit={save}
          aria-label={t("standby.settings")}
        >
          <label className="inline">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
            />
            {t("standby.enable")}
          </label>
          <label>
            {t("standby.interval")}
            <input
              type="number"
              min={5}
              max={1440}
              value={minutes}
              onChange={(e) => setMinutes(Number(e.target.value))}
            />
          </label>
          <p className="muted small">{t("standby.intervalHelp")}</p>
          <div className="actions">
            <button
              type="submit"
              disabled={busy || minutes < 5 || minutes > 1440}
            >
              {t("standby.save")}
            </button>
          </div>
        </form>
      </section>

      <section className="card stack" aria-labelledby="standby-agents">
        <h2 id="standby-agents">{t("standby.agents")}</h2>
        <table>
          <thead>
            <tr>
              <th>{t("standby.agent")}</th>
              <th>{t("standby.host")}</th>
              <th>{t("standby.role")}</th>
              <th>{t("standby.heartbeat")}</th>
              <th />
              <th />
            </tr>
          </thead>
          <tbody>
            {view.agents.map((a) => (
              <AgentRow
                key={a.id}
                agent={a}
                busy={busy}
                run={run}
                onToken={setToken}
                lastPrimary={
                  a.role === "primary" &&
                  a.status === "active" &&
                  view.agents.filter(
                    (o) => o.role === "primary" && o.status === "active",
                  ).length <= 1
                }
              />
            ))}
          </tbody>
        </table>
        <p className="muted small">{t("standby.agentsHelp")}</p>
        {token && <TokenBox token={token} onClose={() => setToken(null)} />}
        <AddAgent busy={busy} run={run} onToken={setToken} />
      </section>

      <AgentUpdates busy={busy} run={run} />

      {active && <Promote agent={active} busy={busy} run={run} />}
    </>
  );
}

function AgentRow({
  agent,
  busy,
  run,
  onToken,
  lastPrimary,
}: {
  agent: StandbyAgent;
  busy: boolean;
  run: (action: () => Promise<string>) => void;
  onToken: (token: AgentToken) => void;
  /** The only working primary agent: it cannot become a standby. */
  lastPrimary: boolean;
}) {
  const { t } = useTranslation();
  const next = agent.role === "standby" ? "primary" : "standby";
  const removable =
    agent.status === "pending" ||
    (agent.status === "active" && agent.role === "standby");
  return (
    <tr>
      <td>{agent.name}</td>
      <td>{agent.hostname}</td>
      <td>
        {agent.status === "pending"
          ? t("standby.pendingAgent")
          : t(`standby.roleValue.${agent.role}`)}
      </td>
      <td title={formatDate(agent.last_heartbeat_at)}>
        {formatRelative(agent.last_heartbeat_at)}
      </td>
      <td>
        <button
          type="button"
          className="small secondary"
          disabled={busy}
          onClick={() =>
            (agent.status !== "active" ||
              window.confirm(
                t("standby.tokenConfirm", { agent: agent.name }),
              )) &&
            run(async () => {
              onToken(await api.reissueAgentToken(agent.id));
              return t("standby.tokenIssued", { agent: agent.name });
            })
          }
        >
          {t("standby.newToken")}
        </button>{" "}
        {agent.status === "active" && !lastPrimary && (
          <button
            type="button"
            className="small secondary"
            disabled={busy}
            onClick={() =>
              window.confirm(
                t(`standby.roleConfirm.${next}`, { agent: agent.name }),
              ) &&
              run(async () => {
                await api.setAgentRole(agent.id, next);
                return t("standby.roleChanged", {
                  agent: agent.name,
                  role: t(`standby.roleValue.${next}`),
                });
              })
            }
          >
            {t(`standby.makeRole.${next}`)}
          </button>
        )}
      </td>
      <td className="row-actions">
        {removable && (
          <RowMenu
            name={agent.name}
            actions={[
              {
                icon: "trash",
                label: t("standby.removeAgent"),
                title: t("standby.removeTitle", { agent: agent.name }),
                danger: true,
                disabled: busy,
                onClick: () =>
                  window.confirm(
                    t("standby.removeConfirm", { agent: agent.name }),
                  ) &&
                  run(async () => {
                    await api.revokeAgent(agent.id);
                    return t("standby.agentRemoved", { agent: agent.name });
                  }),
              },
            ]}
          />
        )}
      </td>
    </tr>
  );
}

function Promote({
  agent,
  busy,
  run,
}: {
  agent: StandbyAgent;
  busy: boolean;
  run: (action: () => Promise<string>) => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [confirm, setConfirm] = useState("");
  return (
    <section className="card stack" aria-labelledby="standby-promote">
      <h2 id="standby-promote">{t("standby.promoteTitle")}</h2>
      <ol className="small">
        <li>{t("standby.step1")}</li>
        <li>{t("standby.step2")}</li>
        <li>{t("standby.step3")}</li>
        <li>{t("standby.step4")}</li>
      </ol>
      {!open ? (
        <div className="actions">
          <button
            type="button"
            className="danger"
            onClick={() => setOpen(true)}
          >
            {t("standby.promote", { agent: agent.name })}
          </button>
        </div>
      ) : (
        <form
          className="stack"
          aria-label={t("standby.promoteTitle")}
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              const r = await api.promoteStandby(agent.id, confirm.trim());
              setOpen(false);
              return t("standby.promoted", { agent: r.promoted });
            });
          }}
        >
          <p className="warn-text">{t("standby.promoteWarning")}</p>
          <label>
            {t("standby.confirm", { agent: agent.name })}
            <input
              value={confirm}
              autoComplete="off"
              placeholder={agent.name}
              onChange={(e) => setConfirm(e.target.value)}
            />
          </label>
          <div className="actions">
            <button
              type="submit"
              className="danger"
              disabled={busy || confirm.trim() !== agent.name}
            >
              {t("standby.promoteConfirm")}
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() => setOpen(false)}
            >
              {t("standby.cancel")}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

/** The one-time token and the commands to paste on the Carbonio server. */
function TokenBox({
  token,
  onClose,
}: {
  token: AgentToken;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const command = `echo '${token.enrollment_token}' | sudo carborewind-agent enroll`;
  const [copied, setCopied] = useState(false);
  return (
    <div className="alert info stack" role="status">
      <strong>
        {t("standby.tokenTitle", {
          agent: token.name,
          when: formatDate(token.enrollment_expires_at),
        })}
      </strong>
      <p className="small">{t("standby.tokenHelp")}</p>
      <pre className="small">
        <code>{command}</code>
      </pre>
      <pre className="small">
        <code>sudo systemctl enable --now carborewind-agent</code>
      </pre>
      <div className="actions">
        <button
          type="button"
          className="small"
          onClick={() => {
            navigator.clipboard
              ?.writeText(command)
              .then(() => setCopied(true))
              .catch(() => setCopied(false));
          }}
        >
          {copied ? t("standby.copied") : t("standby.copy")}
        </button>
        <button type="button" className="small secondary" onClick={onClose}>
          {t("standby.tokenDone")}
        </button>
      </div>
    </div>
  );
}

function AddAgent({
  busy,
  run,
  onToken,
}: {
  busy: boolean;
  run: (action: () => Promise<string>) => void;
  onToken: (token: AgentToken) => void;
}) {
  const { t } = useTranslation();
  const [name, setName] = useState("");
  const [hostname, setHostname] = useState("");
  const [role, setRole] = useState<"primary" | "standby">("standby");
  const valid =
    /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(name) &&
    /^[A-Za-z0-9.-]+$/.test(hostname);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    run(async () => {
      onToken(await api.createAgent({ name, hostname, role }));
      setName("");
      return t("standby.agentCreated", { agent: name });
    });
  };
  return (
    <details>
      <summary>{t("standby.addAgent")}</summary>
      <form className="stack" onSubmit={submit}>
        <div className="form-grid">
          <label>
            {t("standby.agentName")}
            <input
              value={name}
              onChange={(e) => setName(e.target.value.trim())}
              placeholder="secours-vm"
              required
            />
          </label>
          <label>
            {t("standby.agentHost")}
            <input
              value={hostname}
              onChange={(e) => setHostname(e.target.value.trim())}
              placeholder="mail.lnhc.dz"
              required
            />
          </label>
          <label>
            {t("standby.role")}
            <select
              value={role}
              onChange={(e) => setRole(e.target.value as "primary" | "standby")}
            >
              <option value="standby">{t("standby.roleValue.standby")}</option>
              <option value="primary">{t("standby.roleValue.primary")}</option>
            </select>
          </label>
        </div>
        <p className="muted small">{t("standby.addAgentHelp")}</p>
        <div className="actions">
          <button type="submit" disabled={busy || !valid}>
            {t("standby.createToken")}
          </button>
        </div>
      </form>
    </details>
  );
}

/** Agent package updates: the signed package of this server, installed by the agents. */
function AgentUpdates({
  busy,
  run,
}: {
  busy: boolean;
  run: (action: () => Promise<string>) => void;
}) {
  const { t } = useTranslation();
  const [data, reload] = useLoad<AgentUpdate>(
    () => api.agentUpdate(),
    [],
    30_000,
  );
  const act = (action: () => Promise<string>) =>
    run(async () => {
      const text = await action();
      reload();
      return text;
    });
  if (data.state !== "ready") return null;
  const view = data.data;
  const latest = view.published?.version;
  return (
    <section className="card stack" aria-labelledby="agent-updates">
      <h2 id="agent-updates">{t("agentUpdate.title")}</h2>
      <p className="muted small">
        {latest
          ? t("agentUpdate.published", { version: latest })
          : t("agentUpdate.none")}
      </p>
      <label className="check">
        <input
          type="checkbox"
          checked={view.auto}
          disabled={busy || !latest}
          onChange={(e) => {
            const auto = e.target.checked;
            act(async () => {
              await api.saveAgentUpdate(auto);
              return t(auto ? "agentUpdate.autoOn" : "agentUpdate.autoOff");
            });
          }}
        />{" "}
        {t("agentUpdate.auto")}
      </label>
      <div className="table-wrap">
        <table aria-label={t("agentUpdate.title")}>
          <thead>
            <tr>
              <th>{t("standby.agent")}</th>
              <th>{t("agentUpdate.version")}</th>
              <th>{t("agentUpdate.last")}</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {view.agents.map((a) => {
              const upToDate = !!latest && a.version === latest;
              // An old refusal says nothing once the agent runs the package offered.
              const last =
                a.last && !a.last.ok && upToDate ? null : (a.last ?? null);
              return (
                <tr key={a.id}>
                  <td>
                    {a.name}{" "}
                    <span className="muted small">
                      (
                      {t(`standby.roleValue.${a.role}`, {
                        defaultValue: a.role,
                      })}
                      )
                    </span>
                  </td>
                  <td>
                    <code>{a.version ?? "?"}</code>{" "}
                    {upToDate ? (
                      <span className="badge ok">
                        {t("agentUpdate.upToDate")}
                      </span>
                    ) : a.requested ? (
                      <span className="badge info">
                        {t("agentUpdate.pending")}
                      </span>
                    ) : null}
                  </td>
                  <td className="small">
                    {last
                      ? last.ok
                        ? t("agentUpdate.lastOk", {
                            version: last.version,
                            when: formatDate(last.at),
                          })
                        : t("agentUpdate.lastFailed", {
                            version: last.version,
                            error: last.error ?? "?",
                          })
                      : "—"}
                  </td>
                  <td>
                    {latest && !upToDate && !a.requested && !view.auto && (
                      <button
                        type="button"
                        className="small"
                        disabled={busy}
                        onClick={() =>
                          act(async () => {
                            await api.requestAgentUpgrade(a.id);
                            return t("agentUpdate.requested", {
                              agent: a.name,
                              version: latest,
                            });
                          })
                        }
                      >
                        {t("agentUpdate.update")}
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="muted small">{t("agentUpdate.help")}</p>
    </section>
  );
}
