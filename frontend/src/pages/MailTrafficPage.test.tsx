import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { MailOverview } from "../api/types";
import i18n from "../i18n";
import { fakeApi, user } from "../test/fakeApi";

const now = new Date().toISOString();

function first(list: HTMLElement[]): HTMLElement {
  const el = list.at(0);
  if (!el) throw new Error("missing");
  return el;
}
const overview: MailOverview = {
  period: "24h",
  since: now,
  totals: {
    sent_messages: 1234,
    sent_recipients: 5000,
    spam_sent: 6,
    spam_received: 80,
    spam_senders: 12,
  },
  top_senders: [
    {
      email: "ana@lnhc.dz",
      account_id: "a1",
      status: "locked",
      messages: 900,
      recipients: 4000,
      spam_sent: 6,
    },
    {
      email: "ben@lnhc.dz",
      account_id: "a2",
      status: "active",
      messages: 20,
      recipients: 30,
      spam_sent: 0,
    },
  ],
  spam_recipients: [{ email: "ben@lnhc.dz", count: 50 }],
  spam_senders: [
    {
      sender: "promo@spam.example",
      count: 40,
      ips: ["203.0.113.9"],
      last: now,
    },
  ],
  hourly: [
    {
      at: now,
      sent_messages: 900,
      sent_recipients: 4000,
      spam_received: 30,
      spam_sent: 6,
    },
    {
      at: now.replace(/T\d\d/, "T00"),
      sent_messages: 10,
      sent_recipients: 10,
      spam_received: 50,
      spam_sent: 0,
    },
  ],
  alerts: [
    {
      id: "al1",
      account_id: "a1",
      email: "ana@lnhc.dz",
      metric: "sent_messages_hour",
      value: 900,
      threshold: 200,
      window_start: now,
      action: "lock",
      created_at: now,
      acknowledged_at: null,
      account_status: "locked",
      blocked_ips: ["45.10.20.30"],
    },
    {
      id: "al2",
      account_id: "a2",
      email: "app@lnhc.dz",
      metric: "sent_messages_day",
      value: 110,
      threshold: 100,
      window_start: now,
      action: "lock",
      created_at: now,
      acknowledged_at: "2026-12-01T10:00:00Z",
      account_status: "active",
    },
  ],
  pending_actions: [
    { id: "p1", email: "ben@lnhc.dz", action: "lock", created_at: now },
  ],
  limits: {
    enabled: true,
    sent_messages_hour: 200,
    sent_recipients_hour: 0,
    sent_messages_day: 1000,
    sent_recipients_day: 0,
    spam_sent_day: 5,
    action: "lock",
    exempt: ["news@lnhc.dz"],
  },
  agents: [{ agent: "mail", log: "/var/log/carbonio.log", reported_at: now }],
};

function open(role = user("super_admin"), extra = {}, path = "/mail") {
  const calls = fakeApi({
    "GET /api/auth/me": role,
    "GET /api/mail/overview": overview,
    "PUT /api/mail/limits": (c: { body: unknown }) => ({ body: c.body }),
    "POST /api/mail/alerts/al1/ack": { status: 204, body: undefined },
    "POST /api/mail/accounts/a1/unlock": {
      id: "x1",
      action: "unlock",
      queued: true,
    },
    "POST /api/mail/accounts/a2/lock": {
      id: null,
      action: "lock",
      queued: false,
    },
    ...extra,
  });
  window.history.pushState({}, "", path);
  render(<App />);
  return calls;
}

