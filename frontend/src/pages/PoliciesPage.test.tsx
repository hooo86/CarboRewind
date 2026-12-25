import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { Policy, PolicyInput } from "../api/types";
import i18n from "../i18n";
import {
  DOMAIN_ID,
  account,
  dashboard,
  fakeApi,
  page,
  user,
} from "../test/fakeApi";
import {
  buildPlan,
  buildSchedule,
  readPlan,
  readSchedule,
} from "./PoliciesPage";

const OTHER_DOMAIN = "d0000000-0000-0000-0000-000000000002";
const domains = page([
  { id: DOMAIN_ID, name: "example.org", account_count: 2 },
  { id: OTHER_DOMAIN, name: "other.org", account_count: 1 },
]);

function policy(over: Partial<Policy> = {}): Policy {
  return {
    id: "p1",
    name: "Nightly",
    target_type: "domain",
    target_id: DOMAIN_ID,
    target_name: "example.org",
    account_ids: [],
    backup_type: "incremental",
    schedule: "0 1 * * *",
    timezone: "Africa/Algiers",
    retention: { last: 0, daily: 14, weekly: 8, monthly: 12 },
    priority: 100,
    enabled: true,
    last_run_at: "2026-11-18T00:00:00Z",
    next_run_at: new Date(Date.now() + 3_600_000).toISOString(),
    created_at: "2026-11-01T00:00:00Z",
    ...over,
  };
}

function open(
  role = user("super_admin"),
  list: Policy[] = [policy()],
  extra = {},
) {
  let created: PolicyInput | undefined;
  let patched: Partial<PolicyInput> | undefined;
  const calls = fakeApi({
    "GET /api/auth/me": role,
    "GET /api/policies": list,
    "GET /api/domains": domains,
    [`GET /api/domains/${DOMAIN_ID}/accounts`]: page([account]),
    "POST /api/policies": (c: { body: unknown }) => {
      created = c.body as PolicyInput;
      return { status: 201, body: policy({ id: "p2", ...created }) };
    },
    "PATCH /api/policies/p1": (c: { body: unknown }) => {
      patched = c.body as Partial<PolicyInput>;
      return { body: policy(patched) };
    },
    "DELETE /api/policies/p1": { status: 204, body: undefined },
    ...extra,
  });
  window.history.pushState({}, "", "/policies");
  render(<App />);
  return { calls, created: () => created, patched: () => patched };
}

