import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { AccountItem, Page } from "../api/types";
import { LoadView, errorMessage, useLoad } from "./common";
import { NoticeBar, type Notice } from "./notices";

const PAGE = 50;

/** The accounts of a list or of a backup policy, edited in place: search among them, remove
 * some, find others by name or address and add them. ``filter`` names the members in the
 * account list (``list:in:<id>``, ``pol:in:<id>``); ``onAdd``/``onRemove`` change them and
 * return the message to show (absent: read-only). */
export function MembersEditor({
  label,
  filter,
  onAdd,
  onRemove,
  onChanged,
  readOnlyHint,
}: {
  label: string;
  filter: string;
  onAdd?: (ids: string[]) => Promise<Notice>;
  onRemove?: (ids: string[]) => Promise<Notice>;
  onChanged?: () => void;
  readOnlyHint?: string;
}) {
  const { t } = useTranslation();
  const [q, setQ] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [refresh, setRefresh] = useState(0);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);
  const [members, reload] = useLoad<Page<AccountItem>>(
    () =>
      api.accountList({
        q: q.trim() || undefined,
        filters: [filter],
        sort: "email",
        order: "asc",
        limit,
        offset: 0,
      }),
    [filter, q, limit, refresh],
  );
  const editable = !!(onAdd && onRemove);

  async function apply(action: () => Promise<Notice>) {
    setBusy(true);
    setNotice(null);
    try {
      setNotice(await action());
      setSelected(new Set());
      setRefresh((n) => n + 1);
      onChanged?.();
    } catch (err) {
      setNotice({
        kind: "error",
        text: t("error", { message: errorMessage(err) }),
      });
    } finally {
      setBusy(false);
    }
  }

  const remove = (ids: string[]) => {
    if (onRemove && ids.length) void apply(() => onRemove(ids));
  };

  return (
    <section className="members-editor stack" aria-label={label}>
      <NoticeBar notice={notice} />
      {editable && onAdd && (
        <AddAccounts
          filter={filter}
          busy={busy}
          onAdd={(ids) => void apply(() => onAdd(ids))}
        />
      )}
      {!editable && readOnlyHint && (
        <p className="muted small">{readOnlyHint}</p>
      )}
      <div className="row">
        <label className="grow">
          {t("members.search")}
          <input
            type="search"
            value={q}
            placeholder={t("members.searchPlaceholder")}
            onChange={(e) => {
              setQ(e.target.value);
              setLimit(PAGE);
            }}
          />
        </label>
        {editable && (
          <button
            type="button"
            className="small secondary"
            disabled={busy || selected.size === 0}
            onClick={() => remove([...selected])}
          >
            {t("members.removeSelected", { count: selected.size })}
          </button>
        )}
      </div>
      <LoadView load={members} reload={reload}>
        {(page) =>
          page.items.length === 0 ? (
            <p className="muted">
              {q.trim() ? t("members.noMatch") : t("members.empty")}
            </p>
          ) : (
            <>
              <p className="muted small">
                {t("members.count", { count: page.total })}
              </p>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      {editable && <th aria-label={t("members.select")} />}
                      <th>{t("members.account")}</th>
                      <th>{t("members.name")}</th>
                      <th>{t("members.status")}</th>
                      {editable && <th />}
                    </tr>
                  </thead>
                  <tbody>
                    {page.items.map((a) => (
                      <tr key={a.id}>
                        {editable && (
                          <td>
                            <input
                              type="checkbox"
                              aria-label={t("members.selectOne", {
                                email: a.email,
                              })}
                              checked={selected.has(a.id)}
                              onChange={() => {
                                const next = new Set(selected);
                                if (next.has(a.id)) next.delete(a.id);
                                else next.add(a.id);
                                setSelected(next);
                              }}
                            />
                          </td>
                        )}
                        <td className="wrap">{a.email}</td>
                        <td className="wrap">{a.display_name ?? "—"}</td>
                        <td>
                          {t(`status.${a.status}`, { defaultValue: a.status })}
                        </td>
                        {editable && (
                          <td>
                            <button
                              type="button"
                              className="link small"
                              disabled={busy}
                              aria-label={t("members.removeOne", {
                                email: a.email,
                              })}
                              onClick={() => remove([a.id])}
                            >
                              {t("members.remove")}
                            </button>
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {page.total > page.items.length && (
                <button
                  type="button"
                  className="small secondary"
                  onClick={() => setLimit((n) => n + PAGE)}
                >
                  {t("members.more", {
                    count: page.total - page.items.length,
                  })}
                </button>
              )}
            </>
          )
        }
      </LoadView>
    </section>
  );
}

/** Find accounts that are not members yet (address, name, alias) and add them. */
function AddAccounts({
  filter,
  busy,
  onAdd,
}: {
  filter: string;
  busy: boolean;
  onAdd: (ids: string[]) => void;
}) {
  const { t } = useTranslation();
  const [q, setQ] = useState("");
  const [found, setFound] = useState<AccountItem[]>([]);
  const outside = filter.replace(":in:", ":not_in:");

  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) {
      setFound([]);
      return;
    }
    let live = true;
    const timer = window.setTimeout(() => {
      api
        .accountList({
          q: term,
          filters: outside.includes(":not_in:") ? [outside] : [],
          sort: "email",
          order: "asc",
          limit: 8,
          offset: 0,
        })
        .then((r) => live && setFound(r.items))
        .catch(() => live && setFound([]));
    }, 250);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [q, outside]);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (found.length === 1 && found[0]) {
      onAdd([found[0].id]);
      setQ("");
    }
  };

  return (
    <form className="stack" onSubmit={submit}>
      <label>
        {t("members.add")}
        <input
          type="search"
          value={q}
          placeholder={t("members.addPlaceholder")}
          onChange={(e) => setQ(e.target.value)}
        />
      </label>
      {found.length > 0 && (
        <ul className="plain members-found">
          {found.map((a) => (
            <li key={a.id}>
              <span className="grow">
                {a.email}
                {a.display_name && (
                  <span className="muted small"> — {a.display_name}</span>
                )}
              </span>
              <button
                type="button"
                className="small"
                disabled={busy}
                aria-label={t("members.addOne", { email: a.email })}
                onClick={() => {
                  onAdd([a.id]);
                  setFound(found.filter((x) => x.id !== a.id));
                }}
              >
                {t("members.addButton")}
              </button>
            </li>
          ))}
        </ul>
      )}
      {q.trim().length >= 2 && found.length === 0 && (
        <p className="muted small">{t("members.nothingToAdd")}</p>
      )}
    </form>
  );
}
