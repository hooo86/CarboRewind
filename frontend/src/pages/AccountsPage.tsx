import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  Link,
  useLocation,
  useNavigate,
  useSearchParams,
} from "react-router-dom";
import type { TFunction } from "i18next";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type {
  AccountListInfo,
  AccountFacets,
  AccountGroup,
  AccountItem,
  ListMembersResult,
  BackupType,
  OrgAssignResult,
  OrgTree,
  FieldType,
  Page,
  SavedView,
} from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Icon, type IconName } from "../components/Icon";
import { PasswordExpiry } from "../components/PasswordExpiry";
import { BulkRestore } from "../components/BulkRestore";
import { QuotaForm } from "../components/QuotaForm";
import {
  LoadView,
  StatusBadge,
  errorMessage,
  useLoad,
} from "../components/common";
import { NoticeBar } from "../components/notices";
import type { Notice } from "../components/notices";
import { formatBytes, formatDate, formatRelative } from "../utils/format";
import { membersNotice } from "./ListsPage";
import {
  DeleteMailbox,
  EditMailbox,
  MailboxRequests,
  NewMailbox,
} from "./MailboxesPage";
import { IconButton } from "../components/IconButton";
import { Modal } from "../components/Modal";
import { assignNotice } from "./OrgUnitsPage";
import { orderTree, orgOption } from "../utils/org";
import { RowMenu } from "../components/RowMenu";

export { NoticeBar, useBackupNotices } from "../components/notices";

const PAGE_SIZES = [25, 50, 100, 200];
const COLUMNS_KEY = "carborewind.accounts.columns";

type Column = {
  key: string;
  sort?: string;
  render: (
    a: AccountItem,
    t: TFunction,
  ) => ReactNode;
  num?: boolean;
  /** Free text that may break over several lines (keeps the table within the page). */
  wrap?: boolean;
};

const dash = <span className="muted">—</span>;

/** « 74,4 % » over a thin bar: blue, amber from 70 %, red from 90 %. */
export function UsageBar({ pct }: { pct: number }) {
  const tone = pct >= 90 ? "bad" : pct >= 70 ? "warn" : "ok";
  return (
    <span className="usage">
      <span className="usage-value">
        {pct.toLocaleString(undefined, { maximumFractionDigits: 1 })} %
      </span>
      <span className="usage-track" aria-hidden="true">
        <span
          className={`usage-fill ${tone}`}
          style={{ width: `${Math.min(100, Math.max(pct, 1))}%` }}
        />
      </span>
    </span>
  );
}

export const COLUMNS: Column[] = [
  {
    key: "email",
    sort: "email",
    render: (a) => (
      <Link className="mono-link" to={`/accounts/${a.id}`}>
        {a.email}
      </Link>
    ),
  },
  {
    key: "display_name",
    wrap: true,
    sort: "display_name",
    render: (a) => a.display_name ?? dash,
  },
  {
    key: "first_name",
    wrap: true,
    sort: "first_name",
    render: (a) => a.first_name ?? dash,
  },
  {
    key: "last_name",
    sort: "last_name",
    wrap: true,
    render: (a) => a.last_name ?? dash,
  },
  {
    key: "domain",
    sort: "domain",
    render: (a) => <span className="mono-cell">{a.domain}</span>,
  },
  {
    key: "aliases",
    wrap: true,
    render: (a) => (a.aliases.length ? a.aliases.join(", ") : dash),
  },
  {
    key: "status",
    sort: "status",
    render: (a) => <StatusBadge status={a.status} />,
  },
  { key: "cos", sort: "cos", render: (a) => a.cos ?? dash },
  {
    key: "is_admin",
    sort: "is_admin",
    render: (a, t) => (a.is_admin ? t("yes") : ""),
  },
  {
    key: "quota_bytes",
    sort: "quota_bytes",
    num: true,
    render: (a, t) =>
      a.quota_bytes ? (
        formatBytes(a.quota_bytes)
      ) : (
        <span className="muted">{t("accounts.unlimited")}</span>
      ),
  },
  {
    key: "used_bytes",
    sort: "used_bytes",
    num: true,
    render: (a) => (a.used_bytes !== null ? formatBytes(a.used_bytes) : dash),
  },
  {
    key: "usage_pct",
    sort: "usage_pct",
    render: (a) =>
      a.usage_pct !== null ? <UsageBar pct={a.usage_pct} /> : dash,
  },
  {
    key: "last_login_at",
    sort: "last_login_at",
    render: (a) => formatDate(a.last_login_at),
  },
  {
    key: "carbonio_created_at",
    sort: "carbonio_created_at",
    render: (a) => formatDate(a.carbonio_created_at),
  },
  {
    key: "last_seen_at",
    sort: "last_seen_at",
    render: (a) => formatDate(a.last_seen_at),
  },
  {
    key: "password_expires_at",
    sort: "password_expires_at",
    render: (a) => (
      <PasswordExpiry
        at={a.password_expires_at ?? null}
        mustChange={a.password_must_change ?? false}
      />
    ),
  },
  {
    key: "password_changed_at",
    sort: "password_changed_at",
    render: (a) => formatDate(a.password_changed_at),
  },
  {
    key: "last_backup_at",
    sort: "last_backup_at",
    render: (a, t) =>
      a.last_backup_at ? (
        <span className="cell-stack" title={formatDate(a.last_backup_at)}>
          <span>{formatRelative(a.last_backup_at)}</span>
          <StatusBadge status={a.last_backup_status} />
        </span>
      ) : (
        <span className="muted">{t("accounts.never")}</span>
      ),
  },
  {
    key: "last_backup_type",
    sort: "last_backup_type",
    render: (a, t) =>
      a.last_backup_type ? t(`backupType.${a.last_backup_type}`) : dash,
  },
  {
    key: "snapshot_count",
    sort: "snapshot_count",
    num: true,
    render: (a) => a.snapshot_count,
  },
  {
    key: "stored_bytes",
    sort: "stored_bytes",
    num: true,
    render: (a) =>
      a.stored_bytes !== null ? formatBytes(a.stored_bytes) : dash,
  },
  {
    key: "org_unit",
    wrap: true,
    sort: "org_unit",
    render: (a) =>
      a.org_path?.length ? (
        <span title={a.org_path.join(" › ")}>{a.org_unit}</span>
      ) : (
        dash
      ),
  },
  {
    key: "lists",
    wrap: true,
    render: (a) => (a.lists?.length ? a.lists.join(", ") : dash),
  },
  {
    key: "policies",
    wrap: true,
    sort: "policy",
    render: (a, t) =>
      a.policies.length ? (
        a.policies.join(", ")
      ) : (
        <span className="warn-text">{t("accounts.noPolicy")}</span>
      ),
  },
];

/** Carbonio profile fields (sent by the agent, filterable and sortable). */
export const PROFILE_FIELDS = [
  "title",
  "company",
  "department",
  "phone",
  "mobile",
  "home_phone",
  "street",
  "postal_code",
  "city",
  "state",
  "country",
  "description",
  "notes",
  "employee_number",
];

COLUMNS.push(
  ...PROFILE_FIELDS.map(
    (field): Column => ({
      key: field,
      sort: field,
      render: (a) => a.profile?.[field] ?? dash,
    }),
  ),
);