beforeEach(async () => {
  await i18n.changeLanguage("en");
  vi.spyOn(window, "confirm").mockReturnValue(true);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("schedule helpers", () => {
  it("reads and builds daily, weekly and custom schedules", () => {
    expect(readSchedule("0 1 * * *")).toEqual({
      preset: "daily",
      time: "01:00",
      day: 0,
    });
    expect(readSchedule("30 22 * * 7")).toEqual({
      preset: "weekly",
      time: "22:30",
      day: 0,
    });
    expect(readSchedule("*/15 * * * *").preset).toBe("custom");
    expect(buildSchedule("daily", "01:05", 0, "")).toBe("5 1 * * *");
    expect(buildSchedule("weekly", "23:00", 6, "")).toBe("0 23 * * 6");
    expect(buildSchedule("custom", "", 0, " 0 2 1 * * ")).toBe("0 2 1 * *");
  });
});

describe("policies page", () => {
  it("lists policies with a readable schedule and retention", async () => {
    open(user("super_admin"), [
      policy(),
      policy({
        id: "p3",
        name: "Weekly full",
        target_type: "global",
        target_id: null,
        target_name: null,
        backup_type: "full",
        schedule: "30 2 * * 0",
        retention: { last: 0, daily: 0, weekly: 0, monthly: 0 },
        enabled: false,
        next_run_at: null,
      }),
      policy({ id: "p4", name: "Odd", schedule: "*/15 * * * *" }),
    ]);
    expect(await screen.findByText("Nightly")).toBeInTheDocument();
    expect(screen.getByText("every day at 01:00")).toBeInTheDocument();
    expect(screen.getByText("every Sunday at 02:30")).toBeInTheDocument();
    expect(screen.getByText("every 15 minutes")).toHaveAttribute(
      "title",
      "*/15 * * * *",
    );
    expect(screen.getAllByText("14 d, 8 wk, 12 mo").length).toBeGreaterThan(0);
    expect(screen.getByText("keep everything")).toBeInTheDocument();
    expect(screen.getByText("All accounts")).toBeInTheDocument();
    expect(screen.getByText("paused")).toBeInTheDocument();
    expect(screen.getAllByText("enabled").length).toBe(2);
    expect(screen.queryByText("never")).not.toBeInTheDocument();
  });

  it("creates a daily domain policy", async () => {
    const { created } = open();
    fireEvent.click(await screen.findByRole("button", { name: "New policy" }));
    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "Nuit" },
    });
    fireEvent.change(screen.getByLabelText("Frequency"), {
      target: { value: "daily" },
    });
    fireEvent.change(screen.getByLabelText("Time"), {
      target: { value: "02:15" },
    });
    fireEvent.change(screen.getByLabelText("Days"), {
      target: { value: "30" },
    });
    fireEvent.change(screen.getByLabelText("Last"), {
      target: { value: "-4" },
    });
    fireEvent.change(screen.getByLabelText("Time zone"), {
      target: { value: "Africa/Algiers" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(created()).toBeDefined());
    expect(created()).toMatchObject({
      name: "Nuit",
      target_type: "domain",
      target_id: DOMAIN_ID,
      schedule: "15 2 * * *",
      timezone: "Africa/Algiers",
      retention: { last: 0, daily: 30, weekly: 8, monthly: 12 },
      enabled: true,
    });
    expect(
      screen.queryByRole("button", { name: "Save" }),
    ).not.toBeInTheDocument();
  });

  it("creates weekly, custom, account and global policies", async () => {
    const { created } = open();
    fireEvent.click(await screen.findByRole("button", { name: "New policy" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "W" } });
    fireEvent.change(screen.getByLabelText("Frequency"), {
      target: { value: "weekly" },
    });
    fireEvent.change(screen.getByLabelText("Day"), { target: { value: "6" } });
    fireEvent.change(screen.getByLabelText("Backup type"), {
      target: { value: "full" },
    });
    fireEvent.change(screen.getByLabelText("Scope"), {
      target: { value: "account" },
    });
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Account"), {
      target: { value: "bob" },
    });
    fireEvent.click(
      await screen.findByRole("button", { name: "bob@example.org" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(created()).toBeDefined());
    expect(created()).toMatchObject({
      target_type: "account",
      target_id: account.id,
      backup_type: "full",
      schedule: "0 1 * * 6",
    });

    fireEvent.click(await screen.findByRole("button", { name: "New policy" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "G" } });
    fireEvent.change(screen.getByLabelText("Scope"), {
      target: { value: "global" },
    });
    fireEvent.change(screen.getByLabelText("Frequency"), {
      target: { value: "custom" },
    });
    fireEvent.change(screen.getByLabelText(/^Cron expression/), {
      target: { value: "0 3 * * 1-5" },
    });
    fireEvent.click(screen.getByLabelText("Enabled"));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(created()?.name).toBe("G"));
    expect(created()).toMatchObject({
      target_type: "global",
      target_id: null,
      schedule: "0 3 * * 1-5",
      enabled: false,
    });
  });

  it("edits, pauses and deletes a policy, and shows API errors", async () => {
    const { calls, patched } = open(user("super_admin"), [policy()], {
      "POST /api/policies": {
        status: 409,
        body: { detail: "a policy with this name exists" },
      },
    });
    const row = (await screen.findByText("Nightly")).closest(
      "tr",
    ) as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: /^Edit policy / }));
    expect(screen.getByLabelText("Scope")).toBeEnabled();
    fireEvent.change(screen.getByLabelText("Time"), {
      target: { value: "03:00" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(patched()?.schedule).toBe("0 3 * * *"));
    expect(patched()).not.toHaveProperty("target_type");

    fireEvent.click(
      within(row).getByRole("button", { name: /^Pause policy / }),
    );
    await waitFor(() => expect(patched()).toEqual({ enabled: false }));
    fireEvent.click(
      within(row).getByRole("button", { name: "Delete policy Nightly" }),
    );
    await waitFor(() =>
      expect(calls.some((c) => c.method === "DELETE")).toBe(true),
    );

    fireEvent.click(screen.getByRole("button", { name: "New policy" }));
    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "Nightly" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "a policy with this name exists",
    );
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("Name")).not.toBeInTheDocument();
  });

  it("changes the target of an existing policy", async () => {
    const { patched } = open(user("super_admin"), [policy()], {
      "GET /api/lists": [
        {
          id: "l1",
          name: "Direction",
          description: null,
          count: 4,
          created_by: "admin",
          created_at: "2026-12-01T00:00:00Z",
          policies: [],
        },
      ],
    });
    const row = (await screen.findByText("Nightly")).closest(
      "tr",
    ) as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: /^Edit policy / }));
    expect(
      screen.getByText(/A new target applies from the next run/),
    ).toBeInTheDocument();
    await screen.findByRole("option", { name: "A list of accounts" });
    fireEvent.change(screen.getByLabelText("Scope"), {
      target: { value: "list" },
    });
    await waitFor(() =>
      expect(
        screen.getByRole("option", { name: "Direction (4)" }),
      ).toBeInTheDocument(),
    );
    fireEvent.change(screen.getByLabelText("A list of accounts"), {
      target: { value: "l1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(patched()).toMatchObject({ target_type: "list", target_id: "l1" }),
    );
    expect(patched()).not.toHaveProperty("account_ids");
  });

  it("adds and removes the accounts of a selection policy", async () => {
    const ana = { ...account, id: "a1", email: "ana@example.org" };
    const ben = { ...account, id: "a2", email: "ben@example.org" };
    const { calls } = open(
      user("super_admin"),
      [
        policy({
          target_type: "accounts",
          target_id: null,
          target_name: null,
          account_ids: ["a1"],
        }),
      ],
      {
        "GET /api/accounts": (c: { url: string }) => ({
          body: c.url.includes("not_in") ? page([ben]) : page([ana]),
        }),
        "PATCH /api/policies/p1": (c: { body: unknown }) => ({
          body: policy({
            target_type: "accounts",
            target_id: null,
            account_ids: (c.body as { account_ids: string[] }).account_ids,
          }),
        }),
      },
    );
    const row = (await screen.findByText("Nightly")).closest(
      "tr",
    ) as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: /^Accounts/ }));
    const panel = await screen.findByRole("region", {
      name: 'Accounts of "Nightly"',
    });
    expect(
      await within(panel).findByText("ana@example.org"),
    ).toBeInTheDocument();
    fireEvent.change(within(panel).getByLabelText("Add an account"), {
      target: { value: "ben" },
    });
    fireEvent.click(
      await within(panel).findByRole("button", { name: "Add ben@example.org" }),
    );
    expect(
      await within(panel).findByText("1 account added."),
    ).toBeInTheDocument();
    const patches = () =>
      calls.filter((c) => c.method === "PATCH").map((c) => c.body);
    expect(patches().at(-1)).toEqual({ account_ids: ["a1", "a2"] });
    fireEvent.click(
      within(panel).getByRole("button", { name: "Remove ana@example.org" }),
    );
    await waitFor(() =>
      expect(patches().at(-1)).toEqual({ account_ids: ["a2"] }),
    );
  });

  it("reports failures to pause or delete", async () => {
    open(user("super_admin"), [policy()], {
      "PATCH /api/policies/p1": { status: 403, body: { detail: "forbidden" } },
      "DELETE /api/policies/p1": { status: 403, body: { detail: "forbidden" } },
    });
    const row = (await screen.findByText("Nightly")).closest(
      "tr",
    ) as HTMLElement;
    fireEvent.click(
      within(row).getByRole("button", { name: /^Pause policy / }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("forbidden");
    vi.mocked(window.confirm).mockReturnValue(false);
    fireEvent.click(
      within(row).getByRole("button", { name: "Delete policy Nightly" }),
    );
  });

  it("plans full and incremental backups day by day", async () => {
    const { created } = open();
    fireEvent.click(await screen.findByRole("button", { name: "New policy" }));
    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "Semaine" },
    });
    // Default plan: incremental every day, full on Friday, at 01:00.
    expect(screen.getByLabelText("Frequency")).toHaveValue("plan");
    expect(screen.queryByLabelText("Backup type")).toBeNull();
    fireEvent.change(screen.getByLabelText("Monday"), {
      target: { value: "none" },
    });
    fireEvent.change(screen.getByLabelText("Sunday"), {
      target: { value: "full" },
    });
    fireEvent.change(screen.getByLabelText("Time"), {
      target: { value: "22:30" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(created()).toBeDefined());
    expect(created()).toMatchObject({
      schedule: "30 22 * * 2,3,4,6",
      backup_type: "incremental",
      full_schedule: "30 22 * * 0,5",
    });
  });

  it("refuses a plan without any backup day", async () => {
    open();
    fireEvent.click(await screen.findByRole("button", { name: "New policy" }));
    for (const day of [
      "Monday",
      "Tuesday",
      "Wednesday",
      "Thursday",
      "Friday",
      "Saturday",
      "Sunday",
    ])
      fireEvent.change(screen.getByLabelText(day), {
        target: { value: "none" },
      });
    expect(
      screen.getByText("Choose at least one day with a backup."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("shows a planned policy and reopens it as a plan", async () => {
    open(user("super_admin"), [
      policy({ schedule: "0 2 * * 0,1,2,3,4,6", full_schedule: "0 2 * * 5" }),
    ]);
    expect(
      await screen.findByText(
        "full : Friday · incremental : Monday, Tuesday, Wednesday, Thursday, Saturday, Sunday — 02:00",
      ),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^Edit policy / }));
    expect(screen.getByLabelText("Frequency")).toHaveValue("plan");
    expect(screen.getByLabelText("Friday")).toHaveValue("full");
    expect(screen.getByLabelText("Monday")).toHaveValue("incremental");
  });

  it("reads and builds week plans", () => {
    expect(readPlan("0 1 1-5 * *", "incremental", null)).toBeNull();
    expect(readPlan("0 1 * * 1", "incremental", "0 2 * * 5")).toBeNull(); // other time
    const plan = readPlan("0 1 * * *", "full", null);
    expect(plan?.days[3]).toBe("full");
    expect(plan && buildPlan(plan)).toEqual({
      schedule: "0 1 * * *",
      backup_type: "full",
      full_schedule: "",
    });
  });

  it("adds a weekly full backup to a nightly incremental", async () => {
    const { created } = open();
    fireEvent.click(await screen.findByRole("button", { name: "New policy" }));
    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "Mixte" },
    });
    fireEvent.change(screen.getByLabelText("Frequency"), {
      target: { value: "daily" },
    });
    fireEvent.change(screen.getByLabelText("Full"), {
      target: { value: "weekly" },
    });
    const times = screen.getAllByLabelText("Time");
    fireEvent.change(times[1] as HTMLElement, { target: { value: "03:30" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(created()).toBeDefined());
    expect(created()).toMatchObject({
      schedule: "0 1 * * *",
      backup_type: "incremental",
      full_schedule: "30 3 * * 0",
    });
  });

  it("shows the volume, the last run and the history of a policy", async () => {
    const run = {
      started_at: "2026-11-20T00:00:00Z",
      finished_at: "2026-11-20T00:42:00Z",
      backup_type: "incremental",
      trigger: "schedule",
      status: "partial",
      accounts: 40,
      succeeded: 39,
      failed: 1,
      pending: 0,
      read_bytes: 2 * 1024 ** 3,
      new_bytes: 1024 ** 3,
      size_bytes: 300 * 1024 ** 3,
    };
    open(
      user("super_admin"),
      [
        policy({
          full_schedule: "0 2 * * 0",
          next_full_run_at: "2026-11-22T01:00:00Z",
          account_count: 40,
          protected_bytes: 300 * 1024 ** 3,
          stored_bytes: 120 * 1024 ** 3,
          snapshot_count: 400,
          last_run: run as never,
        }),
      ],
      { "GET /api/policies/p1/runs": page([run]) },
    );
    const row = (await screen.findByText("Nightly")).closest(
      "tr",
    ) as HTMLElement;
    expect(
      within(row).getByText(/full every Sunday at 02:00/),
    ).toBeInTheDocument();
    expect(within(row).getByText(/^300(\.0)? GB$/)).toBeInTheDocument();
    expect(within(row).getByText("40 accounts")).toBeInTheDocument();
    expect(within(row).getByText("39/40 succeeded")).toBeInTheDocument();
    fireEvent.click(
      within(row).getByRole("button", { name: /History of Nightly/ }),
    );
    const panel = await screen.findByRole("region", {
      name: "History of Nightly",
    });
    expect(await within(panel).findByText("1 failed")).toBeInTheDocument();
    expect(within(panel).getByText("42 min")).toBeInTheDocument();
    expect(within(panel).getByText("scheduled")).toBeInTheDocument();
  });

  it("limits domain admins to their domain", async () => {
    open(user("domain_admin", DOMAIN_ID), [
      policy(),
      policy({
        id: "p5",
        name: "Other",
        target_id: OTHER_DOMAIN,
        target_name: "other.org",
      }),
      policy({
        id: "p6",
        name: "Global",
        target_type: "global",
        target_id: null,
      }),
    ]);
    const own = (await screen.findByText("Nightly")).closest(
      "tr",
    ) as HTMLElement;
    expect(
      within(own).getByRole("button", { name: /^Edit policy / }),
    ).toBeInTheDocument();
    const other = screen.getByText("Other").closest("tr") as HTMLElement;
    // Only the history and the accounts: no run, edit, suspend or delete.
    expect(within(other).getAllByRole("button")).toHaveLength(2);
    expect(
      within(other).getByRole("button", { name: /History/ }),
    ).toBeInTheDocument();
    const glob = screen.getByText("Global").closest("tr") as HTMLElement;
    expect(within(glob).getAllByRole("button")).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "New policy" }));
    const scope = screen.getByLabelText("Scope");
    expect(within(scope).queryByText("All accounts")).not.toBeInTheDocument();
    expect(
      within(screen.getByLabelText("Domain")).queryByText("other.org"),
    ).toBeNull();
  });

  it("shows 'never' for a policy that has not run yet", async () => {
    open(user("viewer"), [
      policy({
        created_at: "2026-11-18T10:00:00Z",
        last_run_at: "2026-11-18T10:00:00Z",
      }),
    ]);
    expect(await screen.findByText("never")).toBeInTheDocument();
  });

  it("shows an empty state, and viewers cannot create", async () => {
    open(user("viewer"), []);
    expect(
      await screen.findByText(/No policy: no backup is scheduled/),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "New policy" }),
    ).not.toBeInTheDocument();
  });
});

