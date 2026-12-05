import { useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { MigrationBatch } from "../api/types";
import { formatDate } from "../utils/format";
import { errorMessage } from "./common";
import { NoticeBar, type Notice } from "./notices";

const UNITS = { minutes: 1, hours: 60, days: 1440 } as const;
type Unit = keyof typeof UNITS;
const MIN = 15;
const MAX = 10080;

/** Largest unit that divides the interval exactly (90 → 90 min, 120 → 2 h). */
function split(minutes: number): { value: number; unit: Unit } {
  if (minutes % 1440 === 0) return { value: minutes / 1440, unit: "days" };
  if (minutes % 60 === 0) return { value: minutes / 60, unit: "hours" };
  return { value: minutes, unit: "minutes" };
}

/** Synchronise a migration batch again every N minutes / hours / days (new messages only). */
export function AutoSyncPanel({
  batch,
  onSaved,
}: {
  batch: MigrationBatch;
  onSaved: () => void;
}) {
  const { t } = useTranslation();
  const current = batch.auto_sync_minutes ?? null;
  const initial = split(current ?? 60);
  const [enabled, setEnabled] = useState(current !== null);
  const [value, setValue] = useState(String(initial.value));
  const [unit, setUnit] = useState<Unit>(initial.unit);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);

  const minutes = Math.round(Number(value) * UNITS[unit]);
  const invalid =
    enabled && (!Number.isFinite(minutes) || minutes < MIN || minutes > MAX);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (invalid) return;
    setBusy(true);
    setNotice(null);
    try {
      await api.setAutoSync(batch.id, enabled ? minutes : null);
      setNotice({
        kind: "ok",
        text: enabled ? t("autoSync.saved") : t("autoSync.disabled"),
      });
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

  return (
    <section className="card stack" aria-labelledby="auto-sync-title">
      <h2 id="auto-sync-title">{t("autoSync.title")}</h2>
      <p className="muted small">{t("autoSync.help")}</p>
      <form className="row" onSubmit={(e) => void save(e)}>
        <label className="check">
          <input
            type="checkbox"
            checked={enabled}
            onChange={(e) => setEnabled(e.target.checked)}
          />
          {t("autoSync.enable")}
        </label>
        <label>
          {t("autoSync.every")}
          <input
            type="number"
            min={1}
            step={1}
            value={value}
            disabled={!enabled}
            aria-invalid={invalid}
            onChange={(e) => setValue(e.target.value)}
            style={{ width: "6rem" }}
          />
        </label>
        <label>
          {t("autoSync.unit")}
          <select
            value={unit}
            disabled={!enabled}
            onChange={(e) => setUnit(e.target.value as Unit)}
          >
            {(Object.keys(UNITS) as Unit[]).map((u) => (
              <option key={u} value={u}>
                {t(`autoSync.units.${u}`)}
              </option>
            ))}
          </select>
        </label>
        <button type="submit" disabled={busy || invalid}>
          {t("save")}
        </button>
      </form>
      {invalid && (
        <p role="alert" className="alert warn small">
          {t("autoSync.range")}
        </p>
      )}
      <NoticeBar notice={notice} />
      {current !== null && (
        <p className="muted small" role="status">
          {t("autoSync.state", {
            every: t(`autoSync.everyN.${split(current).unit}`, {
              count: split(current).value,
            }),
          })}{" "}
          {batch.auto_sync_at
            ? t("autoSync.lastNext", {
                last: formatDate(batch.auto_sync_at),
                next: formatDate(batch.next_sync_at ?? null),
              })
            : t("autoSync.soon")}
        </p>
      )}
    </section>
  );
}

/** "toutes les 2 h" badge for the batch list. */
export function AutoSyncBadge({ minutes }: { minutes?: number | null }) {
  const { t } = useTranslation();
  if (!minutes) return null;
  const { value, unit } = split(minutes);
  return (
    <span className="badge info" title={t("autoSync.title")}>
      {t("autoSync.badge", {
        every: t(`autoSync.everyN.${unit}`, { count: value }),
      })}
    </span>
  );
}
