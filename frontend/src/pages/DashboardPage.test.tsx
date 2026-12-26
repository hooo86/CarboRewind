import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import i18n from "../i18n";
import {
  DOMAIN_ID,
  dashboard,
  fakeApi,
  job,
  page,
  user,
} from "../test/fakeApi";

function open(role = user("super_admin"), extra = {}) {
  const calls = fakeApi({
    "GET /api/auth/me": role,
    "GET /api/dashboard": {
      ...dashboard,
      mail_used_bytes: 2000,
      mail_quota_bytes: 10000,
      mailboxes_nearly_full: 3,
      mailbox_alert_percent: 90,
      storage: [
        {
          agent: "mail",
          path: "/var/lib/carborewind/nas/repository",
          kind: "network",
          fstype: "cifs",
          source: "//nas1/backups",
          total_bytes: 1000,
          free_bytes: 500,
          mail_store: {
            path: "/opt/zextras",
            kind: "local",
            fstype: "ext4",
            source: null,
            total_bytes: 4000,
            free_bytes: 1000,
          },
          reported_at: "2026-11-19T10:00:00Z",
          replica: {
            path: "/var/lib/carborewind/copy02/repository",
            kind: "network",
            fstype: "cifs",
            source: "//nas2/copie02",
            total_bytes: 2000,
            free_bytes: 1500,
          },
        },
      ],
    },
    "GET /api/jobs": page([job()]),
    "GET /api/policies": [],
    "GET /api/domains": page([{ id: DOMAIN_ID, name: "lnhc.dz" }]),
    "POST /api/backups/all": {
      status: 202,
      body: { queued: 12, skipped_busy: 2, skipped_deleted: 0 },
    },
    ...extra,
  });
  window.history.pushState({}, "", "/");
  render(<App />);
  return calls;
}

/** Open one tab of the dashboard (its name may end with a badge). */
async function goTab(name: string) {
  fireEvent.click(
    await screen.findByRole("tab", { name: new RegExp(`^${name}`) }),
  );
}