describe("dashboard storage", () => {
  it("shows where backups are stored and warns when space is low", async () => {
    fakeApi({
      "GET /api/auth/me": user("super_admin"),
      "GET /api/dashboard": {
        ...dashboard,
        storage: [
          {
            agent: "mx1",
            path: "/var/lib/carborewind/nas/repository",
            kind: "network",
            fstype: "cifs",
            source: "//nas/backups",
            total_bytes: 100 * 1024 ** 3,
            free_bytes: 5 * 1024 ** 3,
            reported_at: "2026-11-18T09:00:00Z",
          },
          {
            agent: "mx2",
            path: "/srv/repo",
            kind: "local",
            fstype: null,
            source: null,
            error: "unreachable",
            reported_at: "2026-11-18T09:00:00Z",
          },
        ],
      },
      "GET /api/jobs": page([]),
      "GET /api/policies": [policy()],
    });
    window.history.pushState({}, "", "/");
    render(<App />);
    fireEvent.click(await screen.findByRole("tab", { name: /^Storage/ }));
    const nas = await screen.findByRole("meter", {
      name: "Backup NAS — //nas/backups",
    });
    expect(nas).toHaveAttribute("aria-valuenow", "95");
    expect(screen.getByText("95 GB / 100 GB (95 %)")).toHaveClass("bad-text");
    expect(screen.getByText("unreachable!")).toBeInTheDocument();
  });
});

