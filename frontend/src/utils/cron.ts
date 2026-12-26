import type { TFunction } from "i18next";

const pad = (n: string) => n.padStart(2, "0");

/** Each day of a cron field ("1,3", "1-5"), Sunday being 0; null when it is something else. */
function days(field: string): number[] | null {
  const found: number[] = [];
  for (const part of field.split(",")) {
    const m = /^([0-7])(?:-([0-7]))?$/.exec(part);
    if (!m) return null;
    const last = Number(m[2] ?? m[1]);
    for (let d = Number(m[1]); d <= last; d++) found.push(d % 7);
  }
  return found.length ? [...new Set(found)] : null;
}

/** "Every 15 minutes", "every day at 01:00"… for a usual schedule; null for any other, whose
 * expression is then shown as it is. */
export function describeCron(cron: string, t: TFunction): string | null {
  const fields = cron.trim().split(/\s+/);
  if (fields.length !== 5) return null;
  const [minute = "", hour = "", dom = "", month = "", dow = ""] = fields;
  if (month !== "*") return null;
  const everyDay = dom === "*" && dow === "*";
  const step = /^\*\/(\d{1,2})$/.exec(minute);
  if (minute === "*" || step) {
    const n = Number(step?.[1] ?? 1);
    // "*/45" restarts at each hour: it is not "every 45 minutes".
    if (hour !== "*" || !everyDay || n < 1 || 60 % n) return null;
    return t("cron.minutes", { count: n });
  }
  if (!/^\d{1,2}$/.test(minute)) return null;
  const hourStep = /^\*\/(\d{1,2})$/.exec(hour);
  if (hour === "*" || hourStep) {
    const n = Number(hourStep?.[1] ?? 1);
    if (!everyDay || n < 1 || 24 % n) return null;
    return t("cron.hours", { count: n, minute: pad(minute) });
  }
  if (!/^\d{1,2}(,\d{1,2})*$/.test(hour)) return null;
  const time = hour
    .split(",")
    .map((h) => `${pad(h)}:${pad(minute)}`)
    .join(", ");
  if (everyDay) return t("cron.daily", { time });
  if (dow === "*")
    return /^\d{1,2}$/.test(dom) ? t("cron.monthly", { dom, time }) : null;
  const list = dom === "*" ? days(dow) : null;
  if (!list) return null;
  if (list.length === 7) return t("cron.daily", { time });
  return t("cron.weekly", {
    days: list.map((d) => t(`days.${d}`)).join(", "),
    time,
  });
}
