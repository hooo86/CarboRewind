import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { setCsrfToken } from "../api/client";
import type { AccountItem } from "../api/types";
import i18n from "../i18n";
import { DOMAIN_ID, fakeApi, page, user } from "../test/fakeApi";
import {
  filterLabel,
  groupFilters,
  groupLabel,
  pageNumbers,
} from "./AccountsPage";

const OTHER = "d0000000-0000-0000-0000-000000000002";

function item(over: Partial<AccountItem> = {}): AccountItem {
  return {
    id: "a1",
    email: "ana@example.org",
    domain_id: DOMAIN_ID,
    domain: "example.org",
    status: "active",
    display_name: "Ana Lopez",
    first_name: "Ana",
    last_name: "Lopez",
    aliases: ["direction@example.org"],
    cos: "vip",
    quota_bytes: 1024 * 1024 * 1024,
    used_bytes: 950 * 1024 * 1024,
    usage_pct: 92.8,
    is_admin: true,
    last_login_at: "2026-11-17T09:00:00Z",
    carbonio_created_at: "2024-01-15T00:00:00Z",
    last_seen_at: "2026-11-18T09:00:00Z",
    last_backup_at: new Date(Date.now() - 3_600_000).toISOString(),
    last_backup_status: "complete",
    last_backup_type: "full",
    snapshot_count: 4,
    stored_bytes: 2048,
    policies: ["Nightly"],
    ...over,
  };
}

const ben = item({
  id: "a2",
  email: "ben@example.org",
  display_name: null,
  aliases: [],
  quota_bytes: 0,
  used_bytes: 10,
  usage_pct: 85,
  is_admin: false,
  last_backup_at: null,
  last_backup_status: null,
  last_backup_type: null,
  snapshot_count: 0,
  stored_bytes: null,
  policies: [],
});
const cy = item({
  id: "a3",
  email: "cy@other.org",
  display_name: "Cy",
  domain_id: OTHER,
  domain: "other.org",
});

const facets = {
  domains: [
    { id: DOMAIN_ID, name: "example.org" },
    { id: OTHER, name: "other.org" },
  ],
  cos: ["default", "vip"],
  fields: {
    email: "text",
    domain: "text",
    status: "choice",
    cos: "choice",
    is_admin: "boolean",
    usage_pct: "number",
    last_login_at: "date",
    has_policy: "boolean",
    policy: "text",
  },
  groupable: ["domain", "status", "is_admin", "last_login_at"],
};

function open(role = user("super_admin"), rows = [item(), ben], extra = {}) {
  const calls = fakeApi({
    "GET /api/auth/me": role,
    "GET /api/accounts/facets": facets,
    "GET /api/accounts": (c: { url: string }) => {
      const params = new URL(c.url, "https://x").searchParams;
      const offset = Number(params.get("offset") ?? 0);
      return {
        body: { items: rows, total: rows.length + offset, limit: 50, offset },
      };
    },
    "GET /api/policies": [],
    "GET /api/mailboxes/requests": [],
    "GET /api/domains": page([]),
    "POST /api/backups/bulk": {
      status: 202,
      body: { queued: 1, skipped_busy: 1, skipped_deleted: 0 },
    },
    ...extra,
  });
  window.history.pushState({}, "", "/accounts");
  render(<App />);
  const lastQuery = () => {
    const urls = calls.filter((c) => c.url.startsWith("/api/accounts?"));
    return new URL(urls[urls.length - 1]?.url ?? "/", "https://x").searchParams;
  };
  return { calls, lastQuery };
}

beforeEach(async () => {
  await i18n.changeLanguage("en");
  localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  setCsrfToken(undefined);
});

