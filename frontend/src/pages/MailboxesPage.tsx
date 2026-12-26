import { useId, useMemo, useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type {
  Mailbox,
  MailboxInput,
  MailboxOptions,
  MailboxRequest,
  MailboxUpdate,
  Page,
} from "../api/types";
import { LoadView, errorMessage, useLoad } from "../components/common";
import { FormTabs, type FormTab } from "../components/FormTabs";
import { Icon } from "../components/Icon";
import { IconButton } from "../components/IconButton";
import { NoticeBar, type Notice } from "../components/notices";
import { PasswordForm, generatePassword } from "../components/PasswordForm";
import { QuotaForm } from "../components/QuotaForm";
import { formatBytes, formatDate, formatRelative } from "../utils/format";
import { RowMenu } from "../components/RowMenu";

const GB = 1024 ** 3;
const PAGE = 50;

/** « Nadia Ben Ali » → « nadia.benali »: no accents, letters and digits only. */
export function suggestLocalPart(first: string, last: string): string {
  const clean = (s: string) =>
    s
      .normalize("NFD")
      .replace(/[̀-ͯ]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]/g, "");
  return [clean(first), clean(last)].filter(Boolean).join(".");
}

/** Structures in tree order, each with its depth (for the indented options). */
function ordered(units: MailboxOptions["units"]) {
  const ids = new Set(units.map((u) => u.id));
  const children = new Map<string | null, MailboxOptions["units"]>();
  for (const u of units) {
    const parent = u.parent_id && ids.has(u.parent_id) ? u.parent_id : null;
    children.set(parent, [...(children.get(parent) ?? []), u]);
  }
  const out: { id: string; name: string; depth: number }[] = [];
  const walk = (parent: string | null, depth: number) => {
    for (const u of children.get(parent) ?? []) {
      out.push({ id: u.id, name: u.name, depth });
      walk(u.id, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}

function UnitOptions({ options }: { options: MailboxOptions }) {
  return (
    <>
      {ordered(options.units).map((u) => (
        <option key={u.id} value={u.id}>
          {"  ".repeat(u.depth) + u.name}
        </option>
      ))}
    </>
  );
}

const EMPTY = {
  local_part: "",
  first_name: "",
  last_name: "",
  display_name: "",
  title: "",
  company: "",
  department: "",
  employee_number: "",
  phone: "",
  mobile: "",
  street: "",
  postal_code: "",
  city: "",
  state: "",
  country: "",
  description: "",
  notes: "",
};
type TextField = keyof typeof EMPTY;

/** New mailbox: every field Carbonio keeps, grouped as on a personnel form. */
function CreateForm({
  options,
  onDone,
  onCancel,
}: {
  options: MailboxOptions;
  onDone: (text: string) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [text, setText] = useState(EMPTY);
  const [localEdited, setLocalEdited] = useState(false);
  const [domainId, setDomainId] = useState(options.domains[0]?.id ?? "");
  const [unitId, setUnitId] = useState(
    options.everything ? "" : (ordered(options.units)[0]?.id ?? ""),
  );
  const [password, setPassword] = useState("");
  const [shown, setShown] = useState(false);
  const [mustChange, setMustChange] = useState(true);
  const usual = options.usual_quota_bytes;
  const [quotaGb, setQuotaGb] = useState(
    usual ? String(Math.round((usual / GB) * 100) / 100) : "",
  );
  const [cos, setCos] = useState("");
  const [locale, setLocale] = useState("fr");
  const [hideInGal, setHideInGal] = useState(false);
  const [policyId, setPolicyId] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);

  const domain = options.domains.find((d) => d.id === domainId);
  const set = (field: TextField, value: string) =>
    setText((old) => {
      const next = { ...old, [field]: value };
      if (!localEdited && (field === "first_name" || field === "last_name")) {
        next.local_part = suggestLocalPart(next.first_name, next.last_name);
      }
      return next;
    });
  const field = (
    name: TextField,
    opts: {
      required?: boolean;
      span?: boolean;
      max?: number;
      type?: string;
    } = {},
  ) => (
    <label className={opts.span ? "span-2" : undefined}>
      {t(`mailboxes.field.${name}`)}
      {opts.required ? " *" : ""}
      <input
        type={opts.type ?? "text"}
        value={text[name]}
        required={opts.required}
        maxLength={opts.max ?? 256}
        onChange={(e) => set(name, e.target.value)}
      />
    </label>
  );
  const quota = Number(quotaGb.replace(",", "."));
  const localOk = /^[a-z0-9](?:[a-z0-9._-]{0,62}[a-z0-9])?$/.test(
    text.local_part,
  );
  // What is missing, tab by tab (the first one is shown when "Create" is pressed).
  const problems: Record<string, string | null> = {
    identity:
      !text.first_name.trim() || !text.last_name.trim()
        ? t("mailboxes.missing.identity")
        : null,
    address:
      !localOk || text.local_part.includes("..") || !domainId
        ? t("mailboxes.missing.address")
        : null,
    attachment:
      !options.everything && !unitId ? t("mailboxes.missing.attachment") : null,
    box:
      password.length < 8 || (quotaGb.trim() !== "" && !(quota > 0))
        ? t("mailboxes.missing.box")
        : null,
  };
  const [tab, setTab] = useState(0);
  const [tried, setTried] = useState(false);
  const hintId = useId();
  const address = `${text.local_part || "…"}@${domain?.name ?? "…"}`;

  function reset() {
    setText(EMPTY);
    setLocalEdited(false);
    setPassword("");
    setShown(false);
    setMustChange(true);
    setPolicyId("");
    setHideInGal(false);
    setTried(false);
    setNotice(null);
    setTab(0);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const firstBad = tabs.findIndex((x) => problems[x.key]);
    if (firstBad >= 0) {
      setTried(true);
      setTab(firstBad);
      setNotice({
        kind: "error",
        text: problems[tabs[firstBad]?.key ?? ""] ?? "",
      });
      return;
    }
    setBusy(true);
    setNotice(null);
    const body: MailboxInput = {
      local_part: text.local_part,
      domain_id: domainId,
      org_unit_id: unitId || null,
      password,
      must_change: mustChange,
      first_name: text.first_name.trim(),
      last_name: text.last_name.trim(),
      cos: cos || null,
      quota_bytes: quotaGb.trim() ? Math.round(quota * GB) : null,
      locale: locale || null,
      hide_in_gal: hideInGal,
      archive_policy_id: policyId || null,
    };
    for (const key of Object.keys(EMPTY) as TextField[]) {
      if (key === "local_part" || key === "first_name" || key === "last_name")
        continue;
      body[key] = text[key].trim() || null;
    }
    try {
      const r = await api.createMailbox(body);
      setPassword("");
      onDone(t("mailboxes.created", { email: r.email }));
    } catch (err) {
      setNotice({
        kind: "error",
        text: t("error", { message: errorMessage(err) }),
      });
    } finally {
      setBusy(false);
    }
  }

  const sections: FormTab[] = [
    {
      key: "identity",
      label: t("mailboxes.identity"),
      icon: "user",
      required: true,
      content: (
        <>
          {field("first_name", { required: true, max: 128 })}
          {field("last_name", { required: true, max: 128 })}
          <div className="field span-2">
            <label>
              {t("mailboxes.field.display_name")}
              <input
                value={text.display_name}
                maxLength={256}
                placeholder={`${text.first_name} ${text.last_name}`.trim()}
                aria-describedby={`${hintId}-display`}
                onChange={(e) => set("display_name", e.target.value)}
              />
            </label>
            <span className="hint" id={`${hintId}-display`}>
              {t("mailboxes.displayHint")}
            </span>
          </div>
          {field("title")}
          {field("employee_number", { max: 64 })}
        </>
      ),
    },
    {
      key: "address",
      label: t("mailboxes.address"),
      icon: "alternate_email",
      required: true,
      content: (
        <>
          <div className="field">
            <label>
              {t("mailboxes.field.local_part")} *
              <input
                value={text.local_part}
                required
                maxLength={64}
                autoCapitalize="none"
                spellCheck={false}
                aria-describedby={`${hintId}-local`}
                onChange={(e) => {
                  setLocalEdited(true);
                  set("local_part", e.target.value.trim().toLowerCase());
                }}
              />
            </label>
            <span className="hint" id={`${hintId}-local`}>
              {t("mailboxes.localHint")}
            </span>
          </div>
          <label>
            {t("mailboxes.domain")} *
            <select
              value={domainId}
              required
              onChange={(e) => setDomainId(e.target.value)}
            >
              {options.domains.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </label>
          <div className="span-2 address-preview" aria-live="polite">
            {text.local_part && !localOk ? (
              <span className="warn-text">{t("mailboxes.localInvalid")}</span>
            ) : (
              <>
                <Icon name="alternate_email" size={18} />
                <span>{t("mailboxes.willBe")}</span>
                <code>{address}</code>
                <IconButton
                  icon="content_copy"
                  label={t("mailboxes.copy")}
                  title={t("mailboxes.copyAddress")}
                  disabled={!text.local_part}
                  onClick={() =>
                    void navigator.clipboard?.writeText(address).catch(() => {})
                  }
                />
              </>
            )}
          </div>
        </>
      ),
    },
    {
      key: "attachment",
      label: t("mailboxes.attachment"),
      icon: "corporate_fare",
      required: !options.everything,
      content: (
        <>
          <label className="span-2">
            {t("mailboxes.structure")}
            {options.everything ? "" : " *"}
            <select
              value={unitId}
              required={!options.everything}
              onChange={(e) => setUnitId(e.target.value)}
            >
              {options.everything && (
                <option value="">{t("mailboxes.noStructure")}</option>
              )}
              <UnitOptions options={options} />
            </select>
          </label>
          {field("department")}
          {field("company")}
        </>
      ),
    },
    {
      key: "contact",
      label: t("mailboxes.contact"),
      icon: "contact_phone",
      content: (
        <>
          {field("phone", { max: 64, type: "tel" })}
          {field("mobile", { max: 64, type: "tel" })}
          {field("street", { span: true })}
          {field("postal_code", { max: 32 })}
          {field("city", { max: 128 })}
          {field("state", { max: 128 })}
          {field("country", { max: 128 })}
        </>
      ),
    },
    {
      key: "box",
      label: t("mailboxes.box"),
      icon: "lock",
      required: true,
      content: (
        <>
          <label>
            {t("password.new")} *
            <input
              type={shown ? "text" : "password"}
              value={password}
              minLength={8}
              maxLength={128}
              required
              autoComplete="new-password"
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <div className="actions align-end">
            <button
              type="button"
              className="secondary small"
              onClick={() => {
                setPassword(generatePassword());
                setShown(true);
              }}
            >
              {t("password.generate")}
            </button>
            <label className="inline">
              <input
                type="checkbox"
                checked={shown}
                onChange={(e) => setShown(e.target.checked)}
              />
              {t("password.show")}
            </label>
          </div>
          <label className="inline span-2">
            <input
              type="checkbox"
              checked={mustChange}
              onChange={(e) => setMustChange(e.target.checked)}
            />
            {t("password.mustChange")}
          </label>
          <label>
            {t("mailboxes.quotaGb")}
            <input
              type="number"
              min={0.01}
              step="any"
              inputMode="decimal"
              value={quotaGb}
              placeholder={t("mailboxes.quotaCos")}
              onChange={(e) => setQuotaGb(e.target.value)}
            />
          </label>
          <label>
            {t("mailboxes.cos")}
            <select value={cos} onChange={(e) => setCos(e.target.value)}>
              <option value="">{t("mailboxes.cosDefault")}</option>
              {options.cos.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>
        </>
      ),
    },
    {
      key: "options",
      label: t("mailboxes.more"),
      icon: "tune",
      content: (
        <>
          <label>
            {t("mailboxes.locale")}
            <select value={locale} onChange={(e) => setLocale(e.target.value)}>
              <option value="">{t("mailboxes.localeDefault")}</option>
              {options.locales.map((l) => (
                <option key={l} value={l}>
                  {t(`mailboxes.locales.${l}`)}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("mailboxes.archivePolicy")}
            <select
              value={policyId}
              onChange={(e) => setPolicyId(e.target.value)}
            >
              <option value="">{t("mailboxes.noArchive")}</option>
              {options.policies.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          <label className="inline span-2">
            <input
              type="checkbox"
              checked={hideInGal}
              onChange={(e) => setHideInGal(e.target.checked)}
            />
            {t("mailboxes.hideInGal")}
          </label>
          {field("description", { span: true, max: 1000 })}
          <label className="span-2">
            {t("mailboxes.field.notes")}
            <textarea
              rows={2}
              maxLength={1000}
              value={text.notes}
              onChange={(e) => set("notes", e.target.value)}
            />
          </label>
        </>
      ),
    },
  ];
  const tabs = sections.map((x) => ({
    ...x,
    invalid: tried && !!problems[x.key],
  }));

  return (
    <form
      className="card tabbed-form"
      aria-label={t("mailboxes.newTitle")}
      noValidate
      onSubmit={(e) => void submit(e)}
    >
      <header className="tabbed-form-head">
        <div>
          <h2>{t("mailboxes.newTitle")}</h2>
          <p className="muted small">{t("mailboxes.newHelp")}</p>
        </div>
        <div className="address-chip">
          <Icon name="mail" size={16} />
          <span className="muted small">{t("mailboxes.willBe")}</span>
          <code>{address}</code>
        </div>
      </header>
      <NoticeBar notice={notice} />
      <FormTabs
        tabs={tabs}
        active={tab}
        onChange={setTab}
        label={t("mailboxes.newTitle")}
        footer={
          <>
            <button type="button" className="secondary" onClick={onCancel}>
              {t("cancel")}
            </button>
            <button type="button" className="secondary" onClick={reset}>
              {t("mailboxes.reset")}
            </button>
            <button type="submit" disabled={busy}>
              <Icon name="add_circle" size={18} />
              {t("mailboxes.create")}
            </button>
          </>
        }
      />
    </form>
  );
}

const PROFILE_FIELDS = [
  "title",
  "employee_number",
  "department",
  "company",
  "phone",
  "mobile",
  "street",
  "postal_code",
  "city",
  "state",
  "country",
  "description",
  "notes",
] as const;

/** Edit a mailbox: prefilled, only what changed is sent (the agent applies it). */
function EditForm({
  mailbox,
  options,
  onDone,
  onCancel,
}: {
  mailbox: Mailbox;
  options: MailboxOptions;
  onDone: (text: string) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const initial = useMemo(() => {
    const out: Record<TextField, string> = { ...EMPTY };
    out.first_name = mailbox.first_name ?? "";
    out.last_name = mailbox.last_name ?? "";
    out.display_name = mailbox.display_name ?? "";
    for (const f of PROFILE_FIELDS) out[f] = mailbox.profile?.[f] ?? "";
    return out;
  }, [mailbox]);
  const [text, setText] = useState(initial);
  const [unitId, setUnitId] = useState(mailbox.org_unit_id ?? "");
  const [cos, setCos] = useState(mailbox.cos ?? "");
  const [locale, setLocale] = useState("");
  const [hide, setHide] = useState<"" | "yes" | "no">("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  const cosList = useMemo(
    () =>
      mailbox.cos && !options.cos.includes(mailbox.cos)
        ? [mailbox.cos, ...options.cos]
        : options.cos,
    [mailbox.cos, options.cos],
  );

  const changes: MailboxUpdate = {};
  const texts = changes as Record<string, string | null>;
  for (const key of Object.keys(EMPTY) as TextField[]) {
    if (key === "local_part") continue;
    if (text[key].trim() !== initial[key].trim())
      texts[key] = text[key].trim() || null;
  }
  if (unitId !== (mailbox.org_unit_id ?? ""))
    changes.org_unit_id = unitId || null;
  if (cos !== (mailbox.cos ?? "")) changes.cos = cos || null;
  if (locale) changes.locale = locale;
  if (hide) changes.hide_in_gal = hide === "yes";
  const valid =
    !!text.first_name.trim() &&
    !!text.last_name.trim() &&
    (options.everything || !!unitId) &&
    Object.keys(changes).length > 0;

  const field = (
    name: TextField,
    opts: { span?: boolean; max?: number } = {},
  ) => (
    <label className={opts.span ? "span-2" : undefined}>
      {t(`mailboxes.field.${name}`)}
      {name === "first_name" || name === "last_name" ? " *" : ""}
      <input
        value={text[name]}
        maxLength={opts.max ?? 256}
        onChange={(e) => setText({ ...text, [name]: e.target.value })}
      />
    </label>
  );

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!valid) return;
    setBusy(true);
    setNotice(null);
    try {
      await api.updateMailbox(mailbox.id, changes);
      onDone(t("mailboxes.modified", { email: mailbox.email }));
    } catch (err) {
      setNotice({
        kind: "error",
        text: t("error", { message: errorMessage(err) }),
      });
    } finally {
      setBusy(false);
    }
  }

  const [tab, setTab] = useState(0);
  const changed = Object.keys(changes).length;
  const tabs: FormTab[] = [
    {
      key: "identity",
      label: t("mailboxes.identity"),
      icon: "user",
      required: true,
      invalid: !text.first_name.trim() || !text.last_name.trim(),
      content: (
        <>
          {field("first_name", { max: 128 })}
          {field("last_name", { max: 128 })}
          {field("display_name", { span: true })}
          {field("title")}
          {field("employee_number", { max: 64 })}
        </>
      ),
    },
    {
      key: "attachment",
      label: t("mailboxes.attachment"),
      icon: "corporate_fare",
      required: !options.everything,
      invalid: !options.everything && !unitId,
      content: (
        <>
          <label className="span-2">
            {t("mailboxes.structure")}
            {options.everything ? "" : " *"}
            <select value={unitId} onChange={(e) => setUnitId(e.target.value)}>
              <option value="">{t("mailboxes.noStructure")}</option>
              <UnitOptions options={options} />
            </select>
          </label>
          {field("department")}
          {field("company")}
        </>
      ),
    },
    {
      key: "contact",
      label: t("mailboxes.contact"),
      icon: "contact_phone",
      content: (
        <>
          {field("phone", { max: 64 })}
          {field("mobile", { max: 64 })}
          {field("street", { span: true })}
          {field("postal_code", { max: 32 })}
          {field("city", { max: 128 })}
          {field("state", { max: 128 })}
          {field("country", { max: 128 })}
        </>
      ),
    },
    {
      key: "options",
      label: t("mailboxes.more"),
      icon: "tune",
      content: (
        <>
          <label>
            {t("mailboxes.cos")}
            <select value={cos} onChange={(e) => setCos(e.target.value)}>
              <option value="">{t("mailboxes.cosDefault")}</option>
              {cosList.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("mailboxes.locale")}
            <select value={locale} onChange={(e) => setLocale(e.target.value)}>
              <option value="">{t("mailboxes.unchanged")}</option>
              {options.locales.map((l) => (
                <option key={l} value={l}>
                  {t(`mailboxes.locales.${l}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="span-2">
            {t("mailboxes.hideInGal")}
            <select
              value={hide}
              onChange={(e) => setHide(e.target.value as "" | "yes" | "no")}
            >
              <option value="">{t("mailboxes.unchanged")}</option>
              <option value="yes">{t("mailboxes.yes")}</option>
              <option value="no">{t("mailboxes.no")}</option>
            </select>
          </label>
          {field("description", { span: true, max: 1000 })}
          <label className="span-2">
            {t("mailboxes.field.notes")}
            <textarea
              rows={2}
              maxLength={1000}
              value={text.notes}
              onChange={(e) => setText({ ...text, notes: e.target.value })}
            />
          </label>
        </>
      ),
    },
  ];

  return (
    <form
      className="card tabbed-form"
      aria-label={t("mailboxes.editTitle", { email: mailbox.email })}
      onSubmit={(e) => void submit(e)}
    >
      <header className="tabbed-form-head">
        <div>
          <h2>{t("mailboxes.editTitle", { email: mailbox.email })}</h2>
          <p className="muted small">{t("mailboxes.editHelp")}</p>
        </div>
        <div className="address-chip">
          <Icon name="edit" size={16} />
          <span className="muted small">
            {t("mailboxes.changes", { count: changed })}
          </span>
        </div>
      </header>
      <NoticeBar notice={notice} />
      <FormTabs
        tabs={tabs}
        active={tab}
        onChange={setTab}
        label={t("mailboxes.editTitle", { email: mailbox.email })}
        footer={
          <>
            <button type="button" className="secondary" onClick={onCancel}>
              {t("cancel")}
            </button>
            <button
              type="button"
              className="secondary"
              disabled={!changed}
              onClick={() => {
                setText(initial);
                setUnitId(mailbox.org_unit_id ?? "");
                setCos(mailbox.cos ?? "");
                setLocale("");
                setHide("");
              }}
            >
              {t("mailboxes.reset")}
            </button>
            <button type="submit" disabled={busy || !valid}>
              {t("mailboxes.save")}
            </button>
          </>
        }
      />
    </form>
  );
}

/** « Modifier » of the Comptes page and the account page: form loaded here. */
export function EditMailbox({
  accountId,
  onDone,
  onCancel,
}: {
  accountId: string;
  onDone: (text: string) => void;
  onCancel: () => void;
}) {
  const [options] = useLoad<MailboxOptions>(() => api.mailboxOptions(), []);
  const [mailbox] = useLoad<Mailbox>(() => api.mailbox(accountId), [accountId]);
  return (
    <LoadView load={options}>
      {(opts) => (
        <LoadView load={mailbox}>
          {(m) => (
            <EditForm
              mailbox={m}
              options={opts}
              onDone={onDone}
              onCancel={onCancel}
            />
          )}
        </LoadView>
      )}
    </LoadView>
  );
}

/** In or out of each archive policy (the policies themselves are the administrators'). */
function ArchivingPanel({
  mailbox,
  options,
  onChanged,
}: {
  mailbox: Mailbox;
  options: MailboxOptions;
  onChanged: (text: string) => void;
}) {
  const { t } = useTranslation();
  const [inside, setInside] = useState(new Set(mailbox.archive_policies));
  const [notice, setNotice] = useState<Notice>(null);
  if (options.policies.length === 0)
    return <p className="muted">{t("mailboxes.noPolicy")}</p>;
  const toggle = async (policyId: string, include: boolean) => {
    setNotice(null);
    try {
      const r = await api.mailboxArchiving(mailbox.id, policyId, include);
      setInside(new Set(r.archive_policies));
      onChanged(
        t(include ? "mailboxes.archiveIn" : "mailboxes.archiveOut", {
          email: mailbox.email,
        }),
      );
    } catch (err) {
      setNotice({
        kind: "error",
        text: t("error", { message: errorMessage(err) }),
      });
    }
  };
  return (
    <div className="stack">
      <p className="muted small">
        {t("mailboxes.archiveHelp", {
          count: mailbox.archived_messages,
          size: formatBytes(mailbox.archived_bytes),
        })}
      </p>
      {options.policies.map((p) => (
        <label key={p.id} className="inline">
          <input
            type="checkbox"
            checked={inside.has(p.id)}
            onChange={(e) => void toggle(p.id, e.target.checked)}
          />
          <span>
            {p.name}{" "}
            <span className="muted small">
              {t("mailboxes.policyDesc", {
                days: p.older_than_days,
                mode: t(`mailboxes.mode.${p.mode}`),
              })}
              {!p.enabled && ` — ${t("mailboxes.policyOff")}`}
            </span>
          </span>
        </label>
      ))}
      <NoticeBar notice={notice} />
    </div>
  );
}

function QuotaCell({ m }: { m: Mailbox }) {
  const { t } = useTranslation();
  const used = m.used_bytes ?? 0;
  if (!m.quota_bytes)
    return (
      <>
        {formatBytes(used)} / {t("quota.unlimited")}
      </>
    );
  const pct = Math.min(100, Math.round((used / m.quota_bytes) * 100));
  return (
    <span className={pct >= 90 ? "warn-text" : undefined}>
      {formatBytes(used)} / {formatBytes(m.quota_bytes)} ({pct} %)
    </span>
  );
}

function StateCell({ m }: { m: Mailbox }) {
  const { t } = useTranslation();
  if (m.creating)
    return <span className="badge warn">{t("mailboxes.creating")}</span>;
  return (
    <>
      <span className={`badge ${m.status === "active" ? "ok" : "warn"}`}>
        {t(`mailboxes.status.${m.status}`)}
      </span>
      {m.pending.map((p) => (
        <span key={p.action + p.created_at} className="badge">
          {t(`mailboxes.pending.${p.action}`, p.action)}
        </span>
      ))}
    </>
  );
}

function Requests({ requests }: { requests: MailboxRequest[] }) {
  const { t } = useTranslation();
  if (requests.length === 0)
    return <p className="muted">{t("mailboxes.noRequest")}</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>{t("mailboxes.when")}</th>
            <th>{t("mailboxes.what")}</th>
            <th>{t("mailboxes.mailbox")}</th>
            <th>{t("mailboxes.by")}</th>
            <th>{t("mailboxes.outcome")}</th>
          </tr>
        </thead>
        <tbody>
          {requests.map((r) => (
            <tr key={r.id}>
              <td title={formatDate(r.created_at)}>
                {formatRelative(r.created_at)}
              </td>
              <td>
                {t(`mailboxes.request.${r.action}`)}
                {r.action === "quota" && r.value !== null && (
                  <>
                    {" "}
                    ({r.value ? formatBytes(r.value) : t("quota.unlimited")})
                  </>
                )}
              </td>
              <td>{r.email}</td>
              <td>{r.created_by ?? "—"}</td>
              <td className="wrap">
                <span
                  className={`badge ${
                    r.status === "done"
                      ? "ok"
                      : r.status === "failed"
                        ? "error"
                        : "warn"
                  }`}
                >
                  {t(`mailboxes.requestStatus.${r.status}`)}
                </span>{" "}
                {r.error && <span className="muted small">{r.error}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type PanelKind = "edit" | "password" | "quota" | "archiving";
type Panel = { id: string; kind: PanelKind } | null;

export function MailboxesPage() {
  const { t } = useTranslation();
  const [q, setQ] = useState("");
  const [search, setSearch] = useState("");
  const [unitId, setUnitId] = useState("");
  const [offset, setOffset] = useState(0);
  const [creating, setCreating] = useState(false);
  const [panel, setPanel] = useState<Panel>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const [options] = useLoad<MailboxOptions>(() => api.mailboxOptions(), []);
  const [list, reloadList] = useLoad<Page<Mailbox>>(
    () => api.mailboxes({ q: search, unit_id: unitId, offset, limit: PAGE }),
    [search, unitId, offset],
  );
  // Requests are applied within a minute: follow them without reloading the page.
  const [requests, reloadRequests] = useLoad<MailboxRequest[]>(
    () => api.mailboxRequests(),
    [],
    20000,
  );
  const reload = () => {
    reloadList();
    reloadRequests();
  };
  const done = (text: string) => {
    setPanel(null);
    setCreating(false);
    setNotice({ kind: "ok", text });
    reload();
  };
  const scopeNames = useMemo(
    () =>
      options.state === "ready" && !options.data.everything
        ? ordered(options.data.units)
            .filter((u) => u.depth === 0)
            .map((u) => u.name)
            .join(", ")
        : "",
    [options],
  );

  return (
    <>
      <div className="toolbar">
        <h1 className="grow">{t("accounts.title")}</h1>
        {options.state === "ready" && !creating && (
          <button
            type="button"
            onClick={() => {
              setCreating(true);
              setPanel(null);
            }}
          >
            {t("mailboxes.new")}
          </button>
        )}
      </div>
      <p className="muted">
        {scopeNames
          ? t("mailboxes.introScope", { units: scopeNames })
          : t("mailboxes.intro")}
      </p>
      <NoticeBar notice={notice} />
      <LoadView load={options}>
        {(opts) => (
          <>
            {creating && (
              <CreateForm
                options={opts}
                onDone={done}
                onCancel={() => setCreating(false)}
              />
            )}
            <form
              className="toolbar"
              role="search"
              onSubmit={(e) => {
                e.preventDefault();
                setOffset(0);
                setSearch(q.trim());
              }}
            >
              <label className="grow">
                {t("mailboxes.search")}
                <input
                  type="search"
                  value={q}
                  placeholder={t("mailboxes.searchHint")}
                  onChange={(e) => setQ(e.target.value)}
                />
              </label>
              {opts.units.length > 0 && (
                <label>
                  {t("mailboxes.structure")}
                  <select
                    value={unitId}
                    onChange={(e) => {
                      setOffset(0);
                      setUnitId(e.target.value);
                    }}
                  >
                    <option value="">{t("mailboxes.allStructures")}</option>
                    <UnitOptions options={opts} />
                  </select>
                </label>
              )}
              <button type="submit" className="secondary">
                {t("mailboxes.find")}
              </button>
            </form>
            <LoadView load={list} reload={reload}>
              {(pageData) =>
                pageData.items.length === 0 ? (
                  <p className="muted">{t("mailboxes.empty")}</p>
                ) : (
                  <>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>{t("mailboxes.mailbox")}</th>
                            <th>{t("mailboxes.structure")}</th>
                            <th>{t("mailboxes.quota")}</th>
                            <th>{t("mailboxes.password")}</th>
                            <th>{t("mailboxes.archiving")}</th>
                            <th>{t("mailboxes.state")}</th>
                            <th>{t("mailboxes.actions")}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {pageData.items.map((m) => (
                            <MailboxRow
                              key={m.id}
                              m={m}
                              options={opts}
                              panel={panel?.id === m.id ? panel.kind : null}
                              setPanel={(kind) =>
                                setPanel(kind ? { id: m.id, kind } : null)
                              }
                              onDone={done}
                              onArchiving={(text) => {
                                setNotice({ kind: "ok", text });
                                reloadList();
                              }}
                            />
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <div className="pager">
                      <span className="muted small">
                        {t("mailboxes.range", {
                          from: pageData.offset + 1,
                          to: pageData.offset + pageData.items.length,
                          total: pageData.total,
                        })}
                      </span>
                      <button
                        type="button"
                        className="secondary small"
                        disabled={offset === 0}
                        onClick={() => setOffset(Math.max(0, offset - PAGE))}
                      >
                        {t("mailboxes.previous")}
                      </button>
                      <button
                        type="button"
                        className="secondary small"
                        disabled={offset + PAGE >= pageData.total}
                        onClick={() => setOffset(offset + PAGE)}
                      >
                        {t("mailboxes.next")}
                      </button>
                    </div>
                  </>
                )
              }
            </LoadView>
          </>
        )}
      </LoadView>
      <section className="stack" aria-label={t("mailboxes.requests")}>
        <h2>{t("mailboxes.requests")}</h2>
        <LoadView load={requests} reload={reloadRequests}>
          {(rows) => <Requests requests={rows} />}
        </LoadView>
      </section>
    </>
  );
}

function MailboxRow({
  m,
  options,
  panel,
  setPanel,
  onDone,
  onArchiving,
}: {
  m: Mailbox;
  options: MailboxOptions;
  panel: PanelKind | null;
  setPanel: (kind: PanelKind | null) => void;
  onDone: (text: string) => void;
  onArchiving: (text: string) => void;
}) {
  const { t } = useTranslation();
  const names = options.policies
    .filter((p) => m.archive_policies.includes(p.id))
    .map((p) => p.name);
  const open = (kind: PanelKind) => setPanel(panel === kind ? null : kind);
  return (
    <>
      <tr className={panel ? "selected" : undefined}>
        <td>
          <strong>{m.email}</strong>
          <div className="muted small">
            {[m.display_name, m.title].filter(Boolean).join(" — ")}
          </div>
        </td>
        <td>{m.org_unit ?? "—"}</td>
        <td>
          <QuotaCell m={m} />
        </td>
        <td>
          {m.password_must_change ? (
            <span className="small">{t("mailboxes.mustChange")}</span>
          ) : m.password_expires_at ? (
            <span
              className={
                new Date(m.password_expires_at) < new Date()
                  ? "warn-text small"
                  : "small"
              }
            >
              {t("mailboxes.expires", {
                when: formatDate(m.password_expires_at),
              })}
            </span>
          ) : (
            <span className="muted small">—</span>
          )}
        </td>
        <td className="wrap">
          {names.length ? names.join(", ") : "—"}
          {m.archived_messages > 0 && (
            <div className="muted small">
              {t("mailboxes.archived", {
                count: m.archived_messages,
                size: formatBytes(m.archived_bytes),
              })}
            </div>
          )}
        </td>
        <td className="wrap">
          <StateCell m={m} />
        </td>
        <td>
          <div className="actions">
            <IconButton
              icon="edit"
              label={t("mailboxes.edit")}
              title={t("mailboxes.editTitle", { email: m.email })}
              disabled={m.creating}
              pressed={panel === "edit"}
              onClick={() => open("edit")}
            />
            <RowMenu
              name={m.email}
              actions={[
                {
                  icon: "lock",
                  label: t("mailboxes.password"),
                  title: `${t("mailboxes.password")} — ${m.email}`,
                  disabled: m.creating,
                  onClick: () => open("password"),
                },
                {
                  icon: "gauge",
                  label: t("mailboxes.quota"),
                  title: `${t("mailboxes.quota")} — ${m.email}`,
                  disabled: m.creating,
                  onClick: () => open("quota"),
                },
                {
                  icon: "archive",
                  label: t("mailboxes.archiving"),
                  title: `${t("mailboxes.archiving")} — ${m.email}`,
                  onClick: () => open("archiving"),
                },
              ]}
            />
          </div>
        </td>
      </tr>
      {panel && (
        <tr>
          <td colSpan={7}>
            {panel === "edit" && (
              <EditForm
                mailbox={m}
                options={options}
                onDone={onDone}
                onCancel={() => setPanel(null)}
              />
            )}
            <div className="card" hidden={panel === "edit"}>
              <h3>
                {t(`mailboxes.panel.${panel}`)} — {m.email}
              </h3>
              {panel === "password" && (
                <PasswordForm
                  accountId={m.id}
                  email={m.email}
                  send={api.mailboxPassword}
                  onCancel={() => setPanel(null)}
                  onDone={onDone}
                />
              )}
              {panel === "quota" && (
                <QuotaForm
                  accountIds={[m.id]}
                  current={m.quota_bytes ?? 0}
                  send={async (_ids, bytes, reason) => {
                    const r = await api.mailboxQuota(m.id, bytes, reason);
                    return {
                      queued: r.queued ? 1 : 0,
                      unchanged: r.queued ? 0 : 1,
                      skipped_deleted: 0,
                    };
                  }}
                  onCancel={() => setPanel(null)}
                  onDone={onDone}
                />
              )}
              {panel === "archiving" && (
                <ArchivingPanel
                  mailbox={m}
                  options={options}
                  onChanged={onArchiving}
                />
              )}
            </div>
          </td>
        </tr>
      )}
    </>
  );
}

/** « Nouvelle boîte » of the Comptes page: the same form, its options loaded here. */
export function NewMailbox({
  onDone,
  onCancel,
}: {
  onDone: (text: string) => void;
  onCancel: () => void;
}) {
  const [options] = useLoad<MailboxOptions>(() => api.mailboxOptions(), []);
  return (
    <LoadView load={options}>
      {(opts) => (
        <CreateForm options={opts} onDone={onDone} onCancel={onCancel} />
      )}
    </LoadView>
  );
}

/** Latest creations, passwords and quotas with their outcome (refreshed every 20 s). */
export function MailboxRequests() {
  const { t } = useTranslation();
  const [requests, reload] = useLoad<MailboxRequest[]>(
    () => api.mailboxRequests(),
    [],
    20000,
  );
  return (
    <section className="stack" aria-label={t("mailboxes.requests")}>
      <h2>{t("mailboxes.requests")}</h2>
      <LoadView load={requests} reload={reload}>
        {(rows) => <Requests requests={rows} />}
      </LoadView>
    </section>
  );
}

/** Archiving of one mailbox, on its account page. */
export function AccountArchiving({ accountId }: { accountId: string }) {
  const { t } = useTranslation();
  const [notice, setNotice] = useState<Notice>(null);
  const [options] = useLoad<MailboxOptions>(() => api.mailboxOptions(), []);
  const [mailbox] = useLoad<Mailbox>(() => api.mailbox(accountId), [accountId]);
  return (
    <section className="card stack" aria-label={t("mailboxes.panel.archiving")}>
      <h2>{t("mailboxes.panel.archiving")}</h2>
      <NoticeBar notice={notice} />
      <LoadView load={options}>
        {(opts) => (
          <LoadView load={mailbox}>
            {(m) => (
              <ArchivingPanel
                mailbox={m}
                options={opts}
                onChanged={(text) => setNotice({ kind: "ok", text })}
              />
            )}
          </LoadView>
        )}
      </LoadView>
    </section>
  );
}

/** Delete a mailbox from the account list: the address typed again, a backup required. */
export function DeleteMailbox({
  account,
  onDone,
  onCancel,
}: {
  account: { id: string; email: string; last_backup_at: string | null };
  onDone: (text: string) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const [confirm, setConfirm] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);
  const confirmed =
    confirm.trim().toLowerCase() === account.email.toLowerCase();

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNotice(null);
    try {
      const r = await api.deleteMailbox(
        account.id,
        confirm.trim(),
        reason.trim(),
      );
      onDone(
        r.queued ? t("mailbox.deleteQueued") : t("mailbox.alreadyPending"),
      );
    } catch (err) {
      setNotice({
        kind: "error",
        text: t("error", { message: errorMessage(err) }),
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="card stack"
      aria-label={t("mailboxes.deleteTitle", { email: account.email })}
      onSubmit={(e) => void submit(e)}
    >
      <h2>{t("mailboxes.deleteTitle", { email: account.email })}</h2>
      {account.last_backup_at ? (
        <p className="alert warn small">
          {t("mailbox.deleteWarning", {
            date: formatDate(account.last_backup_at),
          })}
        </p>
      ) : (
        <p role="alert" className="alert error small">
          {t("mailbox.deleteNoBackup")}
        </p>
      )}
      <div className="row">
        <label className="grow">
          {t("mailbox.confirm", { email: account.email })}
          <input
            value={confirm}
            autoComplete="off"
            placeholder={account.email}
            onChange={(e) => setConfirm(e.target.value)}
          />
        </label>
        <label className="grow">
          {t("mailbox.reason")}
          <input
            maxLength={500}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
      </div>
      <NoticeBar notice={notice} />
      <div className="actions">
        <button
          type="submit"
          className="danger-solid"
          disabled={busy || !confirmed || !account.last_backup_at}
        >
          {t("mailbox.deleteButton")}
        </button>
        <button type="button" className="secondary" onClick={onCancel}>
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
