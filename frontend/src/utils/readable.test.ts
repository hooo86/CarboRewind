import { beforeAll, describe, expect, it } from "vitest";

import type { FeedItem } from "../api/types";
import i18n from "../i18n";
import { describeCron } from "./cron";
import { explainError } from "./errors";
import { groupNotifications } from "./notifications";

beforeAll(async () => {
  await i18n.changeLanguage("en");
});

describe("schedules in words", () => {
  it.each([
    ["*/15 * * * *", "every 15 minutes"],
    ["* * * * *", "every minute"],
    ["5 * * * *", "every hour, at minute 05"],
    ["0 */6 * * *", "every 6 hours, at minute 00"],
    ["20 2 * * *", "every day at 02:20"],
    ["20 2,14 * * *", "every day at 02:20, 14:20"],
    ["0 1 * * 1-5", "Monday, Tuesday, Wednesday, Thursday, Friday at 01:00"],
    ["0 1 * * 0-7", "every day at 01:00"],
    ["30 3 * * 7", "Sunday at 03:30"],
    ["0 2 1 * *", "day 1 of each month at 02:00"],
  ])("%s", (cron, text) => {
    expect(describeCron(cron, i18n.t)).toBe(text);
  });

  it.each([
    "*/45 * * * *", // 0 and 45 of each hour: not every 45 minutes
    "*/0 * * * *",
    "*/15 8-18 * * *",
    "0 */5 * * *",
    "0 */2 * * 1",
    "0 1 1 1 *",
    "0 1 1 * 1",
    "0 1 1-7 * *",
    "0 1 * * mon",
    "0,30 1 * * *",
    "0 8-10 * * *",
    "0 1 * *",
    "",
  ])("leaves %s as it is", (cron) => {
    expect(describeCron(cron, i18n.t)).toBeNull();
  });
});

describe("errors in words", () => {
  it.each([
    [
      "client.BAD_RESPONSE: non-JSON answer to Sync (HTTP 502): '<html> <head>",
      /Carbonio did not answer/,
    ],
    ["ApiError('HTTP 500: Internal Server Error')", /CarboRewind server/],
    ["service.AUTH_EXPIRED: auth credentials have expired", /expired/],
    ["IMAP authentication failed for ana@x.test", /login of ana@x\.test/],
    ["cannot connect to old.x.test:993: timed out", /connect to old\.x\.test/],
    ["1 message(s) not copied", /1 message was not copied/],
    ["54 item(s) not replicated", /54 items were not replayed/],
    ["IntegrityError('authentication failed')", /Unreadable data/],
    ["manifest manifests/a/b.json not found", /reference backup/],
    ["ReadTimeout('')", /No answer in time/],
    ["x".repeat(200), /Unexpected error/],
    ["Traceback (most recent call last): boom", /Unexpected error/],
  ])("%s", (raw, text) => {
    const shown = explainError(raw, i18n.t);
    expect(shown.text).toMatch(text);
    expect(shown.detail).toBe(raw); // nothing is lost
  });

  it("shows a short unknown message as it is", () => {
    expect(explainError("mailbox is locked", i18n.t)).toEqual({
      text: "mailbox is locked",
      detail: null,
    });
  });
});

describe("notifications about the same thing", () => {
  let id = 1000;
  const item = (event: string, subject: string, at: string): FeedItem => ({
    id: id--,
    event,
    category: "alert",
    severity: event === "service_up" ? "ok" : "critical",
    subject,
    body: "",
    channels: ["email"],
    delivered: true,
    created_at: `2026-12-25T${at}:00Z`,
  });
  const down = (s: string, at: string) =>
    item("service_down", `Service down: ${s}`, at);
  const up = (s: string, at: string) =>
    item("service_up", `Service up: ${s}`, at);

  it("makes one entry of a restart", () => {
    const [restart, ...others] = groupNotifications([
      up("port:mta", "17:42"),
      up("port:lmtp", "17:42"),
      item("ip_blocked", "Blocked: 203.0.113.9", "17:41"),
      down("port:mta", "17:41"),
      down("port:lmtp", "17:39"),
      up("port:lmtp", "17:10"), // another incident
    ]);
    expect(restart?.items).toHaveLength(4);
    expect(restart?.services).toEqual({
      all: ["port:mta", "port:lmtp"],
      down: [],
    });
    expect(others.map((g) => g.items.length)).toEqual([1, 1]);
    expect(others[1]?.services).toBeUndefined();
  });

  it("names the services still down", () => {
    const [group] = groupNotifications([
      up("port:mta", "17:42"),
      down("port:mta", "17:41"),
      down("port:lmtp", "17:39"),
    ]);
    expect(group?.services?.down).toEqual(["port:lmtp"]);
  });

  it("groups the hourly reminders, never two different addresses", () => {
    const groups = groupNotifications([
      item("certificate_expiring", "Certificate: 9.8 days", "18:00"),
      item("certificate_expiring", "Certificate: 9.9 days", "17:00"),
      item("ip_blocked", "Blocked: 203.0.113.9", "16:50"),
      item("ip_blocked", "Blocked: 203.0.113.10", "16:49"),
      item("certificate_expiring", "Certificate: 10.0 days", "12:00"),
    ]);
    expect(groups.map((g) => g.items.length)).toEqual([2, 1, 1, 1]);
  });
});
