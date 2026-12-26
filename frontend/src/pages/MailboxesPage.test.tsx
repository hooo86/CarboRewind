import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { Mailbox, MailboxOptions, User } from "../api/types";
import i18n from "../i18n";
import { fakeApi, page, user } from "../test/fakeApi";
import { suggestLocalPart } from "./MailboxesPage";
import { chooseInRow } from "../test/rowMenu";

beforeEach(async () => {
  await i18n.changeLanguage("en");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const DR = "10000000-0000-0000-0000-000000000001";
const UNIT = "10000000-0000-0000-0000-000000000002";
const POLICY = "20000000-0000-0000-0000-000000000001";

const it_staff: User = {
  id: "u2",
  username: "it.centre",
  display_name: "IT Centre",
  email: null,
  auth_source: "local",
  roles: [{ id: "r1", role: "entity_admin", domain_id: null, org_unit_id: DR }],
};

const options: MailboxOptions = {
  everything: false,
  units: [
    { id: DR, code: "4", name: "DR Centre", kind: "dr", parent_id: null },
    { id: UNIT, code: "31", name: "Unité Koléa", kind: "unit", parent_id: DR },
  ],
  domains: [{ id: "d1", name: "lnhc.dz" }],
  cos: ["default"],
  policies: [
    {
      id: POLICY,
      name: "Plus d'un an",
      enabled: true,
      mode: "copy",
      older_than_days: 365,
    },
  ],
  usual_quota_bytes: 2 * 1024 ** 3,
  locales: ["fr", "en", "ar"],
};

const ana: Mailbox = {
  id: "a1",
  email: "ana@lnhc.dz",
  display_name: "Ana B",
  first_name: "Ana",
  last_name: "B",
  title: "Comptable",
  profile: { title: "Comptable", phone: "021 00" },
  status: "active",
  creating: false,
  org_unit_id: UNIT,
  org_unit: "Unité Koléa",
  cos: "default",
  quota_bytes: 2 * 1024 ** 3,
  used_bytes: 1024 ** 3,
  last_login_at: null,
  password_changed_at: null,
  password_expires_at: null,
  password_must_change: false,
  archive_policies: [],
  archived_messages: 0,
  archived_bytes: 0,
  pending: [],
};

function routes() {
  return fakeApi({
    "GET /api/auth/me": it_staff,
    "GET /api/mailboxes/options": options,
    "GET /api/mailboxes": page([ana]),
    "GET /api/mailboxes/requests": [
      {
        id: "q1",
        action: "create",
        email: "old@lnhc.dz",
        status: "failed",
        error: "account.INVALID_ATTR",
        value: null,
        created_at: "2026-12-11T08:00:00Z",
        done_at: "2026-12-11T08:01:00Z",
        created_by: "it.centre",
      },
    ],
    "POST /api/mailboxes": {
      id: "n1",
      email: "nadia.benali@lnhc.dz",
      action_id: "x1",
    },
    "POST /api/mailboxes/a1/password": {
      id: "p1",
      action: "password",
      queued: true,
    },
    "POST /api/mailboxes/a1/archiving": { archive_policies: [POLICY] },
  });
}

describe("mailboxes of an entity manager", () => {
  it("suggests the address from the name", () => {
    expect(suggestLocalPart("Nadia", "Ben Ali")).toBe("nadia.benali");
    expect(suggestLocalPart("Hélène", "")).toBe("helene");
  });

  it("opens on its mailboxes, with nothing else in the menu", async () => {
    routes();
    window.history.pushState({}, "", "/");
    render(<App />);
    expect(
      await screen.findByRole("heading", { name: "Accounts" }),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe("/accounts");
    expect(await screen.findByText("ana@lnhc.dz")).toBeInTheDocument();
    expect(
      screen.getByText(/Mailboxes of your structures \(DR Centre\)/),
    ).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "main" });
    expect(nav).not.toHaveTextContent("Dashboard");
    expect(nav).not.toHaveTextContent("Policies");
    expect(nav).toHaveTextContent("Accounts");
    expect(await screen.findByText("account.INVALID_ATTR")).toBeInTheDocument();
  });

  it("creates a mailbox with the form", async () => {
    const calls = routes();
    window.history.pushState({}, "", "/accounts");
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "New mailbox" }));
    const form = screen.getByRole("form", { name: "New mailbox" });
    fireEvent.change(screen.getByLabelText("First name *"), {
      target: { value: "Nadia" },
    });
    fireEvent.change(screen.getByLabelText("Last name *"), {
      target: { value: "Ben Ali" },
    });
    expect(screen.getByLabelText("Name before the @ *")).toHaveValue(
      "nadia.benali",
    );
    expect(form).toHaveTextContent("nadia.benali@lnhc.dz");
    fireEvent.change(screen.getByLabelText("Job title"), {
      target: { value: "Comptable" },
    });
    // Tabs: the first one is shown, the arrows and Next move between them.
    const identity = screen.getByRole("tab", { name: /Identity/ });
    expect(identity).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Tab 1 of 6")).toBeInTheDocument();
    fireEvent.keyDown(identity, { key: "ArrowRight" });
    expect(screen.getByRole("tab", { name: /E-mail address/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    fireEvent.click(within(form).getByRole("button", { name: "Next" }));
    expect(screen.getByText("Tab 3 of 6")).toBeInTheDocument();
    // Create without a password: the tab that needs it is opened, with the reason.
    fireEvent.click(screen.getByRole("button", { name: "Create the mailbox" }));
    expect(
      screen.getByRole("tab", { name: /Access and quota/ }),
    ).toHaveAttribute("aria-selected", "true");
    expect(form).toHaveTextContent(/Type a password of at least 8 characters/);
    expect(calls.some((c) => c.url === "/api/mailboxes")).toBe(false);
    fireEvent.change(screen.getByLabelText("New password *"), {
      target: { value: "Init-Pass-2026" },
    });
    fireEvent.change(screen.getByLabelText("Archiving"), {
      target: { value: POLICY },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create the mailbox" }));
    expect(
      await screen.findByText(/Creation of nadia.benali@lnhc.dz requested/),
    ).toBeInTheDocument();
    const sent = calls.find(
      (c) => c.method === "POST" && c.url === "/api/mailboxes",
    )?.body as Record<string, unknown>;
    expect(sent).toMatchObject({
      local_part: "nadia.benali",
      domain_id: "d1",
      org_unit_id: DR,
      first_name: "Nadia",
      last_name: "Ben Ali",
      title: "Comptable",
      password: "Init-Pass-2026",
      must_change: true,
      quota_bytes: 2 * 1024 ** 3,
      locale: "fr",
      archive_policy_id: POLICY,
      phone: null,
    });
  });

  it("resets a password and puts a mailbox in an archive policy", async () => {
    const calls = routes();
    window.history.pushState({}, "", "/accounts");
    render(<App />);
    await screen.findByText("ana@lnhc.dz");
    chooseInRow(/^Password/);
    fireEvent.click(screen.getByRole("button", { name: /Generate/ }));
    fireEvent.click(screen.getByRole("button", { name: "Reset the password" }));
    await waitFor(() =>
      expect(calls.some((c) => c.url === "/api/mailboxes/a1/password")).toBe(
        true,
      ),
    );
    chooseInRow(/^Archiving/);
    fireEvent.click(
      await screen.findByRole("checkbox", { name: /Plus d'un an/ }),
    );
    await waitFor(() =>
      expect(
        calls.find((c) => c.url === "/api/mailboxes/a1/archiving")?.body,
      ).toEqual({ policy_id: POLICY, include: true }),
    );
  });

  it("is part of the Comptes page for an administrator", async () => {
    fakeApi({
      "GET /api/auth/me": user("super_admin"),
      "GET /api/accounts": page([]),
      "GET /api/policies": [],
      "GET /api/domains": page([]),
      "GET /api/lists": [],
      "GET /api/org-units": { units: [], unassigned: 0, accounts: 0 },
      "GET /api/mailboxes/options": { ...options, everything: true },
      "GET /api/mailboxes/requests": [],
    });
    window.history.pushState({}, "", "/accounts");
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "New mailbox" }));
    expect(
      await screen.findByRole("form", { name: "New mailbox" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Structure")).toHaveValue("");
    expect(
      screen.getByRole("heading", { name: "Requests" }),
    ).toBeInTheDocument();
    const nav = screen.getByRole("navigation", { name: "main" });
    expect(nav).not.toHaveTextContent("Mailboxes");
  });

  it("edits a mailbox from its row: only the changes are sent", async () => {
    const calls = fakeApi({
      "GET /api/auth/me": it_staff,
      "GET /api/mailboxes/options": options,
      "GET /api/mailboxes": page([ana]),
      "GET /api/mailboxes/requests": [],
      "PATCH /api/mailboxes/a1": { id: "m1", action: "modify", queued: true },
    });
    window.history.pushState({}, "", "/accounts");
    render(<App />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Edit mailbox ana@lnhc.dz" }),
    );
    const form = await screen.findByRole("form", {
      name: "Edit mailbox ana@lnhc.dz",
    });
    expect(screen.getByLabelText("Job title")).toHaveValue("Comptable");
    fireEvent.change(screen.getByLabelText("Job title"), {
      target: { value: "Chef comptable" },
    });
    fireEvent.change(screen.getByLabelText("Phone"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(
      await screen.findByText(/Change of ana@lnhc.dz requested/),
    ).toBeInTheDocument();
    expect(form).not.toBeInTheDocument();
    const sent = calls.find((c) => c.method === "PATCH")?.body;
    expect(sent).toEqual({ title: "Chef comptable", phone: null });
  });

  it("edits and deletes from the Comptes list of an administrator", async () => {
    const row = {
      id: "a1",
      email: "ana@lnhc.dz",
      domain_id: "d1",
      domain: "lnhc.dz",
      status: "active",
      display_name: "Ana B",
      first_name: "Ana",
      last_name: "B",
      aliases: [],
      cos: "default",
      quota_bytes: null,
      used_bytes: null,
      usage_pct: null,
      is_admin: false,
      last_login_at: null,
      carbonio_created_at: null,
      last_seen_at: null,
      last_backup_at: "2026-12-10T22:00:00Z",
      last_backup_status: "complete",
      last_backup_type: "full",
      snapshot_count: 3,
      stored_bytes: 10,
      policies: [],
    };
    const calls = fakeApi({
      "GET /api/auth/me": user("super_admin"),
      "GET /api/accounts": page([row]),
      "GET /api/policies": [],
      "GET /api/domains": page([]),
      "GET /api/lists": [],
      "GET /api/org-units": { units: [], unassigned: 0, accounts: 0 },
      "GET /api/mailboxes/options": { ...options, everything: true },
      "GET /api/mailboxes/requests": [],
      "GET /api/mailboxes/a1": ana,
      "POST /api/mail/accounts/a1/close": {
        id: "c1",
        action: "close",
        queued: true,
      },
      "POST /api/mail/accounts/a1/delete": {
        id: "d1",
        action: "delete",
        queued: true,
      },
    });
    window.history.pushState({}, "", "/accounts");
    render(<App />);
    await screen.findByRole("button", { name: /^More actions: / });
    chooseInRow("Deactivate account ana@lnhc.dz");
    expect(
      await screen.findByText(/Deactivation of ana@lnhc.dz requested/),
    ).toBeInTheDocument();
    // One button for the frequent action, the others in the menu.
    const more = screen.getByRole("button", { name: /^More actions: / });
    fireEvent.click(more);
    expect(
      screen.getAllByRole("menuitem").map((i) => i.getAttribute("title")),
    ).toEqual([
      "Deactivate account ana@lnhc.dz",
      "Lock account ana@lnhc.dz",
      "Delete mailbox ana@lnhc.dz",
    ]);
    fireEvent.click(more);
    expect(
      screen.queryByRole("button", { name: "Reactivate account ana@lnhc.dz" }),
    ).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Edit mailbox ana@lnhc.dz" }),
    );
    expect(
      within(await screen.findByRole("dialog")).getByRole("form", {
        name: "Edit mailbox ana@lnhc.dz",
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Identity/ })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    // « Accounts » in the menu closes the form: back to the list.
    fireEvent.click(
      within(screen.getByRole("navigation", { name: "main" })).getByRole(
        "link",
        { name: /Accounts/ },
      ),
    );
    await waitFor(() =>
      expect(
        screen.queryByRole("form", { name: "Edit mailbox ana@lnhc.dz" }),
      ).toBeNull(),
    );
    const crumbs = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(
      within(crumbs).getByRole("link", { name: "Organisation" }),
    ).toHaveAttribute("href", "/");
    // The forms of a row open in a window over the page: visible wherever the list is
    // scrolled; Escape closes it.
    chooseInRow("Delete mailbox ana@lnhc.dz");
    const dialog = await screen.findByRole("dialog", {
      name: "Delete mailbox ana@lnhc.dz",
    });
    expect(
      within(dialog).getByRole("form", { name: "Delete mailbox ana@lnhc.dz" }),
    ).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    chooseInRow("Delete mailbox ana@lnhc.dz");
    const form = await screen.findByRole("form", {
      name: "Delete mailbox ana@lnhc.dz",
    });
    expect(
      screen.queryByRole("form", { name: "Edit mailbox ana@lnhc.dz" }),
    ).toBeNull();
    const button = screen.getByRole("button", {
      name: "Delete from Carbonio for good",
    });
    expect(button).toBeDisabled();
    fireEvent.change(screen.getByPlaceholderText("ana@lnhc.dz"), {
      target: { value: "ana@lnhc.dz" },
    });
    fireEvent.click(button);
    await waitFor(() => expect(form).not.toBeInTheDocument());
    expect(
      calls.find((c) => c.url === "/api/mail/accounts/a1/delete")?.body,
    ).toEqual({ confirm: "ana@lnhc.dz", reason: null });
  });
});