beforeEach(async () => {
  await i18n.changeLanguage("en");
  vi.spyOn(window, "confirm").mockReturnValue(true);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("mail traffic page", () => {
  it("shows totals, alerts, top senders and spam", async () => {
    open();
    expect(await screen.findByText("1,234")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Mail traffic" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /Messages sent and spam/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Waiting for the agent: ben@lnhc.dz (lock)"),
    ).toBeInTheDocument();
    const alertRow = first(screen.getAllByText("Messages per hour")).closest(
      "tr",
    );
    expect(alertRow).not.toBeNull();
    expect(
      within(alertRow as HTMLElement).getByText("900 / 200"),
    ).toBeInTheDocument();
    expect(
      within(alertRow as HTMLElement).getByText("IPs blocked: 45.10.20.30"),
    ).toBeInTheDocument();
    expect(screen.getByText("promo@spam.example")).toBeInTheDocument();
    expect(screen.getByText("203.0.113.9")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "ana@lnhc.dz" }),
    ).toBeInTheDocument();
  });

  it("acknowledges, unlocks, locks and changes period", async () => {
    const calls = open();
    fireEvent.click(await screen.findByRole("button", { name: "Acknowledge" }));
    expect(await screen.findByText("Alert acknowledged.")).toBeInTheDocument();
    fireEvent.click(first(screen.getAllByRole("button", { name: "Unlock" })));
    expect(
      await screen.findByText(/Unlock of ana@lnhc.dz requested/),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Lock" }));
    expect(await screen.findByText(/already pending/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "7 days" }));
    await waitFor(() =>
      expect(calls.some((c) => c.url.includes("period=7d"))).toBe(true),
    );
  });

  it("edits the limits", async () => {
    const calls = open(user("super_admin"), {
      "GET /api/mail/limits": overview.limits,
    });
    fireEvent.click(
      await screen.findByRole("link", { name: "Sending limits" }),
    );
    fireEvent.change(await screen.findByLabelText("Recipients per hour"), {
      target: { value: "500" },
    });
    fireEvent.click(screen.getByLabelText(/Alert only/));
    fireEvent.change(screen.getByLabelText(/Exempted mailboxes/), {
      target: { value: "news@lnhc.dz\napp@lnhc.dz" },
    });
    expect(screen.queryByLabelText("for (days)")).toBeNull();
    fireEvent.click(screen.getByLabelText(/Also block the IP address/));
    fireEvent.change(screen.getByLabelText("for (days)"), {
      target: { value: "3" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
        ...overview.limits,
        sent_recipients_hour: 500,
        action: "alert",
        exempt: ["news@lnhc.dz", "app@lnhc.dz"],
        block_ips: true,
        block_days: 3,
      }),
    );
  });

  it("warns when nothing comes from the agent, and when limits are off", async () => {
    open(user("super_admin"), {
      "GET /api/mail/overview": {
        ...overview,
        agents: [],
        alerts: [],
        top_senders: [],
        spam_senders: [],
        spam_recipients: [],
        hourly: [],
        pending_actions: [],
        limits: { ...overview.limits, enabled: false },
      },
    });
    expect(
      await screen.findByText(/No statistics received from the agent/),
    ).toBeInTheDocument();
    expect(screen.getByText(/Sending limits are off/)).toBeInTheDocument();
    expect(screen.getByText("No alert.")).toBeInTheDocument();
  });

  it("is reserved to super administrators", async () => {
    open(user("domain_admin", "d1"));
    expect(
      await screen.findByText("Super-administrators only."),
    ).toBeInTheDocument();
  });
});