describe("pages of the account list", () => {
  it("numbers the pages around the current one", () => {
    expect(pageNumbers(1, 3)).toEqual([1, 2, 3]);
    expect(pageNumbers(6, 12)).toEqual([1, null, 5, 6, 7, null, 12]);
    expect(pageNumbers(1, 12)).toEqual([1, 2, null, 12]);
  });

  it("shows the range and moves to a numbered page", async () => {
    const { lastQuery } = open(user("super_admin"), [item(), ben], {
      "GET /api/accounts": (c: { url: string }) => {
        const params = new URL(c.url, "https://x").searchParams;
        const offset = Number(params.get("offset") ?? 0);
        return {
          body: { items: [item(), ben], total: 120, limit: 50, offset },
        };
      },
    });
    expect(
      await screen.findByText("Showing 1 to 2 of 120 results"),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Page 1" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    fireEvent.click(screen.getByRole("button", { name: "Page 3" }));
    await waitFor(() => expect(lastQuery().get("offset")).toBe("100"));
    // The compact pager next to the search (Odoo): « 101-102 / 120 » ‹ ›.
    const mini = screen.getByRole("group", { name: "Table pagination" });
    expect(await within(mini).findByText("101-102 / 120")).toBeInTheDocument();
    expect(
      within(mini).getByRole("button", { name: "Previous" }),
    ).toBeEnabled();
    fireEvent.click(within(mini).getByRole("button", { name: "Next" }));
    await waitFor(() => expect(lastQuery().get("offset")).toBe("150"));
  });
});

describe("compact toolbar and remembered search", () => {
  it("remembers the last filters and restores them from the menu", async () => {
    const { lastQuery } = open();
    await screen.findByRole("link", { name: "ana@example.org" });
    // No « Account lists » button on the page any more.
    expect(
      screen.queryByRole("link", { name: "Account lists" }),
    ).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("searchbox", { name: "Search" }), {
      target: { value: "ana" },
    });
    fireEvent.submit(screen.getByRole("search"));
    await waitFor(() => expect(lastQuery().get("q")).toBe("ana"));
    expect(localStorage.getItem("carborewind.accounts.query")).toBe("q=ana");
  });

  it("opens with the saved search", async () => {
    localStorage.setItem("carborewind.accounts.query", "q=ben&sort=cos");
    const { lastQuery } = open();
    await waitFor(() => expect(lastQuery().get("q")).toBe("ben"));
    expect(lastQuery().get("sort")).toBe("cos");
    expect(screen.getByRole("searchbox", { name: "Search" })).toHaveValue(
      "ben",
    );
    expect(window.location.search).toBe("?q=ben&sort=cos");
  });

  it("exports the filtered list with the visible columns", async () => {
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    const { calls } = open(user("super_admin"), [item(), ben], {
      "POST /api/accounts/export": () => ({
        body: "x",
        headers: {
          "Content-Disposition": 'attachment; filename="comptes-1.xlsx"',
          "X-Contacts-Count": "2",
        },
      }),
    });
    await screen.findByRole("link", { name: "ana@example.org" });
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    fireEvent.click(screen.getByRole("button", { name: "Excel (.xlsx)" }));
    expect(
      await screen.findByText("2 account(s) exported to comptes-1.xlsx"),
    ).toBeInTheDocument();
    const body = calls.find((c) => c.url === "/api/accounts/export")?.body as {
      format: string;
      columns: { key: string; label: string }[];
    };
    expect(body.format).toBe("xlsx");
    expect(body.columns[0]).toEqual({ key: "email", label: "Account" });
  });
});

