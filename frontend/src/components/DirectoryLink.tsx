import { useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { DirectoryEntry, User } from "../api/types";
import { errorMessage } from "./common";

/** Users → edit: the Active Directory account linked to a CarboRewind user.
 *
 * Linked, a local user logs in with its local password or the directory one, by username,
 * e-mail, AD login (sAMAccountName, DOMAIN\login) or UPN. A user created at its first AD
 * login can be merged into a local user (roles and link move over, it is deleted). */
export function DirectoryLinkSection({
  user,
  users,
  act,
}: {
  user: User;
  users: User[];
  act: (run: () => Promise<unknown>, ok: string) => Promise<void>;
}) {
  const { t } = useTranslation();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<DirectoryEntry[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [mergeId, setMergeId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const linked = !!(user.ldap_dn || user.ldap_login);
  const local = user.auth_source === "local";
  const directoryUsers = users.filter(
    (u) => u.id !== user.id && (u.auth_source === "ldap" || u.ldap_dn),
  );

  async function search(event: FormEvent) {
    event.preventDefault();
    setSearching(true);
    setError(null);
    try {
      setResults(await api.searchDirectory(query));
    } catch (err) {
      setResults(null);
      setError(t("error", { message: errorMessage(err) }));
    } finally {
      setSearching(false);
    }
  }

  const merge = (sourceId: string, name: string) => {
    if (
      window.confirm(
        t("directory.confirmMerge", { source: name, user: user.username }),
      )
    )
      void act(
        () => api.mergeUser(user.id, sourceId),
        t("directory.merged", { source: name }),
      );
  };

  return (
    <>
      <h3>{t("directory.section")}</h3>
      {linked ? (
        <div className="stack">
          <p>
            {t("directory.linkedTo", {
              login: user.ldap_login ?? "—",
              upn: user.ldap_upn ?? user.ldap_dn ?? "—",
            })}
          </p>
          <p className="muted small">
            {local ? t("directory.bothPasswords") : t("directory.onlyAd")}
          </p>
          {local && (
            <div className="actions">
              <button
                type="button"
                className="secondary"
                onClick={() => {
                  if (
                    window.confirm(
                      t("directory.confirmUnlink", { user: user.username }),
                    )
                  )
                    void act(
                      () => api.unlinkDirectory(user.id),
                      t("directory.unlinked"),
                    );
                }}
              >
                {t("directory.unlink")}
              </button>
            </div>
          )}
        </div>
      ) : (
        <p className="muted small">{t("directory.notLinked")}</p>
      )}
      {(local || linked) && (
        <>
          {!local && (
            <p className="muted small">{t("directory.relinkHelp")}</p>
          )}
          <form className="row" onSubmit={(e) => void search(e)}>
            <label className="grow">
              {t("directory.search")}
              <input
                type="search"
                minLength={2}
                required
                placeholder={t("directory.searchPlaceholder")}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <button
              type="submit"
              className="align-end secondary"
              disabled={searching}
            >
              {t("directory.searchButton")}
            </button>
          </form>
          {error && (
            <p role="alert" className="alert error">
              {error}
            </p>
          )}
          {results && results.length === 0 && (
            <p className="muted">{t("directory.noResult")}</p>
          )}
          {results && results.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>{t("directory.login")}</th>
                    <th>{t("directory.upn")}</th>
                    <th>{t("users.displayName")}</th>
                    <th>{t("directory.linkedUser")}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {results.map((e) => (
                    <tr key={e.dn} title={e.dn}>
                      <td>{e.login ?? "—"}</td>
                      <td>{e.upn ?? e.email ?? "—"}</td>
                      <td>{e.display_name ?? "—"}</td>
                      <td>{e.linked_user ?? "—"}</td>
                      <td>
                        {!e.linked_user_id && (
                          <button
                            type="button"
                            className="small"
                            onClick={() =>
                              void act(
                                () =>
                                  api.linkDirectory(
                                    user.id,
                                    e.upn ?? e.login ?? e.email ?? "",
                                  ),
                                t("directory.linked", {
                                  login: e.login ?? e.upn,
                                }),
                              )
                            }
                          >
                            {linked
                              ? t("directory.relink")
                              : t("directory.link")}
                          </button>
                        )}
                        {local &&
                          e.linked_user_id &&
                          e.linked_user_id !== user.id &&
                          e.linked_user && (
                            <button
                              type="button"
                              className="small secondary"
                              onClick={() =>
                                merge(
                                  e.linked_user_id ?? "",
                                  e.linked_user ?? "",
                                )
                              }
                            >
                              {t("directory.mergeHere")}
                            </button>
                          )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {local && directoryUsers.length > 0 && (
            <div className="row">
              <label className="grow">
                {t("directory.mergeUser")}
                <select
                  value={mergeId}
                  onChange={(e) => setMergeId(e.target.value)}
                >
                  <option value="">{t("directory.chooseUser")}</option>
                  {directoryUsers.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.username}
                      {u.ldap_upn ? ` (${u.ldap_upn})` : ""}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                className="align-end secondary"
                disabled={!mergeId}
                onClick={() =>
                  merge(
                    mergeId,
                    directoryUsers.find((u) => u.id === mergeId)?.username ??
                      "",
                  )
                }
              >
                {t("directory.merge")}
              </button>
            </div>
          )}
          {local && (
            <p className="muted small">{t("directory.mergeHelp")}</p>
          )}
        </>
      )}
    </>
  );
}
