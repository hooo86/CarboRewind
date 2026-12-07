import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type {
  AccountListInfo,
  OrgTree,
  SignaturePreview,
  SignatureRun,
  SignatureTarget,
  SignatureTemplate,
  SignatureView,
} from "../api/types";
import { LoadView, errorMessage, useLoad } from "../components/common";
import { NoticeBar, type Notice } from "../components/notices";
import { parseAddresses } from "./ListsPage";

const marker = (key: string) => `{{${key}}}`;

/** Menu Signatures: one signature, filled per mailbox, set on many mailboxes at once. */
export function SignaturesPage() {
  const { t } = useTranslation();
  const [load, reload] = useLoad<SignatureView>(() => api.signatures(), []);
  return (
    <>
      <h1>{t("signatures.title")}</h1>
      <p className="muted">{t("signatures.intro")}</p>
      <LoadView load={load} reload={reload}>
        {(view) => <Editor view={view} reload={reload} />}
      </LoadView>
    </>
  );
}

function Editor({ view, reload }: { view: SignatureView; reload: () => void }) {
  const { t, i18n } = useTranslation();
  const [tpl, setTpl] = useState<SignatureTemplate>(view.template);
  const [saved, setSaved] = useState(true);
  const [target, setTarget] = useState<SignatureTarget>({ mode: "all" });
  const [pasted, setPasted] = useState("");
  const [sampleEmail, setSampleEmail] = useState("");
  const [preview, setPreview] = useState<SignaturePreview | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);
  const area = useRef<HTMLTextAreaElement>(null);
  const [lists] = useLoad<AccountListInfo[]>(() => api.lists(), []);
  const [tree] = useLoad<OrgTree>(() => api.orgUnits(), []);

  const change = (patch: Partial<SignatureTemplate>) => {
    setTpl((old) => ({ ...old, ...patch }));
    setSaved(false);
    setPreview(null);
  };
  const retarget = (patch: Partial<SignatureTarget>) => {
    setTarget((old) => ({ ...old, ...patch }));
    setPreview(null);
  };
  const fullTarget = (): SignatureTarget =>
    target.mode === "emails"
      ? { mode: "emails", emails: parseAddresses(pasted) }
      : target;

  const insert = (text: string) => {
    const el = area.current;
    const start = el?.selectionStart ?? tpl.html.length;
    const end = el?.selectionEnd ?? start;
    change({ html: tpl.html.slice(0, start) + text + tpl.html.slice(end) });
    requestAnimationFrame(() => {
      el?.focus();
      el?.setSelectionRange(start + text.length, start + text.length);
    });
  };

  const fail = (err: unknown) =>
    setNotice({
      kind: "error",
      text: t("error", { message: errorMessage(err) }),
    });

  const save = async (): Promise<boolean> => {
    try {
      const out = await api.saveSignatureTemplate(tpl);
      setTpl(out);
      setSaved(true);
      setNotice({
        kind: out.removed?.length ? "error" : "ok",
        text: out.removed?.length
          ? t("signatures.cleaned", { list: out.removed.join(", ") })
          : t("signatures.saved"),
      });
      return true;
    } catch (err) {
      fail(err);
      return false;
    }
  };

  const showPreview = () => {
    setNotice(null);
    setBusy(true);
    api
      .previewSignature(tpl, fullTarget(), sampleEmail.trim())
      .then(setPreview)
      .catch(fail)
      .finally(() => setBusy(false));
  };

  const apply = async (op: "set" | "remove") => {
    if (!preview) return;
    const question =
      op === "set"
        ? t("signatures.confirmSet", { count: preview.count, name: tpl.name })
        : t("signatures.confirmRemove", {
            count: preview.count,
            name: tpl.name,
          });
    if (!window.confirm(question)) return;
    setBusy(true);
    try {
      if (!saved && !(await save())) return;
      const out = await api.applySignature(fullTarget(), op, preview.count);
      setNotice({
        kind: out.too_long ? "error" : "ok",
        text:
          t("signatures.queued", { count: out.queued }) +
          (out.too_long
            ? ` ${t("signatures.queuedTooLong", { count: out.too_long })}`
            : ""),
      });
      setPreview(null);
      reload();
    } catch (err) {
      fail(err);
    } finally {
      setBusy(false);
    }
  };

  const fieldLabel = (key: string, label: string) =>
    i18n.exists(`signatures.field.${key}`)
      ? t(`signatures.field.${key}`)
      : label;

  return (
    <div className="stack">
      <NoticeBar notice={notice} />
      {view.last && <LastRun run={view.last} reload={reload} />}

      <section className="card stack" aria-labelledby="sig-template">
        <h2 id="sig-template">{t("signatures.template")}</h2>
        <label>
          {t("signatures.name")}
          <input
            value={tpl.name}
            maxLength={100}
            onChange={(e) => change({ name: e.target.value })}
          />
        </label>
        <div className="stack" role="group" aria-label={t("signatures.fields")}>
          <span className="small">{t("signatures.fieldsHelp")}</span>
          <div className="row" style={{ flexWrap: "wrap" }}>
            {view.fields.map((f) => (
              <button
                key={f.key}
                type="button"
                className="secondary small"
                title={marker(f.key)}
                onClick={() => insert(marker(f.key))}
              >
                {fieldLabel(f.key, f.label)}
              </button>
            ))}
          </div>
          <p className="muted small">
            {t("signatures.sectionHelp")}{" "}
            <code>{`{{#phone}}Tél. : {{phone}}<br>{{/phone}}`}</code>
          </p>
        </div>
        <label>
          {t("signatures.html")}
          <textarea
            ref={area}
            rows={12}
            className="mono"
            spellCheck={false}
            value={tpl.html}
            onChange={(e) => change({ html: e.target.value })}
          />
        </label>
        <p className="muted small">{t("signatures.logoHelp")}</p>
        <fieldset className="stack">
          <legend>{t("signatures.options")}</legend>
          <label className="inline">
            <input
              type="checkbox"
              checked={tpl.set_new}
              onChange={(e) => change({ set_new: e.target.checked })}
            />
            {t("signatures.setNew")}
          </label>
          <label className="inline">
            <input
              type="checkbox"
              checked={tpl.set_reply}
              onChange={(e) => change({ set_reply: e.target.checked })}
            />
            {t("signatures.setReply")}
          </label>
          <label className="inline">
            <input
              type="checkbox"
              checked={tpl.keep_personal}
              onChange={(e) => change({ keep_personal: e.target.checked })}
            />
            {t("signatures.keepPersonal")}
          </label>
          <label className="inline">
            {t("signatures.maxLength")}
            <input
              type="number"
              min={100}
              max={1000000}
              style={{ width: "8rem" }}
              value={tpl.max_length}
              onChange={(e) =>
                change({ max_length: Number(e.target.value) || 10240 })
              }
            />
          </label>
        </fieldset>
        <div className="row">
          <button
            type="button"
            disabled={saved || busy || !tpl.name.trim()}
            onClick={() => {
              setNotice(null);
              void save();
            }}
          >
            {t("signatures.save")}
          </button>
          {!saved && (
            <span className="muted small">{t("signatures.unsaved")}</span>
          )}
        </div>
      </section>

      <section className="card stack" aria-labelledby="sig-target">
        <h2 id="sig-target">{t("signatures.target")}</h2>
        <fieldset className="stack">
          <legend className="sr-only">{t("signatures.target")}</legend>
          {(["all", "list", "org", "emails"] as const).map((mode) => (
            <label key={mode} className="inline">
              <input
                type="radio"
                name="sig-mode"
                checked={target.mode === mode}
                onChange={() => retarget({ mode })}
              />
              {t(`signatures.mode.${mode}`)}
            </label>
          ))}
        </fieldset>
        {target.mode === "list" && (
          <label>
            {t("signatures.list")}
            <select
              value={target.list_id ?? ""}
              onChange={(e) => retarget({ list_id: e.target.value || null })}
            >
              <option value="">—</option>
              {(lists.state === "ready" ? lists.data : []).map((l) => (
                <option key={l.id} value={l.id}>
                  {l.name} ({l.count})
                </option>
              ))}
            </select>
          </label>
        )}
        {target.mode === "org" && (
          <label>
            {t("signatures.org")}
            <select
              value={target.org_id ?? ""}
              onChange={(e) => retarget({ org_id: e.target.value || null })}
            >
              <option value="">—</option>
              {(tree.state === "ready" ? tree.data.units : []).map((u) => (
                <option key={u.id} value={u.id}>
                  {[...u.path, u.name].join(" / ")}
                </option>
              ))}
            </select>
          </label>
        )}
        {target.mode === "emails" && (
          <label>
            {t("signatures.emails")}
            <textarea
              rows={4}
              value={pasted}
              onChange={(e) => {
                setPasted(e.target.value);
                setPreview(null);
              }}
            />
          </label>
        )}
        <label>
          {t("signatures.sampleEmail")}
          <input
            type="email"
            value={sampleEmail}
            placeholder="prenom.nom@lnhc.dz"
            onChange={(e) => {
              setSampleEmail(e.target.value);
              setPreview(null);
            }}
          />
        </label>
        <div className="row">
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={showPreview}
          >
            {t("signatures.preview")}
          </button>
        </div>
        {preview && (
          <PreviewView
            preview={preview}
            maxLength={tpl.max_length}
            busy={busy}
            onApply={() => void apply("set")}
            onRemove={() => void apply("remove")}
          />
        )}
      </section>
    </div>
  );
}