describe("bulk restore", () => {
  it("restores all mailboxes from the Backups page after a confirmation", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const calls = fakeApi({
      "GET /api/auth/me": user("super_admin"),
      "GET /api/accounts": { items: [item()], total: 2, limit: 1, offset: 0 },
      "GET /api/policies": [],
      "GET /api/domains": page([]),
      "GET /api/lists": [],
      "GET /api/org-units": { units: [], unassigned: 0, accounts: 0 },
      "POST /api/restores/bulk": {
        status: 202,
        body: {
          run: "restore:1",
          queued: 1,
          no_snapshot: 1,
          busy: 0,
          refused: 0,
          unknown: [],
        },
      },
    });
    window.history.pushState({}, "", "/policies");
    render(<App />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Restore all mailboxes (2)" }),
    );
    const form = screen.getByRole("form", {
      name: "Restore all mailboxes (2)",
    });
    fireEvent.click(
      within(form).getByRole("button", { name: "Restore 2 mailboxes" }),
    );
    expect(
      await screen.findByText(/1 restore\(s\) queued/),
    ).toBeInTheDocument();
    expect(confirm).toHaveBeenCalledWith(
      expect.stringContaining("Restore 2 mailbox(es)"),
    );
    expect(calls.find((c) => c.url === "/api/restores/bulk")?.body).toEqual({
      q: null,
      filters: [],
      mode: "original",
      dry_run: false,
      before: null,
    });
  });

  it("does nothing when the confirmation is refused", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    const { calls } = open();
    await screen.findByRole("link", { name: "ana@example.org" });
    // Not on the Accounts page without a filter; the contacts export is in « Export ».
    expect(
      screen.queryByRole("button", { name: /Restore all mailboxes/ }),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Export" }));
    expect(
      screen.getByRole("link", { name: "Export contacts" }),
    ).toHaveAttribute("href", "/contacts-export");
    const link = screen.getByRole("link", { name: "ana@example.org" });
    fireEvent.click(
      within(link.closest("tr") as HTMLElement).getByRole("checkbox"),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Restore the selection" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Restore 1 mailbox" }));
    expect(calls.some((c) => c.url === "/api/restores/bulk")).toBe(false);
  });

  it("restores the selection", async () => {
    const { calls } = open(user("super_admin"), [item(), ben], {
      "POST /api/restores/bulk": {
        status: 202,
        body: {
          run: "restore:1",
          queued: 1,
          no_snapshot: 0,
          busy: 0,
          refused: 0,
          unknown: [],
        },
      },
    });
    const link = await screen.findByRole("link", { name: "ana@example.org" });
    fireEvent.click(
      within(link.closest("tr") as HTMLElement).getByRole("checkbox"),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Restore the selection" }),
    );
    const form = screen.getByRole("form", { name: "Restore the selection" });
    fireEvent.click(
      within(form).getByLabelText("Dry run only (nothing is written)"),
    );
    fireEvent.click(
      within(form).getByRole("button", { name: "Start the dry run" }),
    );
    await waitFor(() =>
      expect(
        calls.find((c) => c.url === "/api/restores/bulk")?.body,
      ).toMatchObject({ account_ids: ["a1"], dry_run: true }),
    );
  });
});

