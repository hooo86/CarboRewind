import { Fragment, useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { AccountListInfo, ListMembersResult } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { LoadView, errorMessage, useLoad } from "../components/common";
import { MembersEditor } from "../components/MembersEditor";
import { NoticeBar, type Notice } from "../components/notices";
import { CronText } from "../components/CronText";

/** One notice for « N added, M already there, K unknown ». */
export function membersNotice(
  r: ListMembersResult,
  t: TFunction,
): Notice {
  const parts = [t("lists.added", { count: r.added })];
  if (r.already) parts.push(t("lists.already", { count: r.already }));
  if (r.refused) parts.push(t("lists.refused", { count: r.refused }));
  if (r.unknown.length)
    parts.push(
      t("lists.unknown", {
        count: r.unknown.length,
        list: r.unknown.slice(0, 10).join(", "),
      }),
    );
  return {
    kind: r.unknown.length || r.refused ? "error" : "ok",
    text: `${parts.join(" · ")} — ${t("lists.total", { count: r.count })}`,
  };
}

/** Addresses pasted one per line (or separated by commas, semicolons, spaces). */
export function parseAddresses(text: string): string[] {
  return [
    ...new Set(
      text
        .split(/[\s,;]+/)
        .map((v) => v.trim().replace(/^<|>$/g, "").toLowerCase())
        .filter((v) => v.includes("@")),
    ),
  ];
}

function PasteForm({
  list,
  onDone,
}: {
  list: AccountListInfo;
  onDone: (n: Notice) => void;
}) {
  const { t } = useTranslation();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const emails = parseAddresses(text);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    api
      .addListMembers(list.id, { emails })
      .then((r) => {
        setText("");
        onDone(membersNotice(r, t));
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
    <form className="stack" onSubmit={submit}>
      <label>
        {t("lists.paste", { name: list.name })}
        <textarea
          rows={5}
          value={text}
          placeholder={"ana@lnhc.dz\nben@lnhc.dz"}
          onChange={(e) => setText(e.target.value)}
        />
      </label>
      <div className="row">
        <span className="muted small grow">
          {t("lists.pasteCount", { count: emails.length })}
        </span>
        <button type="submit" disabled={busy || emails.length === 0}>
          {t("lists.addPasted")}
        </button>
      </div>
    </form>
  );
}

/** « Modifier »: name, description and accounts of a list, in place. */
function ListEditor({
  list,
  onSaved,
  onClose,
}: {
  list: AccountListInfo;
  onSaved: (n: Notice) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [name, setName] = useState(list.name);
  const [description, setDescription] = useState(list.description ?? "");
  const [busy, setBusy] = useState(false);
  const changed =
    name.trim() !== list.name ||
    description.trim() !== (list.description ?? "");
  const save = (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    api
      .updateList(list.id, {
        name: name.trim(),
        description: description.trim(),
      })
      .then(() =>
        onSaved({ kind: "ok", text: t("lists.saved", { name: name.trim() }) }),
      )
      .catch((err: unknown) =>
        onSaved({
          kind: "error",
          text: t("error", { message: errorMessage(err) }),
        }),
      )
      .finally(() => setBusy(false));
  };
  return (
    <div className="card stack list-editor">
      <div className="row">
        <h3 className="grow">{t("lists.editTitle", { name: list.name })}</h3>
        <button type="button" className="small secondary" onClick={onClose}>
          {t("lists.close")}
        </button>
      </div>
      <form className="row" onSubmit={save}>
        <label className="grow">
          {t("lists.name")}
          <input
            value={name}
            maxLength={255}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <label className="grow">
          {t("lists.description")}
          <input
            value={description}
            maxLength={2000}
            onChange={(e) => setDescription(e.target.value)}
          />
        </label>
        <button type="submit" disabled={busy || !changed || !name.trim()}>
          {t("lists.save")}
        </button>
      </form>
      <MembersEditor
        label={t("lists.members", { name: list.name })}
        filter={`list:in:${list.id}`}
        onAdd={async (ids) =>
          membersNotice(
            await api.addListMembers(list.id, { account_ids: ids }),
            t,
          )
        }
        onRemove={async (ids) => {
          const r = await api.removeListMembers(list.id, { account_ids: ids });
          return {
            kind: "ok",
            text: `${t("members.removed", { count: ids.length })} — ${t("lists.total", { count: r.count })}`,
          };
        }}
        onChanged={() => onSaved(null)}
      />
    </div>
  );
}

/** Menu Listes: named lists of accounts, each with its own backup policies. */
export function ListsPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { canManagePolicies } = useAuth();
  const manage = canManagePolicies(null);
  const [load, reload] = useLoad<AccountListInfo[]>(() => api.lists(), []);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [edit, setEdit] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice>(null);

  const run = (action: () => Promise<unknown>, ok: string | null) => {
    setNotice(null);
    action()
      .then(() => {
        if (ok) setNotice({ kind: "ok", text: ok });
        reload();
      })
      .catch((err: unknown) =>
        setNotice({
          kind: "error",
          text: t("error", { message: errorMessage(err) }),
        }),
      );
  };

  const create = (event: FormEvent) => {
    event.preventDefault();
    const n = name.trim();
    if (!n) return;
    run(
      async () => {
        await api.createList(n, description.trim());
        setName("");
        setDescription("");
      },
      t("lists.created", { name: n }),
    );
  };

  return (
    <>
      <h1>{t("lists.title")}</h1>
      <p className="muted">{t("lists.intro")}</p>
      <NoticeBar notice={notice} />
      {manage && (
        <section className="card stack" aria-labelledby="lists-new">
          <h2 id="lists-new">{t("lists.new")}</h2>
          <form className="row" onSubmit={create}>
            <label className="grow">
              {t("lists.name")}
              <input
                value={name}
                maxLength={255}
                placeholder={t("lists.namePlaceholder")}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <label className="grow">
              {t("lists.description")}
              <input
                value={description}
                maxLength={2000}
                onChange={(e) => setDescription(e.target.value)}
              />
            </label>
            <button type="submit" disabled={!name.trim()}>
              {t("lists.create")}
            </button>
          </form>
        </section>
      )}
      <LoadView load={load} reload={reload}>
        {(lists) =>
          lists.length === 0 ? (
            <p className="muted">{t("lists.empty")}</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t("lists.name")}</th>
                    <th className="num">{t("lists.accounts")}</th>
                    <th>{t("lists.backups")}</th>
                    <th>{t("accounts.actions")}</th>
                  </tr>
                </thead>
                <tbody>
                  {lists.map((l) => (
                    <Fragment key={l.id}>
                      <tr>
                        <td className="wrap">
                          <strong>{l.name}</strong>
                          {l.description && (
                            <>
                              <br />
                              <span className="muted small">
                                {l.description}
                              </span>
                            </>
                          )}
                          {open === l.id && (
                            <PasteForm
                              list={l}
                              onDone={(n) => {
                                setNotice(n);
                                reload();
                              }}
                            />
                          )}
                        </td>
                        <td className="num">
                          <Link
                            to={`/accounts?f=${encodeURIComponent(`list:in:${l.id}`)}`}
                          >
                            {l.count}
                          </Link>
                        </td>
                        <td className="wrap small">
                          {l.policies.length === 0 ? (
                            <span className="warn-text">
                              {t("lists.noPolicy")}
                            </span>
                          ) : (
                            l.policies.map((p) => (
                              <div key={p.id}>
                                {p.name}{" "}
                                <span className="muted">
                                  (
                                  {p.enabled ? (
                                    <CronText cron={p.schedule} />
                                  ) : (
                                    t("lists.disabled")
                                  )}
                                  )
                                </span>
                              </div>
                            ))
                          )}
                        </td>
                        <td>
                          <div className="actions-inline">
                            <Link
                              className="button small secondary"
                              to={`/accounts?f=${encodeURIComponent(`list:in:${l.id}`)}`}
                            >
                              {t("lists.view")}
                            </Link>
                            {manage && (
                              <>
                                <button
                                  type="button"
                                  className="small"
                                  aria-expanded={edit === l.id}
                                  onClick={() =>
                                    setEdit(edit === l.id ? null : l.id)
                                  }
                                >
                                  {t("lists.edit")}
                                </button>
                                <button
                                  type="button"
                                  className="small secondary"
                                  aria-expanded={open === l.id}
                                  onClick={() =>
                                    setOpen(open === l.id ? null : l.id)
                                  }
                                >
                                  {t("lists.addAddresses")}
                                </button>
                                <button
                                  type="button"
                                  className="small"
                                  onClick={() =>
                                    navigate("/policies", {
                                      state: { listId: l.id, listName: l.name },
                                    })
                                  }
                                >
                                  {t("lists.schedule")}
                                </button>
                                <button
                                  type="button"
                                  className="link small"
                                  onClick={() => {
                                    const n = window.prompt(
                                      t("lists.renamePrompt"),
                                      l.name,
                                    );
                                    if (n && n.trim() && n.trim() !== l.name)
                                      run(
                                        () =>
                                          api.updateList(l.id, {
                                            name: n.trim(),
                                          }),
                                        null,
                                      );
                                  }}
                                >
                                  {t("lists.rename")}
                                </button>
                                <button
                                  type="button"
                                  className="link small"
                                  disabled={l.count === 0}
                                  onClick={() => {
                                    if (
                                      window.confirm(
                                        t("lists.clearConfirm", {
                                          name: l.name,
                                        }),
                                      )
                                    )
                                      run(
                                        () =>
                                          api.removeListMembers(l.id, {
                                            all: true,
                                          }),
                                        t("lists.cleared", { name: l.name }),
                                      );
                                  }}
                                >
                                  {t("lists.clear")}
                                </button>
                                <button
                                  type="button"
                                  className="link small"
                                  onClick={() => {
                                    if (
                                      window.confirm(
                                        t("lists.deleteConfirm", {
                                          name: l.name,
                                        }),
                                      )
                                    )
                                      run(
                                        () => api.deleteList(l.id),
                                        t("lists.deleted", { name: l.name }),
                                      );
                                  }}
                                >
                                  {t("delete")}
                                </button>
                              </>
                            )}
                          </div>
                        </td>
                      </tr>
                      {edit === l.id && (
                        <tr className="edit-row">
                          <td colSpan={4}>
                            <ListEditor
                              list={l}
                              onSaved={(n) => {
                                setNotice(n);
                                reload();
                              }}
                              onClose={() => setEdit(null)}
                            />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
      </LoadView>
      <p className="muted small">{t("lists.help")}</p>
    </>
  );
}