function PreviewView({
  preview,
  maxLength,
  busy,
  onApply,
  onRemove,
}: {
  preview: SignaturePreview;
  maxLength: number;
  busy: boolean;
  onApply: () => void;
  onRemove: () => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="stack" role="region" aria-label={t("signatures.preview")}>
      <p>
        <strong>{t("signatures.count", { count: preview.count })}</strong>
      </p>
      {preview.removed.length > 0 && (
        <p className="alert error">
          {t("signatures.cleaned", { list: preview.removed.join(", ") })}
        </p>
      )}
      {preview.unknown.length > 0 && (
        <p className="alert error">
          {t("signatures.unknown", {
            count: preview.unknown.length,
            list: preview.unknown.slice(0, 10).join(", "),
          })}
        </p>
      )}
      {preview.too_long.length > 0 && (
        <p className="alert error">
          {t("signatures.tooLong", {
            count: preview.too_long.length,
            max: maxLength,
            list: preview.too_long.slice(0, 10).join(", "),
          })}
        </p>
      )}
      {preview.samples.map((s) => (
        <div key={s.email} className="card stack">
          <p className="small">
            <strong>{s.email}</strong> ·{" "}
            {t("signatures.length", { count: s.length })}
          </p>
          <iframe
            title={t("signatures.sampleOf", { email: s.email })}
            sandbox=""
            srcDoc={s.html}
            style={{
              width: "100%",
              minHeight: "8rem",
              border: "1px solid var(--border)",
              background: "#ffffff",
              borderRadius: "6px",
            }}
          />
          <details>
            <summary className="small">{t("signatures.textVersion")}</summary>
            <pre className="small">{s.text}</pre>
          </details>
        </div>
      ))}
      <div className="row">
        <button
          type="button"
          disabled={busy || preview.count === 0}
          onClick={onApply}
        >
          {t("signatures.apply", { count: preview.count })}
        </button>
        <button
          type="button"
          className="secondary"
          disabled={busy || preview.count === 0}
          onClick={onRemove}
        >
          {t("signatures.remove", { count: preview.count })}
        </button>
      </div>
    </div>
  );
}