describe("account list", () => {
  it("names each cell, for the cards of a phone", async () => {
    open();
    const title = (
      await screen.findByRole("link", { name: "ana@example.org" })
    ).closest("td");
    expect(title).toHaveClass("card-title");
    const cells = [...(title?.closest("tr")?.querySelectorAll("td") ?? [])];
    const labels = cells.map((c) => c.getAttribute("data-label"));
    expect(labels).toContain("Status");
    expect(cells.filter((c) => c.classList.contains("card-title"))).toEqual([
      title,
    ]);
  });

  it("shows the default columns with formatted values", async () => {
    open();
    expect(
      await screen.findByRole("link", { name: "ana@example.org" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Ana Lopez")).toBeInTheDocument();
    // Usage over a bar: red from 90 %, amber from 70 %.
    const fill = (text: string) =>
      screen.getByText(text).closest(".usage")?.querySelector(".usage-fill");
    expect(fill("92.8 %")).toHaveClass("bad");
    expect(fill("85 %")).toHaveClass("warn");
    expect(fill("85 %")).toHaveStyle({ width: "85%" });
    expect(screen.getByText("Nightly")).toBeInTheDocument();
    expect(screen.getByText("none")).toBeInTheDocument(); // ben has no policy
    expect(screen.getByText("never")).toBeInTheDocument();
    expect(
      screen.queryByRole("columnheader", { name: "Class of service" }),
    ).toBeNull();
  });

  it("lets the user choose columns and remembers them", async () => {
    open();
    await screen.findByText("Ana Lopez");
    fireEvent.click(screen.getByRole("button", { name: "Columns" }));
    const menu = screen.getByRole("dialog", { name: "Columns" });
    for (const label of [
      "Class of service",
      "Aliases",
      "Administrator",
      "Quota",
      "Used space",
      "Last login",
      "Created",
      "Seen by inventory",
      "Last backup type",
      "Snapshots",
      "Backed-up size",
      "Domain",
      "First name",
      "Last name",
    ]) {
      fireEvent.click(within(menu).getByLabelText(label));
    }
    fireEvent.click(within(menu).getByLabelText("Display name")); // hide one
    expect(
      screen.getByRole("columnheader", { name: "Class of service" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("columnheader", { name: "Display name" }),
    ).toBeNull();
    expect(screen.getByText("direction@example.org")).toBeInTheDocument();
    expect(screen.getAllByText("1 GB").length).toBeGreaterThan(0);
    expect(screen.getByText("unlimited")).toBeInTheDocument();
    expect(screen.getByText("2 KB")).toBeInTheDocument();
    expect(screen.getAllByText("yes").length).toBe(1);
    const saved = JSON.parse(
      localStorage.getItem("carborewind.accounts.columns") ?? "[]",
    );
    expect(saved).toContain("cos");
    expect(saved).not.toContain("display_name");
    fireEvent.click(
      within(menu).getByRole("button", { name: "Default columns" }),
    );
    expect(
      screen.queryByRole("columnheader", { name: "Class of service" }),
    ).toBeNull();
  });

  it("restores saved columns and ignores corrupted settings", async () => {
    localStorage.setItem(
      "carborewind.accounts.columns",
      JSON.stringify(["email", "cos"]),
    );
    open();
    expect(
      await screen.findByRole("columnheader", { name: "Class of service" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("columnheader", { name: "Display name" }),
    ).toBeNull();
  });

  it("filters with presets, custom filters and search, as removable chips", async () => {
    const { lastQuery } = open();
    await screen.findByText("Ana Lopez");
    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    fireEvent.click(screen.getByLabelText("Never backed up"));
    await waitFor(() =>
      expect(lastQuery().getAll("f")).toEqual(["last_backup_at:not_set"]),
    );
    expect(screen.getByLabelText("Never backed up")).toBeChecked();

    // Custom filter on a hidden field: usage ≥ 80.
    fireEvent.change(screen.getByLabelText("Field"), {
      target: { value: "usage_pct" },
    });
    fireEvent.change(screen.getByLabelText("Condition"), {
      target: { value: "ge" },
    });
    fireEvent.change(screen.getByLabelText("Value"), {
      target: { value: "80" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() =>
      expect(lastQuery().getAll("f")).toEqual([
        "last_backup_at:not_set",
        "usage_pct:ge:80",
      ]),
    );
    expect(screen.getByText("Never backed up")).toBeInTheDocument(); // chip
    expect(screen.getByText("Quota used ≥ 80 %")).toBeInTheDocument(); // same as the preset

    // Search box.
    fireEvent.change(screen.getByRole("searchbox", { name: "Search" }), {
      target: { value: " lopez " },
    });
    fireEvent.submit(screen.getByRole("search"));
    await waitFor(() => expect(lastQuery().get("q")).toBe("lopez"));

    // Remove a chip.
    fireEvent.click(
      screen.getByRole("button", { name: "Remove filter Never backed up" }),
    );
    await waitFor(() =>
      expect(lastQuery().getAll("f")).toEqual(["usage_pct:ge:80"]),
    );
  });

  it("builds choice, boolean, date and domain filters, and clears them", async () => {
    const { lastQuery } = open();
    await screen.findByText("Ana Lopez");
    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    fireEvent.change(screen.getByLabelText("Field"), {
      target: { value: "cos" },
    });
    expect(screen.getByRole("button", { name: "Apply" })).toBeDisabled();
    fireEvent.click(screen.getByLabelText("vip"));
    fireEvent.click(screen.getByLabelText("default"));
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() =>
      expect(lastQuery().getAll("f")).toEqual(["cos:in:vip,default"]),
    );
    expect(
      screen.getByText("Class of service is vip, default"),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    fireEvent.change(screen.getByLabelText("Field"), {
      target: { value: "is_admin" },
    });
    fireEvent.change(screen.getByLabelText("Value"), {
      target: { value: "false" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() =>
      expect(lastQuery().getAll("f")).toContain("is_admin:is:false"),
    );
    expect(screen.getByText("Administrator is no")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    fireEvent.change(screen.getByLabelText("Field"), {
      target: { value: "last_login_at" },
    });
    fireEvent.change(screen.getByLabelText("Condition"), {
      target: { value: "before" },
    });
    fireEvent.change(screen.getByLabelText("Value"), {
      target: { value: "2026-01-01" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() =>
      expect(lastQuery().getAll("f")).toContain(
        "last_login_at:before:2026-01-01",
      ),
    );

    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    fireEvent.change(screen.getByLabelText("Field"), {
      target: { value: "domain" },
    });
    fireEvent.change(screen.getByLabelText("Condition"), {
      target: { value: "eq" },
    });
    fireEvent.change(screen.getByLabelText("Value"), {
      target: { value: "other.org" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() =>
      expect(lastQuery().getAll("f")).toContain("domain:eq:other.org"),
    );

    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    fireEvent.change(screen.getByLabelText("Field"), {
      target: { value: "email" },
    });
    fireEvent.change(screen.getByLabelText("Condition"), {
      target: { value: "not_set" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() =>
      expect(lastQuery().getAll("f")).toContain("email:not_set"),
    );

    fireEvent.click(screen.getByRole("button", { name: "Filters" }));
    fireEvent.click(screen.getByRole("button", { name: "Clear all filters" }));
    await waitFor(() => expect(lastQuery().getAll("f")).toEqual([]));
    // Clicking outside closes the menu.
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("dialog", { name: "Filters" })).toBeNull();
  });

  it("sorts by clicking headers and pages", async () => {
    const { lastQuery } = open();
    await screen.findByText("Ana Lopez");
    fireEvent.click(screen.getByRole("button", { name: "Usage" }));
    await waitFor(() => expect(lastQuery().get("sort")).toBe("usage_pct"));
    expect(lastQuery().get("order")).toBe("asc");
    await waitFor(() =>
      expect(
        screen.getByRole("columnheader", { name: "Usage" }),
      ).toHaveAttribute("aria-sort", "ascending"),
    );
    fireEvent.click(screen.getByRole("button", { name: "Usage" }));
    await waitFor(() => expect(lastQuery().get("order")).toBe("desc"));
    // Page size: in the Columns menu.
    fireEvent.click(screen.getByRole("button", { name: "Columns" }));
    fireEvent.change(screen.getByLabelText("Per page"), {
      target: { value: "100" },
    });
    await waitFor(() => expect(lastQuery().get("limit")).toBe("100"));
  });

  it("selects accounts and queues a bulk backup", async () => {
    const { calls } = open();
    await screen.findByText("Ana Lopez");
    fireEvent.click(screen.getByLabelText("Select page"));
    expect(screen.getByText("2 accounts selected")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Select ben@example.org"));
    expect(screen.getByText("1 account selected")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Full backup" }));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "1 full backup queued (1 already running, 0 deleted).",
    );
    const post = calls.find((c) => c.method === "POST");
    expect(post?.body).toEqual({ account_ids: ["a1"], backup_type: "full" });
    expect(screen.queryByText(/selected/)).toBeNull();

    fireEvent.click(screen.getByLabelText("Select page"));
    fireEvent.click(screen.getByLabelText("Select page")); // toggles off
    expect(screen.queryByText(/selected/)).toBeNull();
    fireEvent.click(screen.getByLabelText("Select ana@example.org"));
    fireEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(screen.queryByText(/selected/)).toBeNull();
  });

  it("changes the quota of several accounts", async () => {
    const { calls } = open(user("super_admin"), [item(), ben], {
      "POST /api/mail/accounts/quota": {
        queued: 2,
        unchanged: 0,
        skipped_deleted: 0,
        not_found: 0,
      },
    });
    await screen.findByText("Ana Lopez");
    fireEvent.click(screen.getByLabelText("Select page"));
    fireEvent.click(screen.getByRole("button", { name: "Change quota" }));
    const form = screen.getByRole("form", { name: "Change quota" });
    const apply = within(form).getByRole("button", {
      name: "Apply to 2 accounts",
    });
    expect(apply).toBeDisabled();
    fireEvent.change(within(form).getByLabelText("Quota (GB)"), {
      target: { value: "2.5" },
    });
    fireEvent.click(apply);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Quota 2.5 GB: 2 accounts changed by the agent within a minute",
    );
    const post = calls.find((c) => c.url === "/api/mail/accounts/quota");
    expect(post?.body).toEqual({
      account_ids: ["a1", ben.id],
      quota_bytes: 2.5 * 1024 ** 3,
      reason: null,
    });
    expect(screen.queryByRole("form", { name: "Change quota" })).toBeNull();
  });

  it("reports bulk errors and hides actions outside the user's domains", async () => {
    open(user("domain_admin", DOMAIN_ID), [item(), cy], {
      "POST /api/backups/bulk": { status: 403, body: { detail: "forbidden" } },
    });
    await screen.findByText("Ana Lopez");
    fireEvent.click(screen.getByLabelText("Select ana@example.org"));
    fireEvent.click(screen.getByRole("button", { name: "Incremental backup" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("forbidden");
    fireEvent.click(screen.getByLabelText("Select cy@other.org"));
    expect(
      screen.queryByRole("button", { name: "Incremental backup" }),
    ).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Create a policy" }),
    ).toBeNull();
  });

  it("creates a policy from the selection", async () => {
    let created: unknown;
    open(user("super_admin"), [item(), ben], {
      "POST /api/policies": (c: { body: unknown }) => {
        created = c.body;
        return { status: 201, body: {} };
      },
    });
    await screen.findByText("Ana Lopez");
    fireEvent.click(screen.getByLabelText("Select page"));
    fireEvent.click(screen.getByRole("button", { name: "Create a policy" }));
    expect(
      await screen.findByRole("heading", { name: "New policy" }),
    ).toBeInTheDocument();
    expect(screen.getByText("2 selected accounts")).toBeInTheDocument();
    expect(
      screen.getByText(/ana@example.org, ben@example.org/),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "VIP" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(created).toBeDefined());
    expect(created).toMatchObject({
      name: "VIP",
      target_type: "accounts",
      target_id: null,
      account_ids: ["a1", "a2"],
    });
  });

  it("shows an empty result", async () => {
    open(user("viewer"), []);
    expect(await screen.findByText("No account.")).toBeInTheDocument();
  });
});

describe("grouping and favourites", () => {
  it("groups accounts by a field and opens a group", async () => {
    const { calls } = open(user("super_admin"), [item()], {
      "GET /api/accounts/groups": [
        { value: "active", count: 2, used_bytes: 2048, stored_bytes: 0 },
        { value: "locked", count: 120, used_bytes: 0, stored_bytes: 0 },
      ],
    });
    await screen.findByText("ana@example.org");
    fireEvent.click(screen.getByRole("button", { name: /Group by/ }));
    fireEvent.click(screen.getByRole("radio", { name: "Status" }));
    const locked = await screen.findByRole("button", { name: /locked/ });
    expect(screen.getByText("2 group(s), 122 account(s)")).toBeInTheDocument();
    const groupCall = calls.find((c) =>
      c.url.startsWith("/api/accounts/groups"),
    );
    expect(groupCall?.url).toContain("group_by=status");
    fireEvent.click(locked);
    expect(await screen.findByText("ana@example.org")).toBeInTheDocument();
    const opened = calls
      .filter((c) => c.url.startsWith("/api/accounts?"))
      .pop();
    expect(decodeURIComponent(opened?.url ?? "")).toContain(
      "f=status:in:locked",
    );
    // More accounts than shown: drill into the group (filter added, grouping removed).
    fireEvent.click(
      screen.getByRole("button", { name: /See the 120 accounts/ }),
    );
    expect(await screen.findByText("Status is locked")).toBeInTheDocument();
    expect(window.location.search).not.toContain("group=");
  });

  it("applies, saves, shares and deletes favourites", async () => {
    let saved: unknown;
    const { lastQuery } = open(user("super_admin"), [item()], {
      "GET /api/views": [
        {
          id: "v1",
          page: "accounts",
          name: "No policy",
          query: "f=has_policy%3Ais%3Afalse",
          shared: false,
          owner: "alice",
          mine: true,
          created_at: "2026-11-20T00:00:00Z",
        },
        {
          id: "v2",
          page: "accounts",
          name: "By domain",
          query: "group=domain",
          shared: true,
          owner: "bob",
          mine: false,
          created_at: "2026-11-20T00:00:00Z",
        },
      ],
      "POST /api/views": (c: { body: unknown }) => {
        saved = c.body;
        return { status: 201, body: { id: "v3", ...(c.body as object) } };
      },
      "DELETE /api/views/v1": { status: 204, body: undefined },
    });
    await screen.findByText("ana@example.org");
    fireEvent.click(screen.getByRole("button", { name: /Favourites/ }));
    expect(await screen.findByText("shared by bob")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Delete view By domain" }),
    ).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "No policy" }));
    await waitFor(() =>
      expect(lastQuery().getAll("f")).toEqual(["has_policy:is:false"]),
    );

    fireEvent.click(screen.getByRole("button", { name: /Favourites/ }));
    fireEvent.change(await screen.findByLabelText("Name"), {
      target: { value: "Sans politique" },
    });
    fireEvent.click(screen.getByLabelText("Share with the other users"));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(saved).toBeDefined());
    expect(saved).toEqual({
      page: "accounts",
      name: "Sans politique",
      query: "f=has_policy%3Ais%3Afalse",
      shared: true,
    });
    vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.click(
      screen.getByRole("button", { name: "Delete view No policy" }),
    );
    await waitFor(() =>
      expect(
        (
          globalThis.fetch as unknown as {
            mock: { calls: [string, RequestInit][] };
          }
        ).mock.calls.some(
          ([url, init]) => url === "/api/views/v1" && init.method === "DELETE",
        ),
      ).toBe(true),
    );
  });

  it("builds the filters and labels of a group", () => {
    const t = i18n.t.bind(i18n);
    expect(groupFilters("status", "choice", "active")).toEqual([
      "status:in:active",
    ]);
    expect(groupFilters("is_admin", "boolean", "true")).toEqual([
      "is_admin:is:true",
    ]);
    expect(groupFilters("domain", "text", "a.dz")).toEqual(["domain:eq:a.dz"]);
    expect(groupFilters("domain", "text", null)).toEqual(["domain:not_set"]);
    expect(groupFilters("last_login_at", "date", "2026-03")).toEqual([
      "last_login_at:after:2026-02-28",
      "last_login_at:before:2026-04-01",
    ]);
    expect(groupLabel("status", "choice", "locked", t)).toBe("locked");
    expect(groupLabel("is_admin", "boolean", "false", t)).toBe(t("no"));
    expect(groupLabel("domain", "text", null, t)).toBe("Not set");
    expect(groupLabel("last_login_at", "date", "2026-03", t)).toMatch(/2026/);
  });
});

describe("filter labels", () => {
  it("describes presets and raw filters", () => {
    const t = i18n.getFixedT("en");
    expect(filterLabel("has_policy:is:false", t)).toBe("Without policy");
    expect(filterLabel("status:in:locked,closed", t)).toBe("Locked or closed");
    expect(filterLabel("last_backup_status:not_in:partial", t)).toBe(
      "Last backup status is not partial",
    );
    expect(filterLabel("policy:contains:nuit", t)).toBe(
      "Policies contains nuit",
    );
    expect(filterLabel("display_name:set", t)).toBe("Display name is set");
    expect(filterLabel("unknown:eq:1", t)).toBe("unknown = 1");
    expect(filterLabel("is_admin:is:false", t)).toBe("Administrator is no");
    expect(filterLabel("usage_pct:gt:50", t)).toBe("Usage > 50");
  });
});

it("adds a selection, or every result of the filter, to a list", async () => {
  const lists = [
    {
      id: "l1",
      name: "Direction",
      description: null,
      count: 0,
      created_by: "admin",
      created_at: "2026-12-02T10:00:00Z",
      policies: [],
    },
  ];
  const result = { added: 1, already: 0, refused: 0, unknown: [], count: 1 };
  const { calls, lastQuery } = open(user("super_admin"), [item(), ben], {
    "GET /api/lists": lists,
    "POST /api/lists/l1/members": result,
  });
  expect(await screen.findByText(ben.email)).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText(`Select ${ben.email}`));
  fireEvent.click(screen.getByRole("button", { name: "Add to a list" }));
  fireEvent.change(screen.getByLabelText("Choose a list…"), {
    target: { value: "l1" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Add" }));
  expect(
    await screen.findByText(/1 account added — 1 account in the list/),
  ).toBeInTheDocument();
  expect(calls.find((c) => c.url === "/api/lists/l1/members")?.body).toEqual({
    account_ids: [ben.id],
  });

  // With a filter: « Add the 2 results to a list » sends the search, not the ids.
  window.history.pushState({}, "", "/accounts?f=domain%3Aeq%3Alnhc.dz");
  window.dispatchEvent(new PopStateEvent("popstate"));
  // The button first shows with the previous results, then goes away while the filtered
  // ones load: a click before that is lost.
  await waitFor(() =>
    expect(lastQuery().getAll("f")).toEqual(["domain:eq:lnhc.dz"]),
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "Add the 2 results to a list" }),
  );
  fireEvent.change(
    screen.getAllByLabelText("Choose a list…").at(-1) as HTMLElement,
    {
      target: { value: "l1" },
    },
  );
  fireEvent.click(
    screen.getAllByRole("button", { name: "Add" }).at(-1) as HTMLElement,
  );
  await waitFor(() =>
    expect(
      calls.filter((c) => c.url === "/api/lists/l1/members").at(-1)?.body,
    ).toEqual({ q: null, filters: ["domain:eq:lnhc.dz"] }),
  );
});