const DEFAULT_COLUMNS = [
  "email",
  "display_name",
  "status",
  "usage_pct",
  "last_backup_at",
  "policies",
];

/** ISO date (YYYY-MM-DD) ``days`` days from today. */
function inDays(days: number): string {
  return new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10);
}

/** Ready-made filters, toggled from the "Filters" menu (Odoo-style). */
export const PRESETS: { key: string; filters: string[] }[] = [
  { key: "never", filters: ["last_backup_at:not_set"] },
  { key: "stale", filters: ["protected_24h:is:false"] },
  { key: "partial", filters: ["last_backup_status:in:partial"] },
  { key: "noPolicy", filters: ["has_policy:is:false"] },
  { key: "quota80", filters: ["usage_pct:ge:80"] },
  { key: "password7", filters: [`password_expires_at:before:${inDays(8)}`] },
  { key: "admins", filters: ["is_admin:is:true"] },
  { key: "inactive", filters: ["last_login_at:older_days:90"] },
  { key: "locked", filters: ["status:in:locked,closed"] },
  { key: "deleted", filters: ["status:in:deleted"] },
];

const OPERATORS: Record<FieldType, string[]> = {
  text: ["contains", "not_contains", "eq", "ne", "set", "not_set"],
  number: ["gt", "ge", "lt", "le", "eq", "ne", "set", "not_set"],
  date: ["older_days", "within_days", "before", "after", "set", "not_set"],
  choice: ["in", "not_in", "set", "not_set"],
  boolean: ["is"],
};

const NO_VALUE = new Set(["set", "not_set"]);
const CHOICES: Record<string, string[]> = {
  status: ["active", "locked", "closed", "deleted"],
  last_backup_status: ["complete", "partial", "expired"],
  last_backup_type: ["full", "incremental"],
};

function loadColumns(): string[] {
  try {
    const saved = JSON.parse(
      localStorage.getItem(COLUMNS_KEY) ?? "null",
    ) as unknown;
    if (Array.isArray(saved) && saved.every((c) => typeof c === "string")) {
      const known = saved.filter((c) => COLUMNS.some((col) => col.key === c));
      if (known.length) return known;
    }
  } catch {
    /* storage unavailable or corrupted */
  }
  return DEFAULT_COLUMNS;
}

function saveColumns(columns: string[]): void {
  try {
    localStorage.setItem(COLUMNS_KEY, JSON.stringify(columns));
  } catch {
    /* storage unavailable */
  }
}

/** Human label of one filter, e.g. "Usage ≥ 80". */
export function filterLabel(
  raw: string,
  t: TFunction,
): string {
  const preset = PRESETS.find(
    (p) => p.filters.length === 1 && p.filters[0] === raw,
  );
  if (preset) return t(`filters.presets.${preset.key}`);
  const [field = "", op = "", ...rest] = raw.split(":");
  const value = rest.join(":");
  const shown =
    field in CHOICES || field === "cos"
      ? value
          .split(",")
          .map((v) =>
            t(`status.${v}`, {
              defaultValue: t(`backupType.${v}`, { defaultValue: v }),
            }),
          )
          .join(", ")
      : value === "true"
        ? t("yes")
        : value === "false"
          ? t("no")
          : value;
  return `${t(`columns.${field === "policy" ? "policies" : field}`, { defaultValue: field })} ${t(`filters.ops.${op}`)}${
    NO_VALUE.has(op) ? "" : ` ${shown}`
  }`;
}

/** Filters selecting one group of ``GET /api/accounts/groups``. */
export function groupFilters(
  field: string,
  type: FieldType,
  value: string | null,
): string[] {
  if (value === null) return [`${field}:not_set`];
  if (type === "boolean") return [`${field}:is:${value}`];
  if (type === "choice") return [`${field}:in:${value}`];
  if (type === "date") {
    const [y = 1970, m = 1] = value.split("-").map(Number);
    const first = new Date(Date.UTC(y, m - 1, 1));
    const before = new Date(Date.UTC(y, m, 1));
    const dayBefore = new Date(first.getTime() - 86_400_000);
    const iso = (d: Date) => d.toISOString().slice(0, 10);
    return [
      `${field}:after:${iso(dayBefore)}`,
      `${field}:before:${iso(before)}`,
    ];
  }
  return [`${field}:eq:${value}`];
}

/** Human label of a group value. */
export function groupLabel(
  field: string,
  type: FieldType,
  value: string | null,
  t: TFunction,
): string {
  if (value === null) return t("groups.none");
  if (type === "boolean") return value === "true" ? t("yes") : t("no");
  if (type === "date") {
    const [y = 1970, m = 1] = value.split("-").map(Number);
    return new Date(Date.UTC(y, m - 1, 15)).toLocaleDateString(undefined, {
      month: "long",
      year: "numeric",
    });
  }
  if (field in CHOICES)
    return t(`status.${value}`, {
      defaultValue: t(`backupType.${value}`, { defaultValue: value }),
    });
  return value;
}