function LastRun({ run, reload }: { run: SignatureRun; reload: () => void }) {
  const { t } = useTranslation();
  // Follow the run while the agent works through it.
  useEffect(() => {
    if (run.pending === 0) return;
    const timer = window.setInterval(reload, 15000);
    return () => window.clearInterval(timer);
  }, [run.pending, reload]);
  return (
    <section className="card stack" aria-labelledby="sig-last">
      <h2 id="sig-last">{t("signatures.last")}</h2>
      <p className="small">
        {t(run.op === "set" ? "signatures.lastSet" : "signatures.lastRemove", {
          name: run.name,
          date: new Date(run.at).toLocaleString(),
          by: run.by ?? "?",
        })}
      </p>
      <div className="table-wrap">
        <table aria-label={t("signatures.last")}>
          <thead>
            <tr>
              <th className="num">{t("signatures.total")}</th>
              <th className="num">{t("signatures.pending")}</th>
              <th className="num">{t("signatures.done")}</th>
              <th className="num">{t("signatures.kept")}</th>
              <th className="num">{t("signatures.failed")}</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td className="num">{run.total}</td>
              <td className="num">{run.pending}</td>
              <td className="num">{run.done}</td>
              <td className="num">{run.kept}</td>
              <td className="num">{run.failed}</td>
            </tr>
          </tbody>
        </table>
      </div>
      {run.kept > 0 && (
        <p className="muted small">{t("signatures.keptHelp")}</p>
      )}
      {run.pending > 0 && (
        <p className="muted small">{t("signatures.pendingHelp")}</p>
      )}
      {run.errors.length > 0 && (
        <details>
          <summary>{t("signatures.errors", { count: run.failed })}</summary>
          <ul className="small">
            {run.errors.map((e) => (
              <li key={e.email}>
                <strong>{e.email}</strong> : {e.error}
              </li>
            ))}
          </ul>
        </details>
      )}
      <div className="row">
        <button type="button" className="secondary small" onClick={reload}>
          {t("signatures.refresh")}
        </button>
      </div>
    </section>
  );
}
