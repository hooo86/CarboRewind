import { useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type {
  DirectoryKind,
  DirectorySettings,
  DirectoryTest,
} from "../api/types";
import { LoadView, errorMessage, useLoad } from "./common";
import { NoticeBar, type Notice } from "./notices";

function Form({
  initial,
  onSaved,
}: {
  initial: DirectorySettings;
  onSaved: () => void;
}) {
  const { t } = useTranslation();
  const [enabled, setEnabled] = useState(initial.enabled);
  const [kind, setKind] = useState<DirectoryKind>(initial.kind);
  const [url, setUrl] = useState(initial.url);
  const [startTls, setStartTls] = useState(initial.start_tls);
  const [caPem, setCaPem] = useState(initial.ca_pem);
  const [bindDn, setBindDn] = useState(initial.bind_dn);
  const [password, setPassword] = useState("");
  const [base, setBase] = useState(initial.user_base);
  const [filter, setFilter] = useState(initial.user_filter);
  const [group, setGroup] = useState(initial.group_dn);
  const [testLogin, setTestLogin] = useState("");
  const [test, setTest] = useState<DirectoryTest | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      await api.saveDirectorySettings({
        enabled,
        kind,
        url,
        start_tls: startTls,
        ca_pem: caPem,
        bind_dn: bindDn,
        ...(password ? { bind_password: password } : {}),
        user_base: base,
        user_filter: filter,
        group_dn: group,
      });
      setPassword("");
      setNotice({ kind: "ok", text: t("directory.saved") });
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

  async function runTest() {
    setBusy(true);
    setTest(null);
    try {
      setTest(await api.testDirectory(testLogin));
    } catch (err) {
      setTest({ ok: false, error: errorMessage(err), found: null });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="stack" onSubmit={(e) => void submit(e)}>
      <label className="check">
        <input
          type="checkbox"
          checked={enabled}
          onChange={(e) => setEnabled(e.target.checked)}
        />
        {t("directory.enabled")}
      </label>
      <div className="row">
        <label>
          {t("directory.kind")}
          <select
            value={kind}
            onChange={(e) => setKind(e.target.value as DirectoryKind)}
          >
            <option value="ad">{t("directory.kinds.ad")}</option>
            <option value="carbonio">{t("directory.kinds.carbonio")}</option>
          </select>
        </label>
        <label className="grow">
          {t("directory.url")}
          <input
            value={url}
            placeholder="ldaps://dc1.example.local"
            required={enabled}
            onChange={(e) => setUrl(e.target.value)}
          />
        </label>
        <label className="check align-end">
          <input
            type="checkbox"
            checked={startTls}
            onChange={(e) => setStartTls(e.target.checked)}
          />
          {t("directory.startTls")}
        </label>
      </div>
      <div className="row">
        <label className="grow">
          {t("directory.bindDn")}
          <input
            value={bindDn}
            placeholder="CN=svc-carborewind,OU=Services,DC=example,DC=local"
            onChange={(e) => setBindDn(e.target.value)}
          />
        </label>
        <label className="grow">
          {t("directory.bindPassword")}
          <input
            type="password"
            autoComplete="new-password"
            value={password}
            placeholder={
              initial.bind_password_set ? t("directory.passwordKept") : ""
            }
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
      </div>
      <div className="row">
        <label className="grow">
          {t("directory.base")}
          <input
            value={base}
            placeholder="OU=Utilisateurs,DC=example,DC=local"
            required={enabled}
            onChange={(e) => setBase(e.target.value)}
          />
        </label>
        <label className="grow">
          {t("directory.group")}
          <input
            value={group}
            placeholder="CN=CarboRewind-Admins,OU=Groupes,DC=example,DC=local"
            onChange={(e) => setGroup(e.target.value)}
          />
        </label>
      </div>
      <label>
        {t("directory.filter")}
        <input
          value={filter}
          placeholder={initial.default_filter}
          onChange={(e) => setFilter(e.target.value)}
        />
      </label>
      <p className="muted small">{t("directory.filterHelp")}</p>
      <label>
        {t("directory.ca")}
        <textarea
          rows={4}
          value={caPem}
          placeholder="-----BEGIN CERTIFICATE-----"
          onChange={(e) => setCaPem(e.target.value)}
        />
      </label>
      <p className="muted small">{t("directory.caHelp")}</p>
      {initial.environment_ldap && (
        <p className="muted small">{t("directory.environment")}</p>
      )}
      <NoticeBar notice={notice} />
      <div className="actions">
        <button type="submit" disabled={busy}>
          {t("directory.save")}
        </button>
      </div>
      <div className="row">
        <label className="grow">
          {t("directory.testLogin")}
          <input
            value={testLogin}
            placeholder={t("directory.searchPlaceholder")}
            onChange={(e) => setTestLogin(e.target.value)}
          />
        </label>
        <button
          type="button"
          className="secondary align-end"
          disabled={busy}
          onClick={() => void runTest()}
        >
          {t("directory.test")}
        </button>
      </div>
      <p className="muted small">{t("directory.testHelp")}</p>
      {test && (
        <p role="status" className={`alert ${test.ok ? "ok" : "error"}`}>
          {test.ok
            ? test.found
              ? t("directory.testFound", {
                  login: test.found.login ?? "—",
                  upn: test.found.upn ?? test.found.email ?? "—",
                  dn: test.found.dn ?? "",
                })
              : t("directory.testOk")
            : t("directory.testFailed", { error: test.error ?? "?" })}
        </p>
      )}
    </form>
  );
}

/** Settings → Security: Active Directory (or another LDAP) used to log in. */
export function DirectorySettingsSection() {
  const { t } = useTranslation();
  const [load, reload] = useLoad<DirectorySettings>(
    () => api.directorySettings(),
    [],
  );
  return (
    <section className="card stack" aria-labelledby="directory-title">
      <h2 id="directory-title">{t("directory.title")}</h2>
      <p className="muted">{t("directory.help")}</p>
      <LoadView load={load} reload={reload}>
        {(d) => <Form initial={d} onSaved={() => undefined} />}
      </LoadView>
    </section>
  );
}
