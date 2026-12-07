import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type {
  OrgAssignResult,
  OrgContact,
  OrgKind,
  OrgTree,
  OrgUnit,
} from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { LoadView, errorMessage, useLoad } from "../components/common";
import { NoticeBar, type Notice } from "../components/notices";
import { parseAddresses } from "./ListsPage";
import { orderTree, orgAccountsUrl, orgOption } from "../utils/org";

export const ORG_KINDS: OrgKind[] = ["dg", "dr", "unit", "antenna", "other"];

/** One notice for « N assigned, M already there, K unknown ». */
export function assignNotice(
  r: OrgAssignResult,
  t: (k: string, o?: Record<string, unknown>) => string,
): Notice {
  const parts = [t("org.assigned", { count: r.assigned })];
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
    text: parts.join(" · "),
  };
}

function PasteForm({
  unit,
  onDone,
}: {
  unit: OrgUnit;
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
      .assignOrgUnit(unit.id, { emails })
      .then((r) => {
        setText("");
        onDone(assignNotice(r, t));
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
        {t("org.paste", { name: unit.name })}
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
          {t("org.assign")}
        </button>
      </div>
    </form>
  );
}

function MoveForm({
  unit,
  tree,
  onMove,
}: {
  unit: OrgUnit;
  tree: OrgTree;
  onMove: (parent: string | null) => void;
}) {
  const { t } = useTranslation();
  const [parent, setParent] = useState(unit.parent_id ?? "");
  // Not under itself nor under one of its sub-structures.
  const below = new Set<string>([unit.id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const u of tree.units)
      if (u.parent_id && below.has(u.parent_id) && !below.has(u.id)) {
        below.add(u.id);
        grew = true;
      }
  }
  return (
    <form
      className="row"
      onSubmit={(e) => {
        e.preventDefault();
        onMove(parent || null);
      }}
    >
      <label className="grow">
        {t("org.moveUnder", { name: unit.name })}
        <select value={parent} onChange={(e) => setParent(e.target.value)}>
          <option value="">{t("org.top")}</option>
          {orderTree(tree.units)
            .filter(({ unit: u }) => !below.has(u.id))
            .map(({ unit: u, depth }) => (
              <option key={u.id} value={u.id}>
                {orgOption(u, depth)}
              </option>
            ))}
        </select>
      </label>
      <button type="submit" disabled={parent === (unit.parent_id ?? "")}>
        {t("org.move")}
      </button>
    </form>
  );
}

/** Change the code, the name and the type of a structure. */
const CONTACT_KEYS = ["phone", "fax", "address", "website"] as const;

/** « Tél. 021… · Fax 021… · Adresse » under the name of a structure. */
function contactLine(
  contact: Partial<OrgContact> | undefined,
  t: (k: string) => string,
): string {
  return CONTACT_KEYS.filter((k) => contact?.[k])
    .map((k) => `${t(`org.contactShort.${k}`)} ${contact?.[k] ?? ""}`)
    .join(" · ");
}

function EditForm({
  unit,
  onSave,
  onCancel,
}: {
  unit: OrgUnit;
  onSave: (changes: {
    code?: string;
    name?: string;
    kind?: OrgKind;
    contact?: OrgContact;
  }) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [code, setCode] = useState(unit.code);
  const [name, setName] = useState(unit.name);
  const [kind, setKind] = useState<OrgKind>(unit.kind);
  const initial: OrgContact = {
    phone: unit.contact?.phone ?? "",
    fax: unit.contact?.fax ?? "",
    address: unit.contact?.address ?? "",
    website: unit.contact?.website ?? "",
  };
  const [contact, setContact] = useState<OrgContact>(initial);
  const contactChanged = CONTACT_KEYS.some(
    (k) => contact[k].trim() !== initial[k],
  );
  const changes = {
    ...(code.trim() !== unit.code ? { code: code.trim() } : {}),
    ...(name.trim() !== unit.name ? { name: name.trim() } : {}),
    ...(kind !== unit.kind ? { kind } : {}),
    ...(contactChanged ? { contact } : {}),
  };
  return (
    <form
      className="row edit-unit"
      aria-label={t("org.editTitle", { name: unit.name })}
      onSubmit={(e) => {
        e.preventDefault();
        onSave(changes);
      }}
    >
      <label>
        {t("org.code")}
        <input
          value={code}
          maxLength={64}
          required
          onChange={(e) => setCode(e.target.value)}
        />
      </label>
      <label className="grow">
        {t("org.name")}
        <input
          value={name}
          maxLength={255}
          required
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      <label>
        {t("org.kind")}
        <select
          value={kind}
          onChange={(e) => setKind(e.target.value as OrgKind)}
        >
          {ORG_KINDS.map((k) => (
            <option key={k} value={k}>
              {t(`org.kinds.${k}`)}
            </option>
          ))}
        </select>
      </label>
      <fieldset className="row grow contact-fields">
        <legend className="small">{t("org.contact")}</legend>
        {CONTACT_KEYS.map((k) => (
          <label key={k} className={k === "address" ? "grow" : undefined}>
            {t(`org.contactField.${k}`)}
            <input
              value={contact[k]}
              maxLength={k === "address" ? 500 : 255}
              onChange={(e) => setContact({ ...contact, [k]: e.target.value })}
            />
          </label>
        ))}
      </fieldset>
      <button
        type="submit"
        disabled={
          Object.keys(changes).length === 0 || !code.trim() || !name.trim()
        }
      >
        {t("save")}
      </button>
      <button type="button" className="link small" onClick={onCancel}>
        {t("cancel")}
      </button>
    </form>
  );
}

/** Menu Structures: DG, DR, units, antennas, and the accounts of each one. */
export function OrgUnitsPage() {
  const { t } = useTranslation();
  const { canManageSettings, canManagePolicies } = useAuth();
  const assign = canManagePolicies(null);
  const [load, reload] = useLoad<OrgTree>(() => api.orgUnits(), []);
  const [notice, setNotice] = useState<Notice>(null);
  const [open, setOpen] = useState<{
    id: string;
    what: "paste" | "move" | "edit";
  } | null>(null);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<OrgKind | "">("");
  const [parent, setParent] = useState("");
  const [busy, setBusy] = useState(false);

  const run = (action: () => Promise<unknown>, ok: string | null) => {
    setNotice(null);
    action()
      .then(() => {
        if (ok) setNotice({ kind: "ok", text: ok });
        setOpen(null);
        reload();
      })
      .catch((err: unknown) =>
        setNotice({
          kind: "error",
          text: t("error", { message: errorMessage(err) }),
        }),
      );
  };

  const importFile = (file: File) => {
    setBusy(true);
    setNotice(null);
    api
      .importOrgUnits(file)
      .then((r) => {
        const errors = r.errors
          .slice(0, 10)
          .map((e) => t("org.lineError", { line: e.line, message: e.message }))
          .join(" · ");
        setNotice({
          kind: r.errors.length ? "error" : "ok",
          text:
            t("org.imported", { created: r.created, updated: r.updated }) +
            (errors ? ` — ${errors}` : ""),
        });
        reload();
      })
      .catch((err: unknown) =>
        setNotice({
          kind: "error",
          text: t("error", { message: errorMessage(err) }),
        }),
      )
      .finally(() => setBusy(false));
  };

  const create = (event: FormEvent) => {
    event.preventDefault();
    const n = name.trim();
    run(
      async () => {
        await api.createOrgUnit({
          code: code.trim(),
          name: n,
          kind: kind || null,
          parent_id: parent || null,
        });
        setCode("");
        setName("");
        setKind("");
      },
      t("org.created", { name: n }),
    );
  };

  return (
    <>
      <h1>{t("org.title")}</h1>
      <p className="muted">{t("org.intro")}</p>
      <NoticeBar notice={notice} />
      <LoadView load={load} reload={reload}>
        {(tree) => {
          const ordered = orderTree(tree.units);
          const pending = tree.units.filter((u) => u.needs_parent).length;
          return (
            <>
              {canManageSettings && (
                <section className="card stack" aria-labelledby="org-import">
                  <h2 id="org-import">{t("org.importTitle")}</h2>
                  <p className="muted small">{t("org.importHelp")}</p>
                  <label>
                    {t("org.file")}
                    <input
                      type="file"
                      accept=".xlsx,.csv"
                      disabled={busy}
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file) importFile(file);
                        e.target.value = "";
                      }}
                    />
                  </label>
                  <form className="row" onSubmit={create}>
                    <label>
                      {t("org.code")}
                      <input
                        value={code}
                        maxLength={64}
                        size={8}
                        onChange={(e) => setCode(e.target.value)}
                      />
                    </label>
                    <label className="grow">
                      {t("org.name")}
                      <input
                        value={name}
                        maxLength={255}
                        placeholder={t("org.namePlaceholder")}
                        onChange={(e) => setName(e.target.value)}
                      />
                    </label>
                    <label>
                      {t("org.kind")}
                      <select
                        value={kind}
                        onChange={(e) =>
                          setKind(e.target.value as OrgKind | "")
                        }
                      >
                        <option value="">{t("org.kindAuto")}</option>
                        {ORG_KINDS.map((k) => (
                          <option key={k} value={k}>
                            {t(`org.kinds.${k}`)}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label>
                      {t("org.parent")}
                      <select
                        value={parent}
                        onChange={(e) => setParent(e.target.value)}
                      >
                        <option value="">{t("org.top")}</option>
                        {ordered.map(({ unit: u, depth }) => (
                          <option key={u.id} value={u.id}>
                            {orgOption(u, depth)}
                          </option>
                        ))}
                      </select>
                    </label>
                    <button
                      type="submit"
                      disabled={!code.trim() || !name.trim()}
                    >
                      {t("org.create")}
                    </button>
                  </form>
                </section>
              )}
              <p className="row">
                <span className="grow">
                  {t("org.summary", {
                    units: tree.units.length,
                    accounts: tree.accounts,
                  })}{" "}
                  <Link to={`/accounts?f=${encodeURIComponent("org:not_set")}`}>
                    {t("org.unassigned", { count: tree.unassigned })}
                  </Link>
                </span>
                {pending > 0 && (
                  <span className="badge warn">
                    {t("org.pending", { count: pending })}
                  </span>
                )}
              </p>
              {ordered.length === 0 ? (
                <p className="muted">{t("org.empty")}</p>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>{t("org.name")}</th>
                        <th>{t("org.kind")}</th>
                        <th>{t("org.code")}</th>
                        <th className="num">{t("org.direct")}</th>
                        <th className="num">{t("org.total")}</th>
                        <th>{t("accounts.actions")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {ordered.map(({ unit: u, depth }) => (
                        <tr key={u.id}>
                          <td className="wrap">
                            <span style={{ paddingLeft: `${depth * 1.25}rem` }}>
                              {depth > 0 && (
                                <span className="muted" aria-hidden="true">
                                  └{" "}
                                </span>
                              )}
                              <strong>{u.name}</strong>
                            </span>
                            {u.needs_parent && (
                              <>
                                {" "}
                                <span className="badge warn">
                                  {t("org.needsParent")}
                                </span>
                              </>
                            )}
                            {contactLine(u.contact, t) && (
                              <>
                                <br />
                                <span className="muted small">
                                  {contactLine(u.contact, t)}
                                </span>
                              </>
                            )}
                            {open?.id === u.id && open.what === "paste" && (
                              <PasteForm
                                unit={u}
                                onDone={(n) => {
                                  setNotice(n);
                                  reload();
                                }}
                              />
                            )}
                            {open?.id === u.id && open.what === "edit" && (
                              <EditForm
                                unit={u}
                                onCancel={() => setOpen(null)}
                                onSave={(changes) =>
                                  run(
                                    () => api.updateOrgUnit(u.id, changes),
                                    t("org.saved", {
                                      name: changes.name ?? u.name,
                                    }),
                                  )
                                }
                              />
                            )}
                            {open?.id === u.id && open.what === "move" && (
                              <MoveForm
                                unit={u}
                                tree={tree}
                                onMove={(p) =>
                                  run(
                                    () =>
                                      api.updateOrgUnit(u.id, { parent_id: p }),
                                    t("org.moved", { name: u.name }),
                                  )
                                }
                              />
                            )}
                          </td>
                          <td>{t(`org.kinds.${u.kind}`)}</td>
                          <td>{u.code}</td>
                          <td className="num">{u.direct}</td>
                          <td className="num">
                            <Link to={orgAccountsUrl(u.id)}>{u.total}</Link>
                          </td>
                          <td>
                            <div className="actions-inline">
                              <Link
                                className="button small secondary"
                                to={orgAccountsUrl(u.id)}
                              >
                                {t("lists.view")}
                              </Link>
                              {assign && (
                                <button
                                  type="button"
                                  className="small secondary"
                                  aria-expanded={
                                    open?.id === u.id && open.what === "paste"
                                  }
                                  onClick={() =>
                                    setOpen(
                                      open?.id === u.id && open.what === "paste"
                                        ? null
                                        : { id: u.id, what: "paste" },
                                    )
                                  }
                                >
                                  {t("lists.addAddresses")}
                                </button>
                              )}
                              {canManageSettings && (
                                <>
                                  <button
                                    type="button"
                                    className="link small"
                                    onClick={() =>
                                      setOpen(
                                        open?.id === u.id &&
                                          open.what === "move"
                                          ? null
                                          : { id: u.id, what: "move" },
                                      )
                                    }
                                  >
                                    {t("org.move")}
                                  </button>
                                  <button
                                    type="button"
                                    className="link small"
                                    aria-expanded={
                                      open?.id === u.id && open.what === "edit"
                                    }
                                    onClick={() =>
                                      setOpen(
                                        open?.id === u.id &&
                                          open.what === "edit"
                                          ? null
                                          : { id: u.id, what: "edit" },
                                      )
                                    }
                                  >
                                    {t("org.edit")}
                                  </button>
                                  <button
                                    type="button"
                                    className="link small"
                                    onClick={() => {
                                      if (
                                        window.confirm(
                                          t("org.deleteConfirm", {
                                            name: u.name,
                                          }),
                                        )
                                      )
                                        run(
                                          () => api.deleteOrgUnit(u.id),
                                          t("org.deleted", { name: u.name }),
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
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          );
        }}
      </LoadView>
      <p className="muted small">{t("org.help")}</p>
    </>
  );
}