beforeEach(async () => {
  await i18n.changeLanguage("en");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("dashboard", () => {
  it("links each figure to the list filtered on what it counts", async () => {
    open();
    const hrefs = () =>
      [...document.querySelectorAll("a")].map((a) => a.getAttribute("href"));
    await waitFor(() =>
      expect(hrefs()).toContain("/accounts?f=protected_24h:is:false"),
    );
    const all = hrefs();
    expect(all).toContain("/accounts?f=protected_24h:is:true");
    expect(all).toContain("/accounts?f=last_backup_at:not_set");
    expect(all).toContain("/jobs?status=failed&hours=24&unresolved=1");
    expect(all).toContain("/accounts?sort=used_bytes&order=desc");
    expect(all).toContain("/jobs");
  });

  it("shows copy 2 and starts a manual backup of a domain", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const calls = open();
    await goTab("Storage");
    expect(
      await screen.findByText("Copy 2 — //nas2/copie02"),
    ).toBeInTheDocument();
    await goTab("Overview");
    fireEvent.change(await screen.findByLabelText("Accounts"), {
      target: { value: DOMAIN_ID },
    });
    fireEvent.change(screen.getByLabelText("Type"), {
      target: { value: "full" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Start backup" }));
    expect(
      await screen.findByText(
        "12 backup(s) started (2 account(s) already running).",
      ),
    ).toBeInTheDocument();
    expect(calls.find((c) => c.url === "/api/backups/all")?.body).toEqual({
      backup_type: "full",
      domain_id: DOMAIN_ID,
    });
  });

  it("asks before starting, and reports errors", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const calls = open(user("super_admin"), {
      "POST /api/backups/all": { status: 500, body: { detail: "boom" } },
    });
    fireEvent.click(
      await screen.findByRole("button", { name: "Start backup" }),
    );
    expect(calls.some((c) => c.url === "/api/backups/all")).toBe(false);
    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole("button", { name: "Start backup" }));
    expect(await screen.findByText("Error: boom")).toBeInTheDocument();
  });

  it("hides the manual backup from viewers", async () => {
    open(user("viewer"));
    await waitFor(() => expect(screen.getByText(/Copy 2/)).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "Start backup" })).toBeNull();
  });

  it("warns when Carbonio services are down and shows the archive", async () => {
    open(user("super_admin"), {
      "GET /api/dashboard": {
        ...dashboard,
        services_down: ["amavis"],
        mail_queue_total: 120,
        archived_messages: 3,
        archived_bytes: 3 * 1024 ** 2,
        archived_removed_bytes: 2 * 1024 ** 2,
      },
    });
    expect(
      await screen.findByText(/Carbonio service\(s\) down: amavis/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Open monitoring" }),
    ).toHaveAttribute("href", "/monitoring");
    await goTab("Storage");
    expect(
      await screen.findByText("archived (3 messages, 2 MB freed)"),
    ).toBeInTheDocument();
  });

  it("shows the versions of CarboRewind and of the agents", async () => {
    open(user("super_admin"), {
      "GET /api/dashboard": {
        ...dashboard,
        server_version: {
          version: "1.0.0",
          commit: "abc1234",
          commit_date: "2026-12-13T10:30:00Z",
          installed_at: "2026-12-13T11:00:00Z",
        },
        agent_package: "1.0.0+202612131030.abc1234",
        agent_versions: [
          {
            agent: "mx1-mail",
            role: "primary",
            version: "1.0.0+202612131030.abc1234",
            release: "1.0.0",
            built: "2026-12-13 10:30",
            commit: "abc1234",
            up_to_date: true,
            last_seen: null,
            update_error: null,
          },
          {
            agent: "secours-vm",
            role: "standby",
            version: "0.1.0~dev202612101200+ff00aa1",
            release: "0.1.0~dev202612101200+ff00aa1",
            built: null,
            commit: null,
            up_to_date: false,
            last_seen: null,
            update_error: "signature does not verify",
          },
        ],
      },
    });
    await goTab("Security");
    const box = await screen.findByRole("region", { name: "Versions" });
    expect(box).toHaveTextContent("CarboRewind 1.0.0");
    expect(box).toHaveTextContent("build abc1234");
    expect(box).toHaveTextContent(/mx1-mail\s*main/);
    expect(box).toHaveTextContent("up to date");
    expect(box).toHaveTextContent("update failed");
    expect(box).toHaveTextContent("signature does not verify");
    expect(box).toHaveTextContent(
      "Package offered to the agents: 1.0.0+202612131030.abc1234",
    );
  });

  it("shows the HTTPS certificate of CarboRewind and asks for a renewal", async () => {
    const calls = open(user("super_admin"), {
      "GET /api/monitoring/server-certificate": {
        mode: "cloudflare",
        server_name: "carborewind.lnhc.dz",
        public_name: "carborewind.lnhc-dz.com",
        checked_at: "2026-12-13T10:00:00Z",
        severity: "warning",
        certificates: [
          {
            role: "public",
            name: "carborewind.lnhc-dz.com",
            kind: "cloudflare",
            alert_days: 21,
            error: null,
            certificate: {
              subject: "carborewind.lnhc-dz.com",
              issuer: "E6",
              issuer_org: "Let's Encrypt",
              names: ["carborewind.lnhc-dz.com"],
              not_before: "2026-10-01T00:00:00Z",
              not_after: "2026-12-30T00:00:00Z",
              days_left: 16.4,
              serial: "abc",
            },
          },
        ],
        carbonio: [
          {
            agent: "mx1-mail",
            agent_id: "a1",
            role: "primary",
            name: "mail.lnhc-dz.com",
            alert_days: 30,
            days_left: 62.3,
            checked_at: "2026-12-13T09:00:00Z",
            issuer: "R11",
            self_signed: false,
            not_after: "2027-02-14T00:00:00Z",
            error: null,
            renew_enabled: true,
            last_result: {
              at: "2026-12-01T03:00:00Z",
              ok: true,
              renewed: true,
              dry_run: false,
              error: null,
            },
          },
        ],
        carbonio_severity: "ok",
        acme: {
          staging: false,
          last_success: "2026-10-01T00:00:00Z",
          next_check: "2026-12-13T22:00:00Z",
          last_attempt: {
            id: "a",
            at: "2026-12-13T10:00:00Z",
            reason: "auto",
            ok: false,
            renewed: false,
            forced: false,
            error: "certbot exited with 1",
          },
          output: "Error determining zone_id: 9109 Invalid access token",
          domain: "carborewind.lnhc-dz.com",
        },
        renew_pending: null,
      },
      "POST /api/monitoring/server-certificate/renew": {
        status: 202,
        body: { at: "2026-12-13T10:01:00Z" },
      },
    });
    await goTab("Security");
    const box = await screen.findByRole("region", {
      name: "HTTPS certificates",
    });
    expect(box).toHaveTextContent("needs attention");
    expect(box).toHaveTextContent("Let's Encrypt through Cloudflare");
    expect(box).toHaveTextContent(
      /carborewind\.lnhc-dz\.com\s*public name \(browsers\) · Let's Encrypt\s*16 day\(s\)/,
    );
    expect(box).not.toHaveTextContent("carborewind.lnhc.dz");
    expect(box).toHaveTextContent(
      /mail\.lnhc-dz\.com\s*Carbonio · mx1-mail · automatic renewal\s*62 day\(s\)/,
    );
    expect(box).toHaveTextContent("R11");
    expect(box).toHaveTextContent(/Last renewal.*certificate renewed/);
    expect(
      within(box).getByRole("link", { name: "Renew or test →" }),
    ).toHaveAttribute("href", "/monitoring");
    expect(box).toHaveTextContent("certbot exited with 1");
    expect(box).toHaveTextContent("Invalid access token");
    fireEvent.click(within(box).getByLabelText("Force a new certificate"));
    fireEvent.click(within(box).getByRole("button", { name: "Renew now" }));
    await waitFor(() =>
      expect(
        calls.find(
          (c) =>
            c.method === "POST" && c.url.includes("server-certificate/renew"),
        )?.body,
      ).toEqual({ force: true }),
    );
  });

  it("renews the local CA certificate from the interface too", async () => {
    const calls = open(user("super_admin"), {
      "GET /api/monitoring/server-certificate": {
        mode: "local_ca",
        server_name: "carborewind.lnhc.dz",
        public_name: null,
        checked_at: "2026-12-13T10:00:00Z",
        severity: "ok",
        certificates: [
          {
            role: "server",
            name: "carborewind.lnhc.dz",
            kind: "local_ca",
            alert_days: 21,
            error: null,
            certificate: {
              subject: "carborewind.lnhc.dz",
              issuer: "CarboRewind local CA (carborewind.lnhc.dz)",
              issuer_org: null,
              names: ["carborewind.lnhc.dz"],
              not_before: "2026-12-01T00:00:00Z",
              not_after: "2029-02-26T10:15:00Z",
              days_left: 805.2,
              serial: "def",
            },
          },
        ],
        acme: {
          domain: null,
          staging: false,
          last_success: null,
          next_check: null,
          last_attempt: null,
          output: null,
        },
        renew_pending: null,
      },
      "POST /api/monitoring/server-certificate/renew": {
        status: 202,
        body: { at: "2026-12-13T10:01:00Z" },
      },
    });
    await goTab("Security");
    const box = await screen.findByRole("region", {
      name: "HTTPS certificates",
    });
    expect(box).toHaveTextContent(
      "Local certificate authority (automatic renewal)",
    );
    fireEvent.click(within(box).getByRole("button", { name: "Renew now" }));
    await waitFor(() =>
      expect(
        calls.find(
          (c) =>
            c.method === "POST" && c.url.includes("server-certificate/renew"),
        )?.body,
      ).toEqual({ force: false }),
    );
    expect(
      await within(box).findByText("Renewal requested."),
    ).toBeInTheDocument();
  });

  it("warns when a server address is blacklisted", async () => {
    open(user("super_admin"), {
      "GET /api/dashboard": {
        ...dashboard,
        blacklisted: ["203.0.113.10 (bl.spamcop.net)"],
      },
    });
    expect(
      await screen.findByText(
        /Server address\(es\) blacklisted: 203.0.113.10 \(bl.spamcop.net\)/,
      ),
    ).toBeInTheDocument();
  });

  it("warns about mail stuck in the queue for more than 24 hours", async () => {
    open(user("super_admin"), {
      "GET /api/dashboard": {
        ...dashboard,
        stuck_mail: {
          count: 3,
          oldest: "2026-11-17T08:00:00Z",
          queues: ["deferred"],
          partial: true,
          agents: ["mx1"],
        },
      },
    });
    const banner = await screen.findByText(
      /At least 3 messages stuck in the mail queue for more than 24 h/,
    );
    expect(
      within(banner).getByRole("link", { name: "See the mail queue" }),
    ).toHaveAttribute("href", "/monitoring");
  });

  it("warns when a Carbonio disk is nearly full or its logs too big", async () => {
    open(user("super_admin"), {
      "GET /api/dashboard": {
        ...dashboard,
        server_disk_alerts: [
          {
            agent: "secours-vm",
            pct: 96,
            free: 40 * 1024 ** 3,
            total: 1000 * 1024 ** 3,
            log_bytes: 809 * 1024 ** 3,
            disk: true,
            logs: true,
            largest: "mailbox.log",
            largest_bytes: 700 * 1024 ** 3,
          },
        ],
      },
    });
    const banner = await screen.findByText(
      /Carbonio's disk on secours-vm is 96% full/,
    );
    expect(banner).toHaveTextContent(/largest: mailbox\.log/);
    expect(
      within(banner).getByRole("link", { name: "What to do" }),
    ).toHaveAttribute(
      "href",
      "/documentation#monitoring--disque-des-serveurs-carbonio",
    );
  });

  it("shows the Carbonio CE update as a widget that opens on click", async () => {
    open(user("super_admin"), {
      "GET /api/dashboard": {
        ...dashboard,
        carbonio_versions_differ: true,
        carbonio_servers: [
          {
            agent: "mx1",
            role: "primary",
            core_version: "4.0.18",
            available: 2,
            packages: [
              {
                name: "carbonio-appserver",
                installed: "4.0.18",
                candidate: "4.0.20",
              },
              {
                name: "carbonio-core",
                installed: "4.0.18",
                candidate: "4.0.19",
              },
            ],
            changes: [
              {
                name: "carbonio-appserver",
                candidate: "4.0.20",
                text: "* New: share calendars with external users",
              },
            ],
            lists_at: "2026-11-19T06:00:00Z",
            checked_at: "2026-11-19T10:00:00Z",
            error: null,
          },
          {
            agent: "mx-standby",
            role: "standby",
            core_version: "4.0.17",
            available: 0,
            packages: [],
            changes: [],
            lists_at: null,
            checked_at: "2026-11-19T10:00:00Z",
            error: null,
          },
        ],
      },
    });
    expect(
      await screen.findByRole("tab", { name: "Carbonio update 2" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Carbonio CE update available" }),
    ).toBeNull(); // no longer above the tabs
    await goTab("Carbonio update");
    const widget = await screen.findByRole("region", {
      name: "Carbonio CE update available",
    });
    expect(
      within(widget).getByText(/2 packages on mx1 \(main\)/),
    ).toBeInTheDocument();
    expect(
      within(widget).getByText(/run different versions of Carbonio/),
    ).toBeInTheDocument();
    // Details open from the start in the tab.
    expect(
      within(widget).getByRole("button", { name: /Hide details/ }),
    ).toBeInTheDocument();
    expect(
      within(widget).getByRole("table", { name: "Packages to update on mx1" }),
    ).toBeInTheDocument();
    expect(within(widget).getByText("carbonio-core")).toBeInTheDocument();
    expect(
      within(widget).getByText(/share calendars with external users/),
    ).toBeInTheDocument();
    expect(within(widget).getByText("Up to date.")).toBeInTheDocument();
    expect(
      within(widget).getByRole("link", { name: "Update procedure" }),
    ).toHaveAttribute("href", "/documentation#carbonio-update");
  });
});

const security = {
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
      suspended: 1,
      last_suspended_at: "2026-11-19T10:00:00Z",
      recently_blocked: true,
      first_seen: "2026-11-19T08:00:00Z",
      last_seen: "2026-11-19T11:00:00Z",
      accounts: ["ana@lnhc.dz"],
    },
  ],
};
const spam = {
  period: "24h",
  since: "2026-11-19T00:00:00Z",
  sources: [
    {
      domain: "spammer.co.uk",
      count: 12,
      ips: [{ ip: "203.0.113.9", ptr: "mail-1.mx.spammer.co.uk", count: 7 }],
      sender_domains: ["deals.example"],
    },
  ],
  sender_domains: [{ domain: "deals.example", count: 5 }],
};

describe("customizable dashboard", () => {
  it("warns while Carbonio blocks an IP", async () => {
    open(user("super_admin"), {
      "GET /api/me/dashboard": { widgets: [] },
      "GET /api/mail/security": {
        ...security,
        ips: [
          { ...security.ips[0], recently_blocked: true, trusted: false },
          {
            ...security.ips[0],
            ip: "198.51.100.1",
            recently_blocked: true,
            trusted: true,
          },
        ],
      },
    });
    expect(
      await screen.findByText(
        /Carbonio is blocking an IP address after failed logins: 203.0.113.9\./,
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "See the blocked IPs" }),
    ).toHaveAttribute("href", "/blocking?tab=ips");
  });

  it("points to failed logins when the widget only shows blocked IPs", async () => {
    open(user("super_admin"), {
      "GET /api/me/dashboard": {
        widgets: [
          {
            id: "b",
            type: "blocked_ips",
            size: "full",
            options: { only_blocked: true },
          },
        ],
      },
      "GET /api/mail/security": {
        ...security,
        totals: { ips: 2, failed: 34, blocked: 0 },
        ips: [],
        log_status: "ok",
      },
    });
    await goTab("Security");
    expect(
      await screen.findByText(
        /2 addresses failed to log in without being blocked/,
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "See them" })).toHaveAttribute(
      "href",
      "/blocking?tab=ips",
    );
  });

  it("shows the HTTP status when an error has no detail", async () => {
    open(user("super_admin"), {
      "GET /api/me/dashboard": {
        widgets: [{ id: "p", type: "policies", size: "full", options: {} }],
      },
      "GET /api/policies": { status: 500, body: {} },
    });
    await goTab("Backups");
    expect(await screen.findByText(/HTTP 500|status 500/)).toBeInTheDocument();
  });

  it("shows the default widgets, with blocked IPs and spam origin for admins", async () => {
    open(user("super_admin"), {
      "GET /api/me/dashboard": { widgets: null },
      "GET /api/mail/security": security,
      "GET /api/mail/spam-sources": spam,
    });
    expect(
      await screen.findByRole("region", { name: "Key figures" }),
    ).toBeInTheDocument();
    await goTab("Security");
    const blocked = await screen.findByRole("region", {
      name: "Blocked IPs and failed logins",
    });
    expect(await within(blocked).findByText("203.0.113.9")).toBeInTheDocument();
    expect(within(blocked).getByText("blocked")).toBeInTheDocument();
    expect(
      within(blocked).getByRole("button", { name: "Unblock 203.0.113.9" }),
    ).toBeInTheDocument(); // the action exists in the half-width widget too
    const origin = screen.getByRole("region", { name: "Spam origin" });
    expect(
      await within(origin).findByText("spammer.co.uk"),
    ).toBeInTheDocument();
  });

  it("hides the security widgets from viewers", async () => {
    open(user("viewer"), { "GET /api/me/dashboard": { widgets: null } });
    expect(
      await screen.findByRole("region", { name: "Key figures" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Spam origin" })).toBeNull();
  });

  it("adds, edits, moves, removes widgets and saves the layout", async () => {
    let saved: unknown;
    const calls = open(user("super_admin"), {
      "GET /api/me/dashboard": {
        widgets: [
          {
            id: "kpis",
            type: "kpis",
            size: "full",
            options: { items: ["accounts", "failed"] },
          },
          { id: "jobs", type: "jobs", size: "full", options: { count: 5 } },
        ],
      },
      "PUT /api/me/dashboard": (c: { body: unknown }) => {
        saved = c.body;
        return { body: c.body };
      },
    });
    const figures = await screen.findByRole("region", { name: "Key figures" });
    expect(await within(figures).findByText("Accounts")).toBeInTheDocument();
    expect(within(figures).queryByText("Running jobs")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Customize" }));
    // Show one more figure, rename and narrow the jobs widget, move it up.
    fireEvent.click(within(figures).getByLabelText("Running jobs"));
    const jobs = screen.getByRole("region", { name: "Latest jobs" });
    fireEvent.change(within(jobs).getByLabelText("Title"), {
      target: { value: "Échecs" },
    });
    const failures = screen.getByRole("region", { name: "Échecs" });
    fireEvent.change(within(failures).getByLabelText("Filter"), {
      target: { value: "failed" },
    });
    fireEvent.click(
      within(failures).getByRole("button", { name: "Half width" }),
    );
    fireEvent.click(
      within(failures).getByRole("button", { name: "Move Échecs up" }),
    );
    // Add a scheduled-backups widget, then remove it again.
    fireEvent.change(screen.getByLabelText("Add a widget"), {
      target: { value: "policies" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "Remove Scheduled backups" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saved).toBeDefined());
    expect(saved).toEqual({
      widgets: [
        {
          id: "jobs",
          type: "jobs",
          size: "half",
          title: "Échecs",
          options: { count: 5, status: "failed" },
        },
        {
          id: "kpis",
          type: "kpis",
          size: "full",
          options: { items: ["accounts", "running", "failed"] },
        },
      ],
    });
    await waitFor(() =>
      expect(calls.some((c) => c.url.includes("status=failed"))).toBe(true),
    );
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
  });

  it("resets to the default layout", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    let saved: unknown = "untouched";
    open(user("viewer"), {
      "GET /api/me/dashboard": {
        widgets: [{ id: "jobs", type: "jobs", size: "full", options: {} }],
      },
      "PUT /api/me/dashboard": (c: { body: unknown }) => {
        saved = c.body;
        return { body: c.body };
      },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Customize" }));
    fireEvent.click(screen.getByRole("button", { name: "Default layout" }));
    await waitFor(() => expect(saved).toEqual({ widgets: null }));
    expect(
      await screen.findByRole("region", { name: "Key figures" }),
    ).toBeInTheDocument();
  });
});

describe("dashboard tabs, analytics and notification centre", () => {
  const analytics = (days: number) => ({
    days,
    org_unit_id: null,
    current: { succeeded: 99, failed: 1, partial: 2, success_rate: 99 },
    previous: { succeeded: 90, failed: 10, partial: 0, success_rate: 90 },
    avg_duration_s: 14.2,
    throughput_bps: 148 * 1024 ** 2,
    growth_bytes: 5 * 1024 ** 3,
    stored_bytes: 122 * 1024 ** 3,
    volume: [
      { day: "2026-12-11", stored_bytes: 117 * 1024 ** 3 },
      { day: "2026-12-12", stored_bytes: 120 * 1024 ** 3 },
      { day: "2026-12-13", stored_bytes: 122 * 1024 ** 3 },
    ],
    entities: [
      {
        id: "dg",
        name: "Direction Générale",
        accounts: 184,
        used_bytes: 54 * 1024 ** 3,
        stored_bytes: 31 * 1024 ** 3,
        success_rate: 100,
        last_backup_at: "2026-12-13T21:38:00Z",
      },
    ],
    directions: [
      {
        id: "dg",
        name: "Direction Générale",
        accounts: 184,
        used_bytes: 0,
        stored_bytes: 0,
        success_rate: 100,
        last_backup_at: null,
      },
    ],
  });

  it("shows the trends and filters them by period and direction", async () => {
    const calls = open(user("super_admin"), {
      "GET /api/dashboard/analytics": (c: { url: string }) => ({
        body: analytics(
          Number(new URL(c.url, "http://x").searchParams.get("days") ?? 30),
        ),
      }),
    });
    await goTab("Analytics");
    expect(await screen.findByText("99 %")).toBeInTheDocument();
    expect(screen.getByText("+9 % vs previous period")).toBeInTheDocument();
    expect(screen.getByText("148 MB/s")).toBeInTheDocument();
    expect(screen.getByText("14.2 s")).toBeInTheDocument();
    const table = screen.getByRole("table");
    expect(within(table).getByText("Direction Générale")).toBeInTheDocument();
    expect(within(table).getByText("184")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "7 days" }));
    await waitFor(() =>
      expect(calls.some((c) => c.url.includes("days=7"))).toBe(true),
    );
    fireEvent.change(screen.getByLabelText("Direction"), {
      target: { value: "dg" },
    });
    await waitFor(() =>
      expect(calls.some((c) => c.url.includes("org_unit_id=dg"))).toBe(true),
    );
    expect(window.location.search).toBe("?tab=analytics");
  });

  it("tells when a storage maintenance holds the backups", async () => {
    open(user("super_admin"), {
      "GET /api/dashboard": {
        ...dashboard,
        maintenance_until: "2026-12-20T02:00:00Z",
      },
    });
    const banner = await screen.findByText(/Storage maintenance until/);
    expect(banner).toHaveTextContent(/backups, restores and copy 2 wait/);
    expect(
      within(banner).getByRole("link", { name: "Storage maintenance" }),
    ).toHaveAttribute("href", "/settings?tab=storage");
  });

  it("lists the Carbonio services in two columns with the queue and the certificate", async () => {
    const calls = open(user("super_admin"), {
      "GET /api/monitoring/overview": {
        settings: { mail_queue_alert: 200 },
        services: [
          {
            agent: "mx1-mail",
            agent_id: "a1",
            checked_at: "2026-12-15T18:54:00Z",
            stale: false,
            services: [
              { name: "mta:milter", ok: true, source: "mta" },
              { name: "port:ldap", ok: true, source: "port", port: 389 },
              { name: "amavis", ok: false, source: "carbonio" },
            ],
            down: ["amavis"],
            queue: { deferred: 3, active: 0 },
            queue_total: 3,
            errors: [],
            certificate: {
              name: "mail.example.org",
              alert_days: 21,
              days_left: 19.4,
              checked_at: "2026-12-15T18:20:00Z",
              certificates: [],
              renew_enabled: true,
              renew_days: 30,
            },
          },
        ],
      },
      "GET /api/monitoring/queue": [],
      "POST /api/monitoring/cert-renew": { ok: true },
    });
    await goTab("Services & queue");
    const card = await screen.findByRole("region", {
      name: /^mx1-mail, report of/,
    });
    const row = (name: string) =>
      within(card).getByText(name, { selector: ".svc-name" }).closest("li");
    expect(row("Postfix: milter")).toHaveTextContent("OK");
    expect(row("port ldap")).toHaveTextContent("389running");
    expect(row("amavis")).toHaveTextContent("stopped");
    expect(within(card).getByText("2 / 3 up")).toHaveClass("bad");
    expect(within(card).getByText("3 messages")).toBeInTheDocument();
    expect(within(card).getByText("Expires in 19 days.")).toHaveClass("warn");
    fireEvent.click(within(card).getByRole("button", { name: "Renew now" }));
    await waitFor(() =>
      expect(
        calls.some((c) => c.url.includes("/api/monitoring/cert-renew")),
      ).toBe(true),
    );
    expect(window.location.search).toBe("?tab=services");
  });

  const standby = {
    agent: "mx2",
    state: "failing",
    level: "bad",
    accounts: 877,
    synced: 844,
    failed: 33,
    behind: 422,
    lag_seconds: 19 * 3600,
    last_applied_at: new Date().toISOString(),
  };

  it("shows the standby server and what is wrong with it", async () => {
    open(user("super_admin"), {
      "GET /api/dashboard": { ...dashboard, standby },
      // A saved layout does not hide it.
      "GET /api/me/dashboard": { widgets: [] },
    });
    const card = await screen.findByRole("region", { name: "Standby server" });
    expect(within(card).getByText("mailboxes failing")).toHaveClass("bad");
    expect(within(card).getByText("844 / 877")).toBeInTheDocument();
    expect(within(card).getByText("19 hours")).toBeInTheDocument();
    expect(within(card).getByText("33")).toHaveClass("bad-text");
    expect(within(card).getByRole("link")).toHaveAttribute("href", "/standby");
    const alert = screen.getByText(/33 failing mailboxes/);
    expect(alert).toHaveTextContent("Standby server mx2");
    expect(alert).toHaveTextContent("delay: 19 hours");
    expect(alert).toHaveClass("error");
    expect(
      within(alert).getByRole("link", { name: "Open the standby server" }),
    ).toHaveAttribute("href", "/standby");
  });

  it.each([
    ["late", "warn", /mx2 is 19 hours behind/, "late"],
    ["paused", "bad", /Replication to the standby server mx2/, "stopped"],
    ["silent", "bad", /mx2 no longer answers/, "no signal"],
  ])("says when the standby is %s", async (state, level, text, label) => {
    open(user("viewer"), {
      "GET /api/dashboard": {
        ...dashboard,
        standby: {
          ...standby,
          state,
          level,
          failed: 0,
          last_applied_at: null,
        },
      },
    });
    const alert = await screen.findByText(text);
    expect(alert).toHaveClass(level === "bad" ? "error" : "warn");
    const card = screen.getByRole("region", { name: "Standby server" });
    expect(within(card).getByText(label)).toHaveClass(level);
    // Its page is for the super administrators: no link for the others.
    expect(within(alert).queryByRole("link")).toBeNull();
    expect(within(card).queryByRole("link")).toBeNull();
  });

  it("does not raise an alert for a standby up to date", async () => {
    open(user("super_admin"), {
      "GET /api/dashboard": {
        ...dashboard,
        standby: {
          ...standby,
          state: "ok",
          level: "ok",
          failed: 0,
          lag_seconds: 0,
        },
      },
    });
    const card = await screen.findByRole("region", { name: "Standby server" });
    expect(within(card).getAllByText("up to date")).toHaveLength(2);
    expect(
      screen.queryByRole("link", { name: "Open the standby server" }),
    ).toBeNull();
  });

  it("explains the volume written and the space used on the NAS", async () => {
    open();
    expect(
      await screen.findByRole("link", { name: /Stored data/ }),
    ).toHaveTextContent("500 B used on the NAS");
    await goTab("Storage");
    const note = await screen.findByText(/written in all by the backups/);
    expect(note).toHaveTextContent("Used on the NAS: 500 B");
  });

  it("groups the notifications of a restart into one entry", async () => {
    localStorage.removeItem("carborewind.notifications.seen");
    localStorage.removeItem("carborewind.notifications.read");
    const item = (id: number, event: string, service: string) => ({
      id,
      event,
      category: "alert",
      severity: event === "service_up" ? "ok" : "critical",
      subject: `Carbonio service: ${service}`,
      body: "x",
      channels: ["email"],
      delivered: true,
      created_at: `2026-12-13T21:${id}:00Z`,
    });
    open(user("super_admin"), {
      "GET /api/notifications/feed": {
        items: [
          item(25, "service_up", "port:mta"),
          item(24, "service_up", "port:lmtp"),
          item(23, "service_down", "port:mta"),
          item(22, "service_down", "port:lmtp"),
          { ...item(10, "service_down", "port:ldap"), created_at: "2026-12-13T09:10:00Z" },
          { ...item(9, "service_down", "port:imap"), created_at: "2026-12-13T09:09:00Z" },
        ],
      },
    });
    fireEvent.click(
      await screen.findByRole("button", { name: "Notifications — 2 unread" }),
    );
    const drawer = screen.getByRole("dialog", { name: "Notification centre" });
    const over = within(drawer).getByRole("button", {
      name: /2 services stopped, now up again/,
    });
    expect(over).toHaveTextContent("port:mta, port:lmtp");
    expect(over).toHaveTextContent("4 messages since");
    expect(over).not.toHaveTextContent("Critical");
    expect(
      within(drawer).getByRole("button", { name: /2 services down/ }),
    ).toHaveTextContent("Critical");
    fireEvent.click(over);
    // The whole group is read.
    expect(
      await screen.findByRole("button", { name: "Notifications — 1 unread" }),
    ).toBeInTheDocument();
  });

  it("leaves the recovered failures out of the figure and of its link", async () => {
    open(user("super_admin"), {
      "GET /api/dashboard": {
        ...dashboard,
        jobs_failed_24h: 2,
        jobs_recovered_24h: 12,
      },
    });
    const tile = await screen.findByRole("link", { name: /Failures < 24 h/ });
    expect(tile).toHaveTextContent("2");
    expect(tile).toHaveTextContent("12 failures already recovered");
    expect(tile).toHaveAttribute(
      "href",
      "/jobs?status=failed&hours=24&unresolved=1",
    );
  });

  it("does not call the security OK without two-factor authentication", async () => {
    open(user("super_admin"), {
      "GET /api/dashboard": { ...dashboard, admins_without_2fa: 2 },
    });
    fireEvent.click(
      await screen.findByRole("tab", { name: "Security & System 2" }),
    );
    const alert = await screen.findByText(
      /2 administrators have no two-factor authentication/,
    );
    expect(
      within(alert).getByRole("link", { name: "Turn on mine" }),
    ).toHaveAttribute("href", "/me");
    expect(
      within(alert).getByRole("link", { name: "See the access accounts" }),
    ).toHaveAttribute("href", "/users");
  });

  it("does not offer two-factor authentication to who already has it", async () => {
    open(
      { ...user("super_admin"), totp_enabled: true },
      {
        "GET /api/dashboard": { ...dashboard, admins_without_2fa: 1 },
      },
    );
    await goTab("Security & System");
    expect(
      await screen.findByText(/1 administrator has no two-factor/),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Turn on mine" })).toBeNull();
  });

  it("counts once a package waiting on both Carbonio servers", async () => {
    const server = (agent: string, role: string, names: string[]) => ({
      agent,
      role,
      core_version: "4.0.18",
      available: names.length,
      packages: names.map((name) => ({
        name,
        installed: "1",
        candidate: "2",
      })),
      changes: [],
      lists_at: null,
      checked_at: null,
      error: null,
    });
    open(user("super_admin"), {
      "GET /api/dashboard": {
        ...dashboard,
        carbonio_servers: [
          server("mx1", "primary", ["carbonio-core", "carbonio-mta"]),
          server("mx2", "standby", ["carbonio-core", "carbonio-mta"]),
        ],
      },
    });
    fireEvent.click(
      await screen.findByRole("tab", { name: "Carbonio update 2" }),
    );
    const widget = await screen.findByRole("region", {
      name: "Carbonio CE update available",
    });
    expect(widget).toHaveTextContent("2 packages to update on 2 servers");
    expect(
      within(widget).getByText(
        "carbonio-core 1 → 2 · carbonio-mta 1 → 2",
      ),
    ).toBeInTheDocument();
  });

  it("badges the failures and moves a widget to another tab", async () => {
    let saved: unknown;
    open(user("super_admin"), {
      "GET /api/dashboard": { ...dashboard, jobs_failed_24h: 6 },
      "GET /api/me/dashboard": {
        widgets: [{ id: "jobs", type: "jobs", size: "full", options: {} }],
      },
      "PUT /api/me/dashboard": (c: { body: unknown }) => {
        saved = c.body;
        return { body: c.body };
      },
    });
    expect(
      await screen.findByRole("tab", { name: "Backups & Jobs 6" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Latest jobs" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Customize" }));
    const jobs = screen.getByRole("region", { name: "Latest jobs" });
    fireEvent.change(within(jobs).getByLabelText("Tab"), {
      target: { value: "overview" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saved).toBeDefined());
    expect(saved).toEqual({
      widgets: [
        {
          id: "jobs",
          type: "jobs",
          size: "full",
          options: { tab: "overview" },
        },
      ],
    });
    expect(
      await screen.findByRole("region", { name: "Latest jobs" }),
    ).toBeInTheDocument();
  });

  it("lists the notifications, filters them and marks them read", async () => {
    localStorage.removeItem("carborewind.notifications.seen");
    localStorage.removeItem("carborewind.notifications.read");
    open(user("super_admin"), {
      "GET /api/notifications/feed": {
        items: [
          {
            id: 12,
            event: "job_failed",
            category: "job",
            severity: "critical",
            subject: "6 backups failed",
            body: "Direction Régionale Ouest",
            channels: ["email", "telegram"],
            delivered: true,
            created_at: "2026-12-13T21:26:00Z",
          },
          {
            id: 11,
            event: "certificate_renewed",
            category: "system",
            severity: "ok",
            subject: "HTTPS certificate renewed",
            body: "valid 89 more days",
            channels: ["email"],
            delivered: true,
            created_at: "2026-12-13T19:54:00Z",
          },
        ],
      },
    });
    const bell = await screen.findByRole("button", {
      name: "Notifications — 2 unread",
    });
    fireEvent.click(bell);
    const drawer = screen.getByRole("dialog", { name: "Notification centre" });
    expect(within(drawer).getByText("6 backups failed")).toBeInTheDocument();
    expect(within(drawer).getByText("Critical")).toBeInTheDocument();
    fireEvent.click(
      within(drawer).getByRole("button", { name: /6 backups failed/ }),
    );
    // Opened: the page of the failed jobs, the drawer closes, one unread left.
    await waitFor(() =>
      expect(window.location.pathname + window.location.search).toBe(
        "/jobs?status=failed",
      ),
    );
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(
      await screen.findByRole("button", { name: "Notifications — 1 unread" }),
    );
    const again = screen.getByRole("dialog", { name: "Notification centre" });
    fireEvent.click(within(again).getByRole("button", { name: "System (1)" }));
    expect(within(again).queryByText("6 backups failed")).toBeNull();
    expect(
      within(again).getByText("HTTPS certificate renewed"),
    ).toBeInTheDocument();
    fireEvent.click(
      within(again).getByRole("button", { name: "Mark all read" }),
    );
    expect(localStorage.getItem("carborewind.notifications.seen")).toBe("12");
    fireEvent.click(within(again).getByRole("button", { name: "Close" }));
    expect(
      screen.getByRole("button", { name: "Notifications" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("does not show the notification centre to viewers", async () => {
    open(user("viewer"));
    expect(
      await screen.findByRole("region", { name: "Key figures" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Notifications/ })).toBeNull();
  });
});