describe("security and spam origin", () => {
  it("lists blocked IPs and spam networks for the chosen period", async () => {
    const calls = open(
      user("super_admin"),
      {
        "GET /api/mail/security": {
          period: "24h",
          since: "2026-11-19T00:00:00Z",
          totals: { ips: 2, failed: 47, blocked: 1 },
          reported: true,
          ips: [
            {
              ip: "203.0.113.9",
              ptr: "mail-1.mx.spammer.co.uk",
              domain: "spammer.co.uk",
              failed_mailbox: 42,
              failed_smtp: 3,
              suspended: 2,
              last_suspended_at: "2026-11-18T10:00:00Z",
              recently_blocked: false,
              first_seen: "2026-11-18T08:00:00Z",
              last_seen: "2026-11-19T11:00:00Z",
              accounts: ["ana@lnhc.dz", "contact@lnhc.dz"],
            },
            {
              ip: "198.51.100.7",
              ptr: null,
              domain: null,
              failed_mailbox: 0,
              failed_smtp: 2,
              suspended: 0,
              last_suspended_at: null,
              recently_blocked: false,
              first_seen: "2026-11-19T08:00:00Z",
              last_seen: "2026-11-19T09:00:00Z",
              last_seen_exact: false,
              accounts: [],
            },
          ],
        },
        "GET /api/mail/spam-sources": {
          period: "24h",
          since: "2026-11-19T00:00:00Z",
          sources: [
            {
              domain: null,
              count: 4,
              ips: [{ ip: "192.0.2.55", ptr: null, count: 4 }],
              sender_domains: ["nowhere.example"],
            },
          ],
          sender_domains: [{ domain: "nowhere.example", count: 4 }],
        },
      },
      "/blocking?tab=ips",
    );
    const blocked = await screen.findByRole("region", {
      name: "Failed logins and blocked IPs",
    });
    expect(
      await within(blocked).findByText("mail-1.mx.spammer.co.uk"),
    ).toBeInTheDocument();
    expect(within(blocked).getByText("blocked 2 times")).toBeInTheDocument();
    const quiet = within(blocked)
      .getByText("198.51.100.7")
      .closest("tr") as HTMLElement;
    expect(within(quiet).getByText("not blocked")).toBeInTheDocument();
    // Nothing to unblock in Carbonio; it can still be blocked on the firewall.
    expect(
      within(quiet)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Block"]);
    expect(within(quiet).getByText(/between .* and /)).toBeInTheDocument();
    expect(
      within(blocked).getByText("42 webmail/IMAP · 3 SMTP"),
    ).toBeInTheDocument();
    expect(
      within(blocked).getByText("ana@lnhc.dz, contact@lnhc.dz"),
    ).toBeInTheDocument();
    expect(
      within(blocked).getByText(
        /2 address\(es\), 47 failed login\(s\), 1 blocked/,
      ),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Spam origin" }));
    const origin = await screen.findByRole("region", { name: "Spam origin" });
    expect(
      await within(origin).findByText("No reverse name"),
    ).toBeInTheDocument();
    expect(within(origin).getAllByText("nowhere.example")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "7 days" }));
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.url.startsWith("/api/mail/spam-sources") &&
            c.url.includes("period=7d"),
        ),
      ).toBe(true),
    );
  });

  it("shows the spam senders and blocks one", async () => {
    const calls = open(
      user("super_admin"),
      {
        "GET /api/mail/spam-sources": {
          period: "24h",
          since: "2026-11-19T00:00:00Z",
          sources: [
            {
              domain: "outlook.com",
              count: 22,
              ips: [{ ip: "52.102.160.4", ptr: "mail.outlook.com", count: 12 }],
              sender_domains: ["outlook.com", "bad.example"],
              senders: [
                { address: "promo@outlook.com", count: 15 },
                { address: "x@bad.example", count: 7 },
                { address: "<>", count: 3, recipients: ["ana@lnhc.dz"] },
              ],
            },
          ],
          sender_domains: [{ domain: "outlook.com", count: 15 }],
        },
        "GET /api/mail/blocklist": {
          revision: 1,
          entries: [
            {
              value: "@bad.example",
              kind: "domain",
              by: "admin",
              at: "2026-11-19T10:00:00Z",
              reason: "phishing",
            },
          ],
          agents: [
            {
              name: "mx1-mail",
              applied: true,
              status: {
                revision: 1,
                domains: ["lnhc.dz"],
                error: null,
                at: "2026-11-19T10:01:00Z",
              },
            },
          ],
        },
        "POST /api/mail/blocklist": { revision: 2, entries: [], agents: [] },
        "POST /api/mail/blocklist/remove": {
          revision: 3,
          entries: [],
          agents: [],
        },
      },
      "/blocking?tab=spam",
    );
    const origin = await screen.findByRole("region", { name: "Spam origin" });
    const row = (await within(origin).findByText("promo@outlook.com")).closest(
      "li",
    ) as HTMLElement;
    // A public provider: the address can be blocked, not the whole domain.
    expect(
      within(row).queryByRole("button", { name: "Block outlook.com" }),
    ).toBeNull();
    const bounce = within(origin)
      .getByText("<> non-delivery report")
      .closest("li") as HTMLElement;
    expect(within(bounce).getByText(/→ ana@lnhc.dz/)).toBeInTheDocument();
    expect(within(bounce).queryByRole("button")).toBeNull(); // <> cannot be blocked
    expect(within(origin).getByText(/backscatter/)).toBeInTheDocument();
    const other = within(origin)
      .getByText("x@bad.example")
      .closest("li") as HTMLElement;
    expect(await within(other).findByText("blocked")).toBeInTheDocument();
    fireEvent.click(within(row).getByRole("button", { name: "Block address" }));
    expect(
      await screen.findByText(
        /promo@outlook.com blocked: the agent applies it/,
      ),
    ).toBeInTheDocument();
    expect(
      calls.find((c) => c.method === "POST" && c.url === "/api/mail/blocklist")
        ?.body,
    ).toEqual({
      value: "promo@outlook.com",
      reason: "from Spam origin",
      force: false,
    });

    fireEvent.click(screen.getByRole("tab", { name: "Blocked senders" }));
    const list = await screen.findByRole("region", { name: "Blocked senders" });
    await within(list).findByText("@bad.example");
    expect(within(list).getByText("@bad.example")).toBeInTheDocument();
    expect(
      within(list).getByText("mx1-mail: applied (lnhc.dz)."),
    ).toBeInTheDocument();
    const form = within(list).getByRole("form", { name: "Block" });
    fireEvent.change(within(form).getByLabelText("Address or domain"), {
      target: { value: "gmail.com" },
    });
    fireEvent.click(
      within(form).getByLabelText(/Block all of gmail.com anyway/),
    );
    fireEvent.click(within(form).getByRole("button", { name: "Block" }));
    await waitFor(() =>
      expect(
        calls
          .filter((c) => c.url === "/api/mail/blocklist" && c.method === "POST")
          .at(-1)?.body,
      ).toEqual({ value: "gmail.com", reason: null, force: true }),
    );
    fireEvent.click(within(list).getByRole("button", { name: "Unblock" }));
    expect(
      await screen.findByText("@bad.example unblocked."),
    ).toBeInTheDocument();
  });

  it("explains why nothing shows, and says when nothing is blocked", async () => {
    open(
      user("super_admin"),
      {
        "GET /api/mail/security": {
          period: "24h",
          since: "2026-11-19T00:00:00Z",
          totals: { ips: 0, failed: 0, blocked: 0 },
          reported: false,
          ips: [],
          log_status: "denied",
          log_path: "/opt/zextras/log/mailbox.log",
        },
      },
      "/blocking?tab=ips",
    );
    expect(
      await screen.findByText(
        /cannot read \/opt\/zextras\/log\/mailbox.log: add the carborewind user/,
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("No IP address blocked in the period."),
    ).toBeNull();
  });

  it("unblocks an IP and manages the trusted addresses", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    let trusted = ["192.168.8.0/24"];
    const posted: unknown[] = [];
    const security = (blocked: boolean) => ({
      period: "24h",
      since: "2026-11-19T00:00:00Z",
      totals: { ips: 1, failed: 12, blocked: blocked ? 1 : 0 },
      reported: true,
      log_status: "ok",
      ips: [
        {
          ip: "203.0.113.9",
          ptr: null,
          domain: null,
          failed_mailbox: 12,
          failed_smtp: 0,
          suspended: blocked ? 1 : 0,
          last_suspended_at: blocked ? new Date().toISOString() : null,
          recently_blocked: blocked,
          blocked_until: blocked
            ? new Date(Date.now() + 10 * 60_000).toISOString()
            : null,
          first_seen: "2026-11-19T08:00:00Z",
          last_seen: "2026-11-19T11:00:00Z",
          accounts: [],
          trusted: false,
          pending: posted.length ? "trust" : null,
        },
      ],
    });
    open(
      user("super_admin"),
      {
        "GET /api/mail/security": () => ({ body: security(true) }),
        "GET /api/mail/login-filter": () => ({
          body: {
            config: {
              safe_ips: trusted,
              max_failed: 10,
              block_minutes: 15,
              task_minutes: 5,
              at: "2026-11-19T11:00:00Z",
            },
            actions: [],
          },
        }),
        "POST /api/mail/login-filter/trust": (c: { body: unknown }) => {
          posted.push(c.body);
          return {
            status: 202,
            body: { id: "i1", ip: "x", action: "trust", status: "pending" },
          };
        },
        "POST /api/mail/login-filter/untrust": (c: { body: unknown }) => {
          trusted = [];
          return {
            status: 202,
            body: {
              id: "i2",
              ip: (c.body as { ip: string }).ip,
              action: "untrust",
            },
          };
        },
      },
      "/blocking?tab=ips",
    );
    const panel = await screen.findByRole("region", {
      name: "Failed logins and blocked IPs",
    });
    expect(await within(panel).findByText(/until ~/)).toBeInTheDocument();
    fireEvent.click(
      within(panel).getByRole("button", { name: "Unblock 203.0.113.9" }),
    );
    expect(
      await within(panel).findByText(
        /will add 203.0.113.9 to the trusted addresses/,
      ),
    ).toBeInTheDocument();
    // Two questions: unblock, then restart the mailbox service (answered yes here).
    expect(posted).toEqual([{ ip: "203.0.113.9", restart_mailbox: true }]);
    expect(await within(panel).findByText("unblocking…")).toBeInTheDocument();

    const list = screen.getByRole("region", {
      name: "Trusted addresses (never blocked)",
    });
    expect(
      await within(list).findByText(
        /blocks an address after 10 failed logins, for 15 minutes/,
      ),
    ).toBeInTheDocument();
    fireEvent.change(
      within(list).getByLabelText("Add an address or a network"),
      {
        target: { value: "10.1.0.0/16" },
      },
    );
    fireEvent.click(
      within(list).getByLabelText(/Restart the mailbox service after adding/),
    );
    fireEvent.click(within(list).getByRole("button", { name: "Add" }));
    await waitFor(() =>
      expect(posted).toContainEqual({
        ip: "10.1.0.0/16",
        restart_mailbox: true,
      }),
    );
    fireEvent.click(
      within(list).getByRole("button", {
        name: "Remove 192.168.8.0/24 from the trusted addresses",
      }),
    );
    expect(
      await within(list).findByText("No trusted address."),
    ).toBeInTheDocument();
  });

  it("says when no IP was blocked", async () => {
    open(
      user("super_admin"),
      {
        "GET /api/mail/security": {
          period: "24h",
          since: "2026-11-19T00:00:00Z",
          totals: { ips: 0, failed: 0, blocked: 0 },
          reported: false,
          log_status: "ok",
          ips: [],
        },
      },
      "/blocking?tab=ips",
    );
    expect(
      await screen.findByText("No IP address blocked in the period."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("No failed login in the period."),
    ).toBeInTheDocument();
  });
});

it("shows today's limit, and the one of the alert when it was raised lower", async () => {
  open();
  const row = (await screen.findByText("app@lnhc.dz")).closest(
    "tr",
  ) as HTMLElement;
  expect(row).toHaveTextContent("110 / 1,000");
  expect(row).toHaveTextContent("limit when raised: 100");
  expect(row).toHaveTextContent("below today's limit");
  const first = screen
    .getAllByText("ana@lnhc.dz")
    .map((e) => e.closest("tr") as HTMLElement)
    .find((tr) => tr.textContent?.includes("900 / ")) as HTMLElement;
  expect(first).toHaveTextContent("900 / 200");
  expect(first).not.toHaveTextContent("limit when raised");
});
