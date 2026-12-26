import type { FeedItem } from "../api/types";

/** Several notifications about the same thing, shown as one entry. ``items``: newest first. */
export interface NotificationGroup {
  latest: FeedItem;
  items: FeedItem[];
  /** Carbonio services stopped in this burst; ``down``: not up again since. */
  services?: { all: string[]; down: string[] };
}

const MINUTE = 60_000;
/** A restart of Carbonio stops and starts its services within a few minutes. */
const RESTART_GAP = 15 * MINUTE;
/** The reminders are hourly. */
const REMINDER_GAP = 90 * MINUTE;

const isService = (n: FeedItem) => /^service_(down|up)$/.test(n.event);

/** Reminders whose figure changes each time ("expires in 9.9 days"). Elsewhere a number may
 * be an address or an account: two different things. */
const REMINDER = /certificate|storage|disk|logs|mail_queue|quota|replica/;

/** Same event about the same thing. */
function keyOf(n: FeedItem): string {
  if (isService(n)) return "service";
  const subject = REMINDER.test(n.event)
    ? n.subject.replace(/\d+/g, "#")
    : n.subject;
  return `${n.event}|${subject}`;
}

/** "[CarboRewind] Service Carbonio arrêté : port:mta" → "port:mta". */
const serviceOf = (n: FeedItem) => /: (\S+)$/.exec(n.subject)?.[1] ?? n.subject;

/** ``items``: newest first, as the server sends them. */
export function groupNotifications(items: FeedItem[]): NotificationGroup[] {
  const groups: NotificationGroup[] = [];
  const open = new Map<string, NotificationGroup>();
  for (const n of items) {
    const key = keyOf(n);
    const group = open.get(key);
    const oldest = group?.items.at(-1);
    const gap = oldest
      ? new Date(oldest.created_at).getTime() - new Date(n.created_at).getTime()
      : Infinity;
    if (group && gap <= (isService(n) ? RESTART_GAP : REMINDER_GAP)) {
      group.items.push(n);
      continue;
    }
    const created = { latest: n, items: [n] };
    groups.push(created);
    open.set(key, created);
  }
  for (const g of groups) {
    if (!isService(g.latest) || g.items.length < 2) continue;
    const last = new Map<string, string>(); // service → its last event
    for (const n of g.items)
      if (!last.has(serviceOf(n))) last.set(serviceOf(n), n.event);
    g.services = {
      all: [...last.keys()],
      down: [...last].filter(([, e]) => e === "service_down").map(([s]) => s),
    };
  }
  return groups;
}