function Dropdown({
  label,
  icon,
  children,
}: {
  label: string;
  icon?: IconName;
  children: (close: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node))
        setOpen(false);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, [open]);
  return (
    <div className="dropdown" ref={ref}>
      <button
        type="button"
        className="secondary tool"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        {icon && <Icon name={icon} size={20} />}
        <span>{label}</span>
        <Icon name="expand" size={20} />
      </button>
      {open && (
        <div className="dropdown-panel" role="dialog" aria-label={label}>
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  );
}

function CustomFilter({
  facets,
  onAdd,
}: {
  facets: AccountFacets;
  onAdd: (filter: string) => void;
}) {
  const { t } = useTranslation();
  const fields = Object.keys(facets.fields);
  const [field, setField] = useState(fields[0] ?? "email");
  const type = facets.fields[field] ?? "text";
  const [op, setOp] = useState(OPERATORS[type][0] ?? "contains");
  const [value, setValue] = useState("");
  const [picked, setPicked] = useState<string[]>([]);
  const choices =
    field === "cos"
      ? facets.cos
      : field === "domain"
        ? facets.domains.map((d) => d.name)
        : CHOICES[field];

  useEffect(() => {
    setOp(OPERATORS[facets.fields[field] ?? "text"][0] ?? "eq");
    setValue(type === "boolean" ? "true" : "");
    setPicked([]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [field]);

  const needsValue = !NO_VALUE.has(op);
  const finalValue = type === "choice" ? picked.join(",") : value.trim();
  const valid = !needsValue || finalValue !== "";

  return (
    <form
      className="custom-filter"
      onSubmit={(e) => {
        e.preventDefault();
        if (valid)
          onAdd(needsValue ? `${field}:${op}:${finalValue}` : `${field}:${op}`);
      }}
    >
      <label>
        {t("filters.field")}
        <select value={field} onChange={(e) => setField(e.target.value)}>
          {fields.map((f) => (
            <option key={f} value={f}>
              {t(`columns.${f === "policy" ? "policies" : f}`, {
                defaultValue: f,
              })}
            </option>
          ))}
        </select>
      </label>
      <label>
        {t("filters.operator")}
        <select value={op} onChange={(e) => setOp(e.target.value)}>
          {OPERATORS[type].map((o) => (
            <option key={o} value={o}>
              {t(`filters.ops.${o}`)}
            </option>
          ))}
        </select>
      </label>
      {needsValue && type === "boolean" && (
        <label>
          {t("filters.value")}
          <select value={value} onChange={(e) => setValue(e.target.value)}>
            <option value="true">{t("yes")}</option>
            <option value="false">{t("no")}</option>
          </select>
        </label>
      )}
      {needsValue && type === "choice" && (
        <fieldset className="choices">
          <legend>{t("filters.value")}</legend>
          {(choices ?? []).map((c) => (
            <label key={c} className="check">
              <input
                type="checkbox"
                checked={picked.includes(c)}
                onChange={() =>
                  setPicked((p) =>
                    p.includes(c) ? p.filter((x) => x !== c) : [...p, c],
                  )
                }
              />
              {t(`status.${c}`, {
                defaultValue: t(`backupType.${c}`, { defaultValue: c }),
              })}
            </label>
          ))}
        </fieldset>
      )}
      {needsValue &&
        (type === "text" || type === "number" || type === "date") && (
          <label>
            {t("filters.value")}
            {type === "text" && field === "domain" ? (
              <select value={value} onChange={(e) => setValue(e.target.value)}>
                <option value="" />
                {(choices ?? []).map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            ) : (
              <input
                type={
                  type === "number" ||
                  op === "older_days" ||
                  op === "within_days"
                    ? "number"
                    : type === "date"
                      ? "date"
                      : "text"
                }
                value={value}
                onChange={(e) => setValue(e.target.value)}
                placeholder={
                  op === "older_days" || op === "within_days"
                    ? t("filters.days")
                    : undefined
                }
              />
            )}
          </label>
        )}
      <button type="submit" disabled={!valid}>
        {t("filters.apply")}
      </button>
    </form>
  );
}

function AccountTable({
  items,
  visible,
  selected,
  onToggle,
  onTogglePage,
  sort,
  order,
  onSort,
  rowActions,
}: {
  items: AccountItem[];
  visible: Column[];
  selected: Map<string, AccountItem>;
  onToggle: (a: AccountItem) => void;
  onTogglePage: (items: AccountItem[], select: boolean) => void;
  sort: string;
  order: "asc" | "desc";
  onSort: (field: string) => void;
  /** Icon buttons at the end of each row (edit, delete). */
  rowActions?: (a: AccountItem) => ReactNode;
}) {
  const { t } = useTranslation();
  const all = items.length > 0 && items.every((a) => selected.has(a.id));
  return (
    <div className="table-wrap">
      <table className="accounts">
        <thead>
          <tr>
            <th>
              <input
                type="checkbox"
                aria-label={t("accounts.selectPage")}
                checked={all}
                onChange={() => onTogglePage(items, !all)}
              />
            </th>
            {visible.map((c) => (
              <th
                key={c.key}
                className={c.num ? "num" : undefined}
                aria-sort={
                  c.sort && sort === c.sort
                    ? order === "asc"
                      ? "ascending"
                      : "descending"
                    : undefined
                }
              >
                {c.sort ? (
                  <button
                    type="button"
                    className={`th-sort${sort === c.sort ? " sorted" : ""}`}
                    onClick={() => onSort(c.sort as string)}
                  >
                    {t(`columns.${c.key}`)}
                    {sort === c.sort && (
                      <Icon
                        name={order === "asc" ? "arrowUp" : "arrowDown"}
                        size={18}
                      />
                    )}
                  </button>
                ) : (
                  t(`columns.${c.key}`)
                )}
              </th>
            ))}
            {rowActions && (
              <th>
                <span className="sr-only">{t("mailboxes.actions")}</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {items.map((a) => (
            <tr
              key={a.id}
              className={selected.has(a.id) ? "selected" : undefined}
            >
              <td>
                <input
                  type="checkbox"
                  aria-label={t("accounts.selectOne", { email: a.email })}
                  checked={selected.has(a.id)}
                  onChange={() => onToggle(a)}
                />
              </td>
              {visible.map((c, i) => (
                <td
                  key={c.key}
                  // The heading, shown in the cards of a phone.
                  data-label={t(`columns.${c.key}`)}
                  className={
                    [
                      i === 0 && "card-title",
                      c.num && "num",
                      c.wrap && "wrap-text",
                    ]
                      .filter(Boolean)
                      .join(" ") || undefined
                  }
                >
                  {c.render(a, t)}
                </td>
              ))}
              {rowActions && (
                <td className="row-actions">
                  <div className="actions">{rowActions(a)}</div>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const GROUP_PAGE = 100;

/** One group of the grouped view: header with figures, accounts loaded on opening. */
function GroupSection({
  group,
  field,
  type,
  q,
  filters,
  sort,
  order,
  tableProps,
  onOpen,
}: {
  group: AccountGroup;
  field: string;
  type: FieldType;
  q: string;
  filters: string[];
  sort: string;
  order: "asc" | "desc";
  tableProps: Omit<
    Parameters<typeof AccountTable>[0],
    "items" | "sort" | "order"
  >;
  onOpen: (extra: string[]) => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<AccountItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const extra = groupFilters(field, type, group.value);
  const label = groupLabel(field, type, group.value, t);
  const key = [q, ...filters, ...extra, sort, order].join("|");

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setError(null);
    api
      .accountList({
        q: q || undefined,
        filters: [...filters, ...extra],
        sort,
        order,
        limit: GROUP_PAGE,
        offset: 0,
      })
      .then((p) => !cancelled && setItems(p.items))
      .catch((err: unknown) => !cancelled && setError(errorMessage(err)));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, key]);

  return (
    <div className="group">
      <button
        type="button"
        className="group-head"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="group-caret">{open ? "▾" : "▸"}</span>
        <strong>{label}</strong>
        <span className="muted">
          {t("groups.count", { count: group.count })}
          {group.used_bytes > 0 &&
            ` · ${t("groups.used", { size: formatBytes(group.used_bytes) })}`}
          {group.stored_bytes > 0 &&
            ` · ${t("groups.stored", { size: formatBytes(group.stored_bytes) })}`}
        </span>
      </button>
      {open && (
        <div className="group-body">
          {error && (
            <p role="alert" className="alert error">
              {t("error", { message: error })}
            </p>
          )}
          {items === null && !error && <p className="muted">{t("loading")}</p>}
          {items && (
            <>
              <AccountTable
                {...tableProps}
                items={items}
                sort={sort}
                order={order}
              />
              {group.count > items.length && (
                <button
                  type="button"
                  className="link"
                  onClick={() => onOpen(extra)}
                >
                  {t("groups.openAll", { count: group.count })}
                </button>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}

/** Saved searches of the page (Odoo "Favourites"): apply, save, share, delete. */
function Favorites({
  page,
  current,
  onApply,
}: {
  page: string;
  current: string;
  onApply: (query: string) => void;
}) {
  const { t } = useTranslation();
  const [views, setViews] = useState<SavedView[] | null>(null);
  const [name, setName] = useState("");
  const [shared, setShared] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = () =>
    api
      .views(page)
      .then(setViews)
      .catch((err: unknown) => setError(errorMessage(err)));
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page]);

  async function save() {
    setError(null);
    try {
      await api.saveView({ page, name, query: current, shared });
      setName("");
      setShared(false);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  async function remove(view: SavedView) {
    if (!window.confirm(t("views.confirmDelete", { name: view.name }))) return;
    try {
      await api.deleteView(view.id);
      await load();
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  return (
    <div className="favorites">
      {views === null && !error && <p className="muted">{t("loading")}</p>}
      {views && views.length === 0 && (
        <p className="muted small">{t("views.none")}</p>
      )}
      {views && views.length > 0 && (
        <ul className="menu">
          {views.map((v) => (
            <li key={v.id} className="view-item">
              <button
                type="button"
                className={`link${v.query === current ? " current" : ""}`}
                onClick={() => onApply(v.query)}
              >
                {v.name}
              </button>
              {v.shared && (
                <span className="muted small">
                  {v.mine
                    ? t("views.sharedByMe")
                    : t("views.sharedBy", { owner: v.owner })}
                </span>
              )}
              {v.mine && (
                <button
                  type="button"
                  className="chip-x"
                  aria-label={t("views.delete", { name: v.name })}
                  onClick={() => void remove(v)}
                >
                  ×
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      <h3>{t("views.saveTitle")}</h3>
      <form
        className="custom-filter"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) void save();
        }}
      >
        <label>
          {t("views.name")}
          <input
            value={name}
            maxLength={100}
            placeholder={t("views.namePlaceholder")}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={shared}
            onChange={(e) => setShared(e.target.checked)}
          />
          {t("views.share")}
        </label>
        <button type="submit" disabled={!name.trim()}>
          {t("views.save")}
        </button>
      </form>
      {error && (
        <p role="alert" className="alert error">
          {t("error", { message: error })}
        </p>
      )}
    </div>
  );
}

/** « Ajouter à une liste » : an existing list, or a new one named on the spot. */
function AddToList({
  lists,
  label,
  add,
  onDone,
}: {
  lists: AccountListInfo[];
  label: string;
  add: (listId: string) => Promise<ListMembersResult>;
  onDone: (n: Notice) => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [choice, setChoice] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true);
    try {
      let id = choice;
      if (choice === "new") id = (await api.createList(name.trim())).id;
      onDone(membersNotice(await add(id), t));
      setOpen(false);
      setChoice("");
      setName("");
    } catch (err) {
      onDone({
        kind: "error",
        text: t("error", { message: errorMessage(err) }),
      });
    } finally {
      setBusy(false);
    }
  };
  if (!open)
    return (
      <button
        type="button"
        className="small secondary"
        onClick={() => setOpen(true)}
      >
        {label}
      </button>
    );
  return (
    <span className="actions-inline" role="group" aria-label={label}>
      <select
        aria-label={t("lists.choose")}
        value={choice}
        onChange={(e) => setChoice(e.target.value)}
      >
        <option value="">{t("lists.choose")}</option>
        {lists.map((l) => (
          <option key={l.id} value={l.id}>
            {l.name} ({l.count})
          </option>
        ))}
        <option value="new">{t("lists.newOption")}</option>
      </select>
      {choice === "new" && (
        <input
          aria-label={t("lists.name")}
          placeholder={t("lists.name")}
          value={name}
          maxLength={255}
          onChange={(e) => setName(e.target.value)}
        />
      )}
      <button
        type="button"
        className="small"
        disabled={busy || !choice || (choice === "new" && !name.trim())}
        onClick={() => void submit()}
      >
        {t("lists.addButton")}
      </button>
      <button
        type="button"
        className="link small"
        onClick={() => setOpen(false)}
      >
        {t("cancel")}
      </button>
    </span>
  );
}

/** Page numbers around the current one: 1 … 4 5 6 … 12. */
export function pageNumbers(current: number, count: number): (number | null)[] {
  if (count <= 7) return Array.from({ length: count }, (_, i) => i + 1);
  const keep = new Set([1, count, current - 1, current, current + 1]);
  const out: (number | null)[] = [];
  for (let n = 1; n <= count; n++) {
    if (keep.has(n)) out.push(n);
    else if (out[out.length - 1] !== null) out.push(null);
  }
  return out;
}

/** « Affichage de 1 à 8 sur 50 résultats » · Précédent 1 2 3 Suivant. */
function Pager({
  page,
  onOffset,
}: {
  page: Page<AccountItem>;
  onOffset: (offset: number) => void;
}) {
  const { t } = useTranslation();
  const size = Math.max(1, page.limit);
  const current = Math.floor(page.offset / size) + 1;
  const count = Math.max(1, Math.ceil(page.total / size));
  return (
    <div className="pager">
      <span className="muted">
        {t("accounts.showing", {
          from: page.offset + 1,
          to: page.offset + page.items.length,
          count: page.total,
        })}
      </span>
      <nav className="pages" aria-label={t("accounts.pagination")}>
        <button
          type="button"
          className="secondary"
          disabled={page.offset === 0}
          onClick={() => onOffset(Math.max(0, page.offset - size))}
        >
          {t("accounts.previous")}
        </button>
        {pageNumbers(current, count).map((n, i) =>
          n === null ? (
            <span key={`gap-${i}`} className="muted" aria-hidden="true">
              …
            </span>
          ) : (
            <button
              key={n}
              type="button"
              className={n === current ? "page-current" : "secondary"}
              aria-current={n === current ? "page" : undefined}
              aria-label={t("accounts.pageN", { n })}
              onClick={() => onOffset((n - 1) * size)}
            >
              {n}
            </button>
          ),
        )}
        <button
          type="button"
          className="secondary"
          disabled={page.offset + page.items.length >= page.total}
          onClick={() => onOffset(page.offset + size)}
        >
          {t("accounts.next")}
        </button>
      </nav>
    </div>
  );
}

/** « Affecter à une structure » (or take the accounts out of theirs). */
function AssignOrg({
  tree,
  label,
  assign,
  unassign,
  onDone,
}: {
  tree: OrgTree | null;
  label: string;
  assign: (unitId: string) => Promise<OrgAssignResult>;
  unassign: () => Promise<OrgAssignResult>;
  onDone: (n: Notice) => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [choice, setChoice] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true);
    try {
      if (choice === "none") {
        const r = await unassign();
        onDone({ kind: "ok", text: t("org.released", { count: r.assigned }) });
      } else onDone(assignNotice(await assign(choice), t));
      setOpen(false);
      setChoice("");
    } catch (err) {
      onDone({
        kind: "error",
        text: t("error", { message: errorMessage(err) }),
      });
    } finally {
      setBusy(false);
    }
  };
  if (!tree || tree.units.length === 0) return null;
  if (!open)
    return (
      <button
        type="button"
        className="small secondary"
        onClick={() => setOpen(true)}
      >
        {label}
      </button>
    );
  return (
    <span className="actions-inline" role="group" aria-label={label}>
      <select
        aria-label={t("org.choose")}
        value={choice}
        onChange={(e) => setChoice(e.target.value)}
      >
        <option value="">{t("org.choose")}</option>
        {orderTree(tree.units).map(({ unit, depth }) => (
          <option key={unit.id} value={unit.id}>
            {orgOption(unit, depth)}
          </option>
        ))}
        <option value="none">{t("org.removeOption")}</option>
      </select>
      <button
        type="button"
        className="small"
        disabled={busy || !choice}
        onClick={() => void submit()}
      >
        {t("org.assign")}
      </button>
      <button
        type="button"
        className="link small"
        onClick={() => setOpen(false)}
      >
        {t("cancel")}
      </button>
    </span>
  );
}

/** Odoo-style pager next to the search: « 1-50 / 120 » ‹ ›. */
export function MiniPager({
  page,
  onOffset,
}: {
  page: Page<AccountItem>;
  onOffset: (offset: number) => void;
}) {
  const { t } = useTranslation();
  const size = Math.max(1, page.limit);
  const last = page.offset + page.items.length;
  return (
    <div
      className="mini-pager"
      role="group"
      aria-label={t("accounts.pagination")}
    >
      <span className="mini-range">
        {page.total === 0 ? "0" : `${page.offset + 1}-${last}`} / {page.total}
      </span>
      <button
        type="button"
        className="secondary icon-btn"
        aria-label={t("accounts.previous")}
        disabled={page.offset === 0}
        onClick={() => onOffset(Math.max(0, page.offset - size))}
      >
        <Icon name="chevronRight" size={18} className="flip" />
      </button>
      <button
        type="button"
        className="secondary icon-btn"
        aria-label={t("accounts.next")}
        disabled={last >= page.total}
        onClick={() => onOffset(page.offset + size)}
      >
        <Icon name="chevronRight" size={18} />
      </button>
    </div>
  );
}

const FILTER_KEY = "carborewind.accounts.query";

/** Last search of the page Comptes (filters, grouping, sort), without the page offset. */
export function loadSavedQuery(): string {
  try {
    return localStorage.getItem(FILTER_KEY) ?? "";
  } catch {
    return "";
  }
}

function saveQuery(query: string): void {
  try {
    localStorage.setItem(FILTER_KEY, query);
  } catch {
    /* private window: the filter is simply not remembered */
  }
}

export function AccountsPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const {
    canRunBackup,
    canRestore,
    canManagePolicies,
    canManageSettings,
    canManageMailboxes,
  } = useAuth();
  const [creatingMailbox, setCreatingMailbox] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<AccountItem | null>(null);
  // A click on « Comptes » (menu or breadcrumb) while a form is open goes back to the list.
  const locationKey = useLocation().key;
  useEffect(() => {
    setEditing(null);
    setDeleting(null);
    setCreatingMailbox(false);
  }, [locationKey]);
  const [confirmStatus, setConfirmStatus] = useState<"lock" | "close" | null>(
    null,
  );
  const [params, setParams] = useSearchParams();
  const filters = params.getAll("f");
  const q = params.get("q") ?? "";
  const sort = params.get("sort") ?? "email";
  const order = params.get("order") === "desc" ? "desc" : "asc";
  const limit = Number(params.get("limit")) || 50;
  const offset = Number(params.get("offset")) || 0;
  const groupBy = params.get("group") ?? "";
  const [draft, setDraft] = useState(q);
  const [columns, setColumns] = useState<string[]>(loadColumns);
  const [selected, setSelected] = useState<Map<string, AccountItem>>(new Map());
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);
  const [quotaOpen, setQuotaOpen] = useState(false);
  const [listsLoad, reloadLists] = useLoad<AccountListInfo[]>(
    () => api.lists(),
    [],
  );
  const accountLists = listsLoad.state === "ready" ? listsLoad.data : [];
  const [orgLoad, reloadOrg] = useLoad<OrgTree>(() => api.orgUnits(), []);
  const orgTree = orgLoad.state === "ready" ? orgLoad.data : null;
  const orgName = (id: string) =>
    orgTree?.units.find((u) => u.id === id)?.name ?? "?";
  const orgFilter = filters.find((f) => f.startsWith("org:"));
  // The menu Comptes › DR opens the list filtered on one structure: say which.
  const orgTitle =
    orgFilter?.startsWith("org:under:") && !orgFilter.includes(",")
      ? orgName(orgFilter.slice("org:under:".length))
      : null;
  const chipLabel = (f: string) => {
    if (f.startsWith("org:")) {
      const [, op, ids = ""] = f.split(":");
      if (op === "set" || op === "not_set") return t(`org.chip_${op}`);
      return t(`org.chip_${op}`, {
        names: ids.split(",").map(orgName).join(", "),
        defaultValue: f,
      });
    }
    if (f.startsWith("list:")) {
      const [, op, ids = ""] = f.split(":");
      const names = ids
        .split(",")
        .map((id) => accountLists.find((l) => l.id === id)?.name ?? "?");
      return t(op === "not_in" ? "lists.chipNot" : "lists.chip", {
        names: names.join(", "),
      });
    }
    return filterLabel(f, t);
  };

  const [facets] = useLoad<AccountFacets>(() => api.accountFacets(), []);
  const key = params.toString();
  const [accounts, reload] = useLoad<Page<AccountItem>>(
    () => api.accountList({ q, filters, sort, order, limit, offset }),
    [key],
  );
  const [groups, reloadGroups] = useLoad<AccountGroup[] | null>(
    () =>
      groupBy
        ? api.accountGroups({ groupBy, q: q || undefined, filters })
        : Promise.resolve(null),
    [key],
  );

  const update = (
    changes: Record<string, string | string[] | null>,
    keepOffset = false,
  ) => {
    const next = new URLSearchParams(params);
    for (const [k, v] of Object.entries(changes)) {
      next.delete(k);
      if (Array.isArray(v)) v.forEach((x) => next.append(k, x));
      else if (v) next.set(k, v);
    }
    if (!keepOffset) next.delete("offset");
    setParams(next, { replace: true });
  };
  const viewQuery = (() => {
    const copy = new URLSearchParams(params);
    copy.delete("offset");
    return copy.toString();
  })();
  // Back on the page from the menu (no parameters): the last search applied.
  const restoring = useRef(params.toString() === "" && loadSavedQuery() !== "");
  useEffect(() => {
    if (!restoring.current) return;
    const saved = new URLSearchParams(loadSavedQuery());
    setParams(saved, { replace: true });
    setDraft(saved.get("q") ?? "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (restoring.current) {
      if (viewQuery === "") return;
      restoring.current = false;
    }
    saveQuery(viewQuery);
  }, [viewQuery]);
  const toggleFilter = (filter: string) =>
    update({
      f: filters.includes(filter)
        ? filters.filter((f) => f !== filter)
        : [...filters, filter],
    });
  const setSort = (field: string) =>
    update({
      sort: field,
      order: sort === field && order === "asc" ? "desc" : "asc",
    });

  const visible = COLUMNS.filter((c) => columns.includes(c.key));
  const selection = [...selected.values()];
  const mayBackup =
    selection.length > 0 && selection.every((a) => canRunBackup(a.domain_id));
  const mayRestore =
    selection.length > 0 && selection.every((a) => canRestore(a.domain_id));
  const mayPolicy =
    selection.length > 0 &&
    selection.every((a) => canManagePolicies(a.domain_id));

  const toggleOne = (a: AccountItem) =>
    setSelected((prev) => {
      const next = new Map(prev);
      if (next.has(a.id)) next.delete(a.id);
      else next.set(a.id, a);
      return next;
    });
  const togglePage = (items: AccountItem[], select: boolean) =>
    setSelected((prev) => {
      const next = new Map(prev);
      if (select) items.forEach((a) => next.set(a.id, a));
      else items.forEach((a) => next.delete(a.id));
      return next;
    });

  async function bulkBackup(type: BackupType) {
    setBusy(true);
    try {
      const r = await api.bulkBackup([...selected.keys()], type);
      setNotice({
        kind: "ok",
        text: t("accounts.bulkQueued", {
          count: r.queued,
          type: t(`backupType.${type}`),
          busy: r.skipped_busy,
          deleted: r.skipped_deleted,
        }),
      });
      setSelected(new Map());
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

  /** Lock, deactivate (Carbonio "closed") or reactivate accounts; the agent applies it. */
  async function setStatus(
    targets: AccountItem[],
    action: "lock" | "close" | "unlock",
  ) {
    setBusy(true);
    setConfirmStatus(null);
    const results = await Promise.allSettled(
      targets.map((a) => api.accountLock(a.id, action)),
    );
    const failed = results.filter((r) => r.status === "rejected");
    const first = failed[0];
    setNotice(
      first
        ? {
            kind: "error",
            text: t("error", {
              message: errorMessage((first as PromiseRejectedResult).reason),
            }),
          }
        : {
            kind: "ok",
            text: t(`accounts.statusAction.${action}Queued`, {
              count: targets.length,
              email: targets[0]?.email ?? "",
            }),
          },
    );
    if (targets.length > 1 && !first) setSelected(new Map());
    setBusy(false);
    reload();
  }

  async function exportList(format: "xlsx" | "csv") {
    try {
      const r = await api.exportAccounts({
        q: q || null,
        filters,
        sort,
        order,
        format,
        columns: visible.map((c) => ({
          key: c.key,
          label: columnLabel(c.key),
        })),
      });
      setNotice({
        kind: "ok",
        text: t("accounts.exported", { count: r.count ?? 0, file: r.filename }),
      });
    } catch (err) {
      setNotice({
        kind: "error",
        text: t("error", { message: errorMessage(err) }),
      });
    }
  }

  const presetActive = (filtersOfPreset: string[]) =>
    filtersOfPreset.every((f) => filters.includes(f));

  const columnLabel = (key: string) => t(`columns.${key}`);
  const groupable =
    facets.state === "ready" ? (facets.data.groupable ?? []) : [];
  const groupType: FieldType =
    (facets.state === "ready" && facets.data.fields[groupBy]) || "text";
  const rowActions =
    canManageMailboxes || canManageSettings
      ? (a: AccountItem) =>
          a.status === "deleted" ? null : (
            <>
              {canManageMailboxes && (
                <IconButton
                  icon="edit"
                  label={t("mailboxes.edit")}
                  title={t("mailboxes.editTitle", { email: a.email })}
                  pressed={editing === a.id}
                  onClick={() => {
                    setDeleting(null);
                    setEditing(editing === a.id ? null : a.id);
                  }}
                />
              )}
              {canManageSettings &&
                (a.status === "locked" || a.status === "closed") && (
                  <IconButton
                    icon="lock_open"
                    tone="primary"
                    label={t("accounts.statusAction.unlock")}
                    title={t("accounts.statusAction.unlockTitle", {
                      email: a.email,
                    })}
                    disabled={busy}
                    onClick={() => void setStatus([a], "unlock")}
                  />
                )}
              {canManageSettings && (
                <RowMenu
                  name={a.email}
                  actions={[
                    ...(a.status === "active"
                      ? [
                          {
                            icon: "person_off" as const,
                            label: t("accounts.statusAction.close"),
                            title: t("accounts.statusAction.closeTitle", {
                              email: a.email,
                            }),
                            disabled: busy,
                            onClick: () => void setStatus([a], "close"),
                          },
                          {
                            icon: "lock" as const,
                            label: t("accounts.statusAction.lock"),
                            title: t("accounts.statusAction.lockTitle", {
                              email: a.email,
                            }),
                            disabled: busy,
                            onClick: () => void setStatus([a], "lock"),
                          },
                        ]
                      : []),
                    {
                      icon: "trash",
                      label: t("mailboxes.delete"),
                      title: t("mailboxes.deleteTitle", { email: a.email }),
                      danger: true,
                      onClick: () => {
                        setEditing(null);
                        setDeleting(deleting?.id === a.id ? null : a);
                      },
                    },
                  ]}
                />
              )}
            </>
          )
      : undefined;
  const tableProps = {
    visible,
    selected,
    onToggle: toggleOne,
    onTogglePage: togglePage,
    onSort: setSort,
    rowActions,
  };

  const subtitle = useMemo(() => {
    if (accounts.state !== "ready") return "";
    const p = accounts.data;
    const parts = [t("accounts.subtitle", { count: p.total })];
    const domains = new Set(p.items.map((a) => a.domain));
    if (p.items.length > 0 && domains.size === 1)
      parts[0] += ` ${t("accounts.onDomain", { domain: [...domains][0] })}`;
    const seen = p.items
      .map((a) => a.last_seen_at)
      .filter((v): v is string => !!v)
      .sort()
      .pop();
    if (seen)
      parts.push(t("accounts.lastSync", { when: formatRelative(seen) }));
    return parts.join(" · ");
  }, [accounts, t]);

  return (
    <>
      <div className="page-title">
        <h1>
          {orgTitle
            ? t("org.accountsOf", { name: orgTitle })
            : t("accounts.title")}
        </h1>
        {subtitle && <p className="page-sub">{subtitle}</p>}
      </div>
      <div className="page-actions">
        <div className="page-actions-left">
          {canManagePolicies(null) &&
            (filters.length > 0 || q) &&
            accounts.state === "ready" &&
            accounts.data.total > 0 && (
              <AddToList
                lists={accountLists}
                label={t("lists.addResults", { count: accounts.data.total })}
                add={(id) => api.addListMembers(id, { q: q || null, filters })}
                onDone={(n) => {
                  setNotice(n);
                  reload();
                  reloadLists();
                }}
              />
            )}
          {canManagePolicies(null) &&
            (filters.length > 0 || q) &&
            accounts.state === "ready" &&
            accounts.data.total > 0 && (
              <AssignOrg
                tree={orgTree}
                label={t("org.assignResults", { count: accounts.data.total })}
                assign={(id) =>
                  api.assignOrgUnit(id, { q: q || null, filters })
                }
                unassign={() => api.unassignOrgUnit({ q: q || null, filters })}
                onDone={(n) => {
                  setNotice(n);
                  reload();
                  reloadOrg();
                }}
              />
            )}
          {(filters.length > 0 || q) &&
            accounts.state === "ready" &&
            accounts.data.total > 0 &&
            accounts.data.items.some((a) => canRestore(a.domain_id)) && (
              <BulkRestore
                label={t("bulkRestore.results", {
                  count: accounts.data.total,
                })}
                count={accounts.data.total}
                target={{ q: q || null, filters }}
                onDone={setNotice}
              />
            )}
        </div>
        {canManageMailboxes && !creatingMailbox && (
          <button
            type="button"
            className="with-icon"
            onClick={() => setCreatingMailbox(true)}
          >
            <Icon name="add" size={18} />
            {t("mailboxes.new")}
          </button>
        )}
      </div>
      {/* Opened from a row: in a window, so it shows wherever the list is scrolled. */}
      {editing && (
        <Modal label={t("mailboxes.edit")} onClose={() => setEditing(null)}>
          <EditMailbox
            key={editing}
            accountId={editing}
            onCancel={() => setEditing(null)}
            onDone={(text) => {
              setEditing(null);
              setNotice({ kind: "ok", text });
              reload();
            }}
          />
        </Modal>
      )}
      {deleting && (
        <Modal
          label={t("mailboxes.deleteTitle", { email: deleting.email })}
          onClose={() => setDeleting(null)}
        >
          <DeleteMailbox
            key={deleting.id}
            account={deleting}
            onCancel={() => setDeleting(null)}
            onDone={(text) => {
              setDeleting(null);
              setNotice({ kind: "ok", text });
              reload();
            }}
          />
        </Modal>
      )}
      {creatingMailbox && (
        <NewMailbox
          onCancel={() => setCreatingMailbox(false)}
          onDone={(text) => {
            setCreatingMailbox(false);
            setNotice({ kind: "ok", text });
            reload();
          }}
        />
      )}
      <section
        className="filter-bar"
        aria-label={t("accounts.searchAndFilters")}
      >
        <form
          role="search"
          className="grow search-form"
          onSubmit={(e) => {
            e.preventDefault();
            update({ q: draft.trim() || null });
          }}
        >
          <div className="chips-input">
            <Icon name="search" />
            {filters.map((f) => (
              <span key={f} className="chip">
                {chipLabel(f)}
                <button
                  type="button"
                  className="chip-x"
                  aria-label={t("filters.remove", {
                    filter: chipLabel(f),
                  })}
                  onClick={() => toggleFilter(f)}
                >
                  <Icon name="close" size={16} />
                </button>
              </span>
            ))}
            <input
              type="search"
              aria-label={t("accounts.search")}
              value={draft}
              placeholder={t("accounts.searchPlaceholder")}
              onChange={(e) => setDraft(e.target.value)}
            />
          </div>
        </form>
        <div className="filter-tools">
          {orgTree && orgTree.units.length > 0 && (
            <span className="tool-select">
              <select
                aria-label={t("org.filter")}
                className="org-filter"
                value={orgFilter ?? ""}
                onChange={(e) =>
                  update({
                    f: [
                      ...filters.filter((f) => !f.startsWith("org:")),
                      ...(e.target.value ? [e.target.value] : []),
                    ],
                  })
                }
              >
                <option value="">{t("org.filterAll")}</option>
                {orgFilter &&
                  !orgTree.units.some(
                    (u) => orgFilter === `org:under:${u.id}`,
                  ) &&
                  orgFilter !== "org:not_set" && (
                    <option value={orgFilter}>{chipLabel(orgFilter)}</option>
                  )}
                {orderTree(orgTree.units).map(({ unit, depth }) => (
                  <option key={unit.id} value={`org:under:${unit.id}`}>
                    {orgOption(unit, depth)}
                  </option>
                ))}
                <option value="org:not_set">{t("org.chip_not_set")}</option>
              </select>
              <Icon name="expand" size={16} />
            </span>
          )}
          <Dropdown label={t("filters.title")} icon="filter">
            {(close) => (
              <div className="filter-menu">
                <ul className="menu">
                  {PRESETS.map((p) => (
                    <li key={p.key}>
                      <label className="check">
                        <input
                          type="checkbox"
                          checked={presetActive(p.filters)}
                          onChange={() => {
                            update({
                              f: presetActive(p.filters)
                                ? filters.filter((f) => !p.filters.includes(f))
                                : [
                                    ...filters,
                                    ...p.filters.filter(
                                      (f) => !filters.includes(f),
                                    ),
                                  ],
                            });
                          }}
                        />
                        {t(`filters.presets.${p.key}`)}
                      </label>
                    </li>
                  ))}
                </ul>
                <h3>{t("filters.custom")}</h3>
                {facets.state === "ready" ? (
                  <CustomFilter
                    facets={facets.data}
                    onAdd={(f) => {
                      if (!filters.includes(f)) update({ f: [...filters, f] });
                      close();
                    }}
                  />
                ) : (
                  <p className="muted">{t("loading")}</p>
                )}
                {filters.length > 0 && (
                  <button
                    type="button"
                    className="link"
                    onClick={() => update({ f: [] })}
                  >
                    {t("filters.clear")}
                  </button>
                )}
              </div>
            )}
          </Dropdown>
          <Dropdown
            icon="layers"
            label={
              groupBy
                ? t("groups.by", {
                    field: columnLabel(
                      groupBy === "policy" ? "policies" : groupBy,
                    ),
                  })
                : t("groups.title")
            }
          >
            {(close) => (
              <ul className="menu">
                {groupable.map((g) => (
                  <li key={g}>
                    <label className="check">
                      <input
                        type="radio"
                        name="group-by"
                        checked={groupBy === g}
                        onChange={() => {
                          update({ group: g });
                          close();
                        }}
                      />
                      {columnLabel(g === "policy" ? "policies" : g)}
                    </label>
                  </li>
                ))}
                {groupBy && (
                  <li>
                    <button
                      type="button"
                      className="link"
                      onClick={() => {
                        update({ group: null });
                        close();
                      }}
                    >
                      {t("groups.clear")}
                    </button>
                  </li>
                )}
              </ul>
            )}
          </Dropdown>
          <Dropdown label={t("views.title")} icon="star">
            {(close) => (
              <Favorites
                page="accounts"
                current={viewQuery}
                onApply={(query) => {
                  setParams(new URLSearchParams(query), { replace: true });
                  setDraft(new URLSearchParams(query).get("q") ?? "");
                  close();
                }}
              />
            )}
          </Dropdown>
          <Dropdown label={t("accounts.export")} icon="download">
            {(close) => (
              <ul className="menu">
                {(["xlsx", "csv"] as const).map((format) => (
                  <li key={format}>
                    <button
                      type="button"
                      className="link"
                      onClick={() => {
                        close();
                        void exportList(format);
                      }}
                    >
                      {t(`accounts.export_${format}`)}
                    </button>
                  </li>
                ))}
                <li>
                  <Link className="link" to="/contacts-export">
                    {t("contactsExport.button")}
                  </Link>
                </li>
              </ul>
            )}
          </Dropdown>
          <Dropdown label={t("columns.picker")} icon="columns">
            {() => (
              <ul className="menu columns-menu">
                <li>
                  <label>
                    {t("accounts.pageSize")}
                    <select
                      value={limit}
                      onChange={(e) => update({ limit: e.target.value })}
                    >
                      {PAGE_SIZES.map((n) => (
                        <option key={n} value={n}>
                          {n}
                        </option>
                      ))}
                    </select>
                  </label>
                </li>
                {COLUMNS.map((c) => (
                  <li key={c.key}>
                    <label className="check">
                      <input
                        type="checkbox"
                        disabled={c.key === "email"}
                        checked={columns.includes(c.key)}
                        onChange={() => {
                          const next = columns.includes(c.key)
                            ? columns.filter((k) => k !== c.key)
                            : COLUMNS.map((col) => col.key).filter(
                                (k) => k === c.key || columns.includes(k),
                              );
                          setColumns(next);
                          saveColumns(next);
                        }}
                      />
                      {columnLabel(c.key)}
                    </label>
                  </li>
                ))}
                <li>
                  <button
                    type="button"
                    className="link"
                    onClick={() => {
                      setColumns(DEFAULT_COLUMNS);
                      saveColumns(DEFAULT_COLUMNS);
                    }}
                  >
                    {t("columns.reset")}
                  </button>
                </li>
              </ul>
            )}
          </Dropdown>
          {!groupBy && accounts.state === "ready" && (
            <MiniPager
              page={accounts.data}
              onOffset={(o) => update({ offset: String(o) }, true)}
            />
          )}
        </div>
      </section>

      {selected.size > 0 && (
        <div
          className="selection-bar"
          role="region"
          aria-label={t("accounts.selection")}
        >
          <strong>{t("accounts.selected", { count: selected.size })}</strong>
          {canManageSettings && (
            <span className="bulk-status">
              {confirmStatus ? (
                <>
                  <button
                    type="button"
                    className="small danger"
                    disabled={busy}
                    onClick={() => void setStatus(selection, confirmStatus)}
                  >
                    <Icon
                      name={confirmStatus === "close" ? "person_off" : "lock"}
                      size={16}
                    />
                    {t(`accounts.statusAction.${confirmStatus}Confirm`, {
                      count: selected.size,
                    })}
                  </button>
                  <button
                    type="button"
                    className="small secondary"
                    onClick={() => setConfirmStatus(null)}
                  >
                    {t("cancel")}
                  </button>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    className="small secondary"
                    disabled={busy}
                    onClick={() => setConfirmStatus("close")}
                  >
                    <Icon name="person_off" size={16} />
                    {t("accounts.statusAction.close")}
                  </button>
                  <button
                    type="button"
                    className="small secondary"
                    disabled={busy}
                    onClick={() => setConfirmStatus("lock")}
                  >
                    <Icon name="lock" size={16} />
                    {t("accounts.statusAction.lock")}
                  </button>
                  <button
                    type="button"
                    className="small secondary"
                    disabled={busy}
                    onClick={() => void setStatus(selection, "unlock")}
                  >
                    <Icon name="lock_open" size={16} />
                    {t("accounts.statusAction.unlock")}
                  </button>
                </>
              )}
            </span>
          )}
          {mayBackup && (
            <>
              <button
                type="button"
                className="small"
                disabled={busy}
                onClick={() => void bulkBackup("incremental")}
              >
                {t("accounts.bulkIncremental")}
              </button>
              <button
                type="button"
                className="small secondary"
                disabled={busy}
                onClick={() => void bulkBackup("full")}
              >
                {t("accounts.bulkFull")}
              </button>
            </>
          )}
          {mayRestore && (
            <BulkRestore
              label={t("bulkRestore.selection")}
              count={selected.size}
              target={{ account_ids: [...selected.keys()] }}
              onDone={(n) => {
                setNotice(n);
                setSelected(new Map());
              }}
            />
          )}
          {mayPolicy && (
            <button
              type="button"
              className="small secondary"
              onClick={() =>
                navigate("/policies", {
                  state: {
                    accountIds: [...selected.keys()],
                    emails: selection.map((a) => a.email),
                  },
                })
              }
            >
              {t("accounts.createPolicy")}
            </button>
          )}
          {canManagePolicies(null) && (
            <AddToList
              lists={accountLists}
              label={t("lists.addSelection")}
              add={(id) =>
                api.addListMembers(id, { account_ids: [...selected.keys()] })
              }
              onDone={(n) => {
                setNotice(n);
                reload();
                reloadLists();
              }}
            />
          )}
          {canManagePolicies(null) && (
            <AssignOrg
              tree={orgTree}
              label={t("org.assignSelection")}
              assign={(id) =>
                api.assignOrgUnit(id, { account_ids: [...selected.keys()] })
              }
              unassign={() =>
                api.unassignOrgUnit({ account_ids: [...selected.keys()] })
              }
              onDone={(n) => {
                setNotice(n);
                reload();
                reloadOrg();
              }}
            />
          )}
          <button
            type="button"
            className="small secondary"
            onClick={() =>
              navigate("/contacts-export", {
                state: { emails: selection.map((a) => a.email) },
              })
            }
          >
            {t("contactsExport.fromSelection")}
          </button>
          {canManageSettings && (
            <button
              type="button"
              className="small secondary"
              aria-expanded={quotaOpen}
              onClick={() => setQuotaOpen(!quotaOpen)}
            >
              {t("quota.title")}
            </button>
          )}
          <button
            type="button"
            className="link"
            onClick={() => setSelected(new Map())}
          >
            {t("accounts.clearSelection")}
          </button>
        </div>
      )}
      {quotaOpen && canManageSettings && selected.size > 0 && (
        <section className="card">
          <QuotaForm
            accountIds={[...selected.keys()]}
            current={
              selection.length === 1
                ? (selection[0]?.quota_bytes ?? 0)
                : undefined
            }
            onCancel={() => setQuotaOpen(false)}
            onDone={(text) => {
              setNotice({ kind: "ok", text });
              setQuotaOpen(false);
              setSelected(new Map());
              reload();
            }}
          />
        </section>
      )}
      <NoticeBar notice={notice} />

      {groupBy ? (
        <LoadView load={groups} reload={reloadGroups}>
          {(list) =>
            !list || list.length === 0 ? (
              <p className="muted">{t("accounts.empty")}</p>
            ) : (
              <div className="groups">
                <p className="muted small">
                  {t("groups.summary", {
                    groups: list.length,
                    count: list.reduce<number>((n, g) => n + g.count, 0),
                  })}
                </p>
                {list.map((g) => (
                  <GroupSection
                    key={`${groupBy}:${g.value ?? "∅"}`}
                    group={g}
                    field={groupBy}
                    type={groupType}
                    q={q}
                    filters={filters}
                    sort={sort}
                    order={order}
                    tableProps={tableProps}
                    onOpen={(extra) =>
                      update({
                        group: null,
                        f: [
                          ...filters,
                          ...extra.filter((f) => !filters.includes(f)),
                        ],
                      })
                    }
                  />
                ))}
              </div>
            )
          }
        </LoadView>
      ) : (
        <LoadView load={accounts} reload={reload}>
          {(page) =>
            page.items.length === 0 ? (
              <p className="muted">{t("accounts.empty")}</p>
            ) : (
              <div className="table-frame">
                <AccountTable
                  {...tableProps}
                  items={page.items}
                  sort={sort}
                  order={order}
                />
                <Pager
                  page={page}
                  onOffset={(offset) =>
                    update({ offset: String(offset) }, true)
                  }
                />
              </div>
            )
          }
        </LoadView>
      )}
      {canManageMailboxes && <MailboxRequests />}
    </>
  );
}