describe("dashboard alerts", () => {
  it("warns about unprotected accounts and missing policies", async () => {
    fakeApi({
      "GET /api/auth/me": user("super_admin"),
      "GET /api/dashboard": dashboard,
      "GET /api/jobs": page([]),
      "GET /api/policies": [policy({ enabled: false })],
    });
    window.history.pushState({}, "", "/");
    render(<App />);
    expect(
      await screen.findByText(
        /2 accounts have no successful backup in the last 24 h/,
      ),
    ).toBeInTheDocument();
    expect(await screen.findByText(/No backup policy/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "Create a policy" }));
    expect(
      await screen.findByRole("heading", { name: "Backup policies" }),
    ).toBeInTheDocument();
  });

  it("summarises purge jobs", async () => {
    fakeApi({
      "GET /api/auth/me": user("viewer"),
      "GET /api/jobs": page([
        {
          id: "j9",
          kind: "purge",
          status: "succeeded",
          account_id: null,
          account_email: null,
          backup_type: null,
          attempts: 1,
          progress: { blobs: 12, manifests: 2, freed_bytes: 2048 },
          error: null,
          created_at: "2026-11-18T09:00:00Z",
          started_at: "2026-11-18T09:00:00Z",
          finished_at: "2026-11-18T09:00:02Z",
        },
      ]),
    });
    window.history.pushState({}, "", "/jobs");
    render(<App />);
    expect(
      await screen.findByText(
        "12 object(s) and 2 snapshot(s) deleted, 2 KB freed",
      ),
    ).toBeInTheDocument();
  });
});

describe("run a policy now", () => {
  it("queues its backups and reports the result", async () => {
    const { calls } = open(user("super_admin"), [policy()], {
      "POST /api/policies/p1/run": {
        status: 202,
        body: { queued: 4, skipped_busy: 1, skipped_deleted: 0 },
      },
    });
    fireEvent.click(
      await screen.findByRole("button", { name: /Run policy .* now/ }),
    );
    expect(
      await screen.findByText(/4 backup\(s\) started \(1 already running\)/),
    ).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/policies/p1/run")).toBe(true);
  });

  it("shows a refusal", async () => {
    open(user("super_admin"), [policy()], {
      "POST /api/policies/p1/run": {
        status: 403,
        body: { detail: "forbidden" },
      },
    });
    fireEvent.click(
      await screen.findByRole("button", { name: /Run policy .* now/ }),
    );
    expect(await screen.findByText("Error: forbidden")).toBeInTheDocument();
  });
});
