import { useState } from "react";
import type { FormEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { MaintenanceWindow, StorageMaintenance } from "../api/types";
import { formatDate } from "../utils/format";
import { LoadView, errorMessage, useLoad } from "./common";
import { NoticeBar, type Notice } from "./notices";
import { TimezoneSelect } from "./TimezoneSelect";

const DAYS = [0, 1, 2, 3, 4, 5, 6];
// 2026-12-21 is a Monday: day d is that date plus d.
const dayName = (d: number, lang: string) =>
  new Date(2026, 11, 21 + d).toLocaleDateString(lang, { weekday: "short" });

/** A UTC ISO date as the value of a datetime-local input (browser time). */
function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function Form({
  initial,
  onSaved,
}: {
  initial: StorageMaintenance;
  onSaved: () => void;
}) {
  const { t, i18n } = useTranslation();
  const [windows, setWindows] = useState<MaintenanceWindow[]>(initial.windows);
  const [timezone, setTimezone] = useState(
    initial.windows.length || initial.paused_until
      ? initial.timezone
      : Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
  );
  const [pause, setPause] = useState(toLocalInput(initial.paused_until));
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice>(null);

  const change = (i: number, patch: Partial<MaintenanceWindow>) =>
    setWindows((ws) => ws.map((w, j) => (j === i ? { ...w, ...patch } : w)));
  const toggleDay = (i: number, d: number) => {
    const days = windows[i]?.days ?? [];
    change(i, {
      days: days.includes(d) ? days.filter((x) => x !== d) : [...days, d],
    });
  };

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (windows.some((w) => w.days.length === 0)) {
      setNotice({ kind: "error", text: t("maintenance.noDay") });
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const r = await api.saveStorageMaintenance({
        windows,
        timezone,
        paused_until: pause ? new Date(pause).toISOString() : null,
      });
      setPause(toLocalInput(r.paused_until));
      setNotice({ kind: "ok", text: t("maintenance.saved") });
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
    <form className="stack" onSubmit={(e) => void submit(e)}>
      <label>
        {t("maintenance.timezone")}
        <TimezoneSelect value={timezone} onChange={setTimezone} />
      </label>
      {windows.length === 0 ? (
        <p className="muted">{t("maintenance.none")}</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("maintenance.days")}</th>
                <th>{t("maintenance.start")}</th>
                <th>{t("maintenance.end")}</th>
                <th>
                  <span className="sr-only">{t("maintenance.remove")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {windows.map((w, i) => (
                <tr key={i}>
                  <td>
                    <div
                      className="row"
                      role="group"
                      aria-label={t("maintenance.daysOf", { n: i + 1 })}
                    >
                      {DAYS.map((d) => (
                        <label key={d} className="check">
                          <input
                            type="checkbox"
                            checked={w.days.includes(d)}
                            onChange={() => toggleDay(i, d)}
                          />
                          {dayName(d, i18n.language)}
                        </label>
                      ))}
                    </div>
                  </td>
                  <td>
                    <input
                      type="time"
                      required
                      aria-label={t("maintenance.startOf", { n: i + 1 })}
                      value={w.start}
                      onChange={(e) => change(i, { start: e.target.value })}
                    />
                  </td>
                  <td>
                    <input
                      type="time"
                      required
                      aria-label={t("maintenance.endOf", { n: i + 1 })}
                      value={w.end}
                      onChange={(e) => change(i, { end: e.target.value })}
                    />
                  </td>
                  <td>
                    <button
                      type="button"
                      className="small secondary"
                      onClick={() =>
                        setWindows((ws) => ws.filter((_, j) => j !== i))
                      }
                    >
                      {t("maintenance.remove")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted small">{t("maintenance.midnight")}</p>
      <div className="actions">
        <button
          type="button"
          className="secondary"
          onClick={() =>
            setWindows((ws) => [
              ...ws,
              { days: [6], start: "01:30", end: "03:00" },
            ])
          }
        >
          {t("maintenance.add")}
        </button>
      </div>
      <div className="row">
        <label>
          {t("maintenance.pauseUntil")}
          <input
            type="datetime-local"
            value={pause}
            onChange={(e) => setPause(e.target.value)}
          />
        </label>
        {pause && (
          <button
            type="button"
            className="secondary small align-end"
            onClick={() => setPause("")}
          >
            {t("maintenance.endPause")}
          </button>
        )}
      </div>
      <p className="muted small">{t("maintenance.pauseHelp")}</p>
      <NoticeBar notice={notice} />
      <div className="actions">
        <button type="submit" disabled={busy}>
          {t("maintenance.save")}
        </button>
      </div>
    </form>
  );
}

/** Settings → Storage: weekly windows (and a one-off pause) without jobs on the repository. */
export function StorageMaintenanceSection() {
  const { t } = useTranslation();
  const [load, reload] = useLoad<StorageMaintenance>(
    () => api.storageMaintenance(),
    [],
  );
  return (
    <section className="card stack" aria-labelledby="maintenance-title">
      <h2 id="maintenance-title">{t("maintenance.title")}</h2>
      <p className="muted">{t("maintenance.help")}</p>
      <LoadView load={load} reload={reload}>
        {(m) => (
          <>
            {m.active_until && (
              <p role="status" className="alert warn">
                {t("maintenance.activeUntil", {
                  date: formatDate(m.active_until),
                })}
              </p>
            )}
            <Form initial={m} onSaved={reload} />
          </>
        )}
      </LoadView>
    </section>
  );
}
