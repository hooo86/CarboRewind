import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useLocation } from "react-router-dom";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { Domain, Page } from "../api/types";
import { AccountPicker } from "../components/AccountPicker";
import { LoadView, errorMessage, useLoad } from "../components/common";
import { NoticeBar, type Notice } from "../components/notices";

/** Mailboxes handed over from the list of accounts (« Exporter les correspondants »). */
interface Preselection {
  emails?: string[];
}

/** Contacts for Outlook (CSV): accounts of domains, and/or correspondents of mailboxes. */
export function ContactsExportPage() {
  const { t } = useTranslation();
  const location = useLocation();
  const incoming = (location.state as Preselection | null)?.emails ?? [];
  const [domains] = useLoad<Page<Domain>>(() => api.domains(), []);
  const [domainIds, setDomainIds] = useState<Set<string>>(new Set());
  const [aliases, setAliases] = useState(false);
  const [mailboxes, setMailboxes] = useState<string[]>(incoming);
  const [draft, setDraft] = useState("");
  const [since, setSince] = useState("");
  const [minMessages, setMinMessages] = useState(1);
  const [internal, setInternal] = useState(true);
  const [automated, setAutomated] = useState(true);
  const [category, setCategory] = useState("");
  const [encoding, setEncoding] = useState<"utf-8" | "windows-1252">("utf-8");
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);

  const addMailbox = () => {
    const email = draft.trim().toLowerCase();
    if (email && !mailboxes.includes(email))
      setMailboxes([...mailboxes, email]);
    setDraft("");
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setNotice(null);
    api
      .exportContacts({
        domain_ids: [...domainIds],
        include_aliases: aliases,
        account_ids: [],
        account_emails: mailboxes,
        since: since || null,
        min_messages: minMessages,
        exclude_internal: internal,
        exclude_automated: automated,
        category: category.trim(),
        encoding,
      })
      .then(({ filename, count }) =>
        setNotice({
          kind: "ok",
          text: t("contactsExport.done", { count: count ?? 0, file: filename }),
        }),
      )
      .catch((err: unknown) =>
        setNotice({
          kind: "error",
          text: t("error", { message: errorMessage(err) }),
        }),
      )
      .finally(() => setBusy(false));
  };

  const empty = domainIds.size === 0 && mailboxes.length === 0;
  return (
    <>
      <p>
        <Link to="/accounts">← {t("accounts.title")}</Link>
      </p>
      <h1>{t("contactsExport.title")}</h1>
      <p className="muted">{t("contactsExport.intro")}</p>
      <form className="stack" onSubmit={submit}>
        <section className="card stack" aria-labelledby="ce-domains">
          <h2 id="ce-domains">{t("contactsExport.domainsTitle")}</h2>
          <p className="muted small">{t("contactsExport.domainsHelp")}</p>
          <LoadView load={domains}>
            {(page) => (
              <div className="row">
                {page.items.map((d) => (
                  <label key={d.id} className="check">
                    <input
                      type="checkbox"
                      checked={domainIds.has(d.id)}
                      onChange={() => {
                        const next = new Set(domainIds);
                        if (next.has(d.id)) next.delete(d.id);
                        else next.add(d.id);
                        setDomainIds(next);
                      }}
                    />
                    {d.name}{" "}
                    <span className="muted small">({d.account_count})</span>
                  </label>
                ))}
              </div>
            )}
          </LoadView>
          <label className="check">
            <input
              type="checkbox"
              checked={aliases}
              onChange={(e) => setAliases(e.target.checked)}
            />
            {t("contactsExport.aliases")}
          </label>
        </section>

        <section className="card stack" aria-labelledby="ce-mail">
          <h2 id="ce-mail">{t("contactsExport.mailTitle")}</h2>
          <p className="muted small">{t("contactsExport.mailHelp")}</p>
          <div className="row">
            <AccountPicker
              label={t("contactsExport.mailbox")}
              value={draft}
              onChange={setDraft}
            />
            <button
              type="button"
              className="secondary"
              disabled={!draft.trim()}
              onClick={addMailbox}
            >
              {t("contactsExport.add")}
            </button>
          </div>
          {mailboxes.length > 0 && (
            <ul className="plain">
              {mailboxes.map((m) => (
                <li key={m}>
                  <code>{m}</code>{" "}
                  <button
                    type="button"
                    className="link small"
                    aria-label={t("contactsExport.remove", { email: m })}
                    onClick={() =>
                      setMailboxes(mailboxes.filter((x) => x !== m))
                    }
                  >
                    {t("contactsExport.removeShort")}
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="row">
            <label>
              {t("contactsExport.since")}
              <input
                type="date"
                value={since}
                onChange={(e) => setSince(e.target.value)}
              />
            </label>
            <label>
              {t("contactsExport.minMessages")}
              <input
                type="number"
                min={1}
                value={minMessages}
                style={{ width: "6rem" }}
                onChange={(e) => setMinMessages(Number(e.target.value) || 1)}
              />
            </label>
          </div>
          <label className="check">
            <input
              type="checkbox"
              checked={internal}
              onChange={(e) => setInternal(e.target.checked)}
            />
            {t("contactsExport.excludeInternal")}
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={automated}
              onChange={(e) => setAutomated(e.target.checked)}
            />
            {t("contactsExport.excludeAutomated")}
          </label>
        </section>

        <section className="card stack" aria-labelledby="ce-file">
          <h2 id="ce-file">{t("contactsExport.fileTitle")}</h2>
          <div className="row">
            <label className="grow">
              {t("contactsExport.category")}
              <input
                value={category}
                maxLength={100}
                placeholder={t("contactsExport.categoryPlaceholder")}
                onChange={(e) => setCategory(e.target.value)}
              />
            </label>
            <label>
              {t("contactsExport.encoding")}
              <select
                value={encoding}
                onChange={(e) =>
                  setEncoding(e.target.value as "utf-8" | "windows-1252")
                }
              >
                <option value="utf-8">{t("contactsExport.utf8")}</option>
                <option value="windows-1252">
                  {t("contactsExport.cp1252")}
                </option>
              </select>
            </label>
          </div>
          <NoticeBar notice={notice} />
          <div>
            <button type="submit" disabled={busy || empty}>
              {t("contactsExport.download")}
            </button>
          </div>
          <details>
            <summary>{t("contactsExport.howTo")}</summary>
            <ol className="small">
              {[1, 2, 3].map((n) => (
                <li key={n}>{t(`contactsExport.steps.s${n}`)}</li>
              ))}
            </ol>
          </details>
        </section>
      </form>
    </>
  );
}
