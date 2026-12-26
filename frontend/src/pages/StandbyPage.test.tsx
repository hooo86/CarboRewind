import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { App } from "../App";
import { setCsrfToken } from "../api/client";
import i18n from "../i18n";
import { fakeApi, user } from "../test/fakeApi";
import { chooseInRow } from "../test/rowMenu";

const VIEW = {
  config: { enabled: true, interval_minutes: 15 },
  agents: [
    {
      id: "p1",
      name: "mx1",
      hostname: "mail.lnhc.dz",
      role: "primary",
      status: "active",
      last_heartbeat_at: "2026-11-22T10:00:00Z",
    },
    {
      id: "e1",
      name: "old1",
      hostname: "mail.example.org",
      role: "primary",
      status: "pending",
      last_heartbeat_at: null,
    },
    {
      id: "s1",
      name: "secours",
      hostname: "mail.lnhc.dz",
      role: "standby",
      status: "active",
      last_heartbeat_at: "2026-11-22T10:00:00Z",
    },
  ],
  accounts: 120,
  synced: 118,
  partial: 1,
  failed: 1,
  never: 1,
  behind: 3,
  pending_jobs: 2,
  oldest_waiting_at: "2026-11-22T09:20:00Z",
  lag_seconds: 2400,
  last_applied_at: "2026-11-22T09:58:00Z",
  problems: [
    {
      email: "ben@lnhc.dz",
      status: "failed",
      error: "mail.QUOTA_EXCEEDED",
      applied_at: "2026-11-22T09:50:00Z",
    },
  ],
};

const UPDATE = {
  published: { version: "0.2~dev2+abc", size: 40_000_000 },
  auto: false,
  agents: [
    {
      id: "p1",
      name: "mx1",
      role: "primary",
      status: "active",
      version: "0.2~dev2+abc",
      requested: false,
      last: null,
    },
    {
      id: "s1",
      name: "secours",
      role: "standby",
      status: "active",
      version: "0.1~dev1+old",
      requested: false,
      last: {
        version: "0.2~dev1+abc",
        ok: false,
        error: "no update key in the installed package",
        at: "2026-11-22T10:00:00Z",
      },
    },
  ],
};

function open(role = user("super_admin"), view = VIEW, updates = UPDATE) {
  const calls = fakeApi({
    "GET /api/auth/me": role,
    "GET /api/standby": view,
    "PUT /api/standby/settings": { enabled: true, interval_minutes: 30 },
    "POST /api/standby/sync-now": { queued: 3 },
    "PUT /api/standby/agents/s1/role": { id: "s1", role: "primary" },
    "POST /api/agents/e1/revoke": { id: "e1" },
    "POST /api/agents": {
      status: 201,
      body: {
        id: "n1",
        name: "secours-vm",
        enrollment_token: "tok-0123456789abcdefghij",
        enrollment_expires_at: "2026-11-22T11:00:00Z",
      },
    },
    "GET /api/agents/update": updates,
    "POST /api/agents/s1/upgrade": {
      ...UPDATE,
      agents: [UPDATE.agents[0], { ...UPDATE.agents[1], requested: true }],
    },
    "POST /api/agents/s1/token": {
      id: "s1",
      name: "secours",
      enrollment_token: "tok-again-0123456789abc",
      enrollment_expires_at: "2026-11-22T11:00:00Z",
    },
    "POST /api/standby/promote": { promoted: "secours", demoted: ["mx1"] },
  });
  window.history.pushState({}, "", "/standby");
  render(<App />);
  return calls;
}

beforeEach(async () => {
  await i18n.changeLanguage("en");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  setCsrfToken(undefined);
});

it("shows the delay, the problems and changes the settings", async () => {
  const calls = open();
  expect(await screen.findByText("40 minutes")).toBeInTheDocument();
  expect(screen.getByText("118 / 120")).toBeInTheDocument();
  expect(screen.getByText("mail.QUOTA_EXCEEDED")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Synchronise now" }));
  expect(await screen.findByRole("status")).toHaveTextContent(
    "3 replays queued.",
  );
  const form = screen.getByRole("form", { name: "Settings" });
  fireEvent.change(
    within(form).getByLabelText("Maximum delay wanted (minutes)"),
    {
      target: { value: "30" },
    },
  );
  fireEvent.click(within(form).getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Settings saved.")).toBeInTheDocument();
  const put = calls.find((c) => c.url === "/api/standby/settings");
  expect(put?.body).toEqual({ enabled: true, interval_minutes: 30 });
  expect(screen.queryByRole("button", { name: "Make standby" })).toBeNull();
  // The role is not changed by a stray click.
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  fireEvent.click(screen.getByRole("button", { name: "Make primary" }));
  expect(confirm).toHaveBeenLastCalledWith(
    expect.stringMatching(/^Give secours the primary role\? .*not a switch/),
  );
  expect(calls.some((c) => c.url.endsWith("/role"))).toBe(false);
  confirm.mockReturnValue(true);
  fireEvent.click(screen.getByRole("button", { name: "Make primary" }));
  expect(await screen.findByText("secours: role primary.")).toBeInTheDocument();
  expect(screen.getByText("never enrolled")).toBeInTheDocument();
  // Removing is apart, in the menu of the row; the primary agent has none.
  const row = (name: string) =>
    screen
      .getAllByText(name)
      .map((e) => e.closest("tr") as HTMLElement)[0] as HTMLElement;
  expect(
    within(row("mx1")).queryByRole("button", { name: /^More/ }),
  ).toBeNull();
  chooseInRow("Remove agent old1", row("old1"));
  expect(
    await screen.findByText("Agent old1 removed (revoked)."),
  ).toBeInTheDocument();
});

it("switches to the standby server after typing its name", async () => {
  const calls = open();
  fireEvent.click(
    await screen.findByRole("button", { name: "Switch to secours" }),
  );
  const form = screen.getByRole("form", {
    name: "Switch to the standby server",
  });
  const go = within(form).getByRole("button", { name: "Switch" });
  expect(go).toBeDisabled();
  fireEvent.change(within(form).getByLabelText(/Type the agent's name/), {
    target: { value: "secours" },
  });
  fireEvent.click(go);
  expect(
    await screen.findByText("secours is now the primary server."),
  ).toBeInTheDocument();
  const post = calls.find((c) => c.url === "/api/standby/promote");
  expect(post?.body).toEqual({ agent_id: "s1", confirm: "secours" });
});

it("explains what is missing", async () => {
  open(user("super_admin"), {
    ...VIEW,
    config: { enabled: false, interval_minutes: 15 },
    agents: VIEW.agents.slice(0, 1),
    problems: [],
  });
  expect(
    await screen.findByText(/No agent has the standby role/),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Synchronise now" }),
  ).toBeDisabled();
  expect(screen.queryByRole("button", { name: /Switch to/ })).toBeNull();
});

it("adds an agent and shows the command to paste, or a new token for an agent", async () => {
  const calls = open();
  await screen.findByText("40 minutes");
  fireEvent.click(screen.getByText("Add an agent"));
  const create = screen.getByRole("button", { name: "Create the token" });
  expect(create).toBeDisabled();
  fireEvent.change(screen.getByLabelText("Agent name"), {
    target: { value: "secours-vm" },
  });
  fireEvent.change(screen.getByLabelText("Carbonio server name"), {
    target: { value: "mail.lnhc.dz" },
  });
  fireEvent.click(create);
  expect(
    await screen.findByText(
      "echo 'tok-0123456789abcdefghij' | sudo carborewind-agent enroll",
    ),
  ).toBeInTheDocument();
  const post = calls.find(
    (c) => c.method === "POST" && c.url === "/api/agents",
  );
  expect(post?.body).toEqual({
    name: "secours-vm",
    hostname: "mail.lnhc.dz",
    role: "standby",
  });

  // An enrolled agent asks for a confirmation first.
  vi.spyOn(window, "confirm").mockReturnValue(true);
  fireEvent.click(
    within(
      within(screen.getByRole("region", { name: "Agents" }))
        .getByText("secours")
        .closest("tr") as HTMLElement,
    ).getByRole("button", { name: "New token" }),
  );
  expect(
    await screen.findByText(
      "echo 'tok-again-0123456789abc' | sudo carborewind-agent enroll",
    ),
  ).toBeInTheDocument();
  expect(window.confirm).toHaveBeenCalled();
});

it("updates an agent to the signed package of the server", async () => {
  const calls = open();
  const card = await screen.findByRole("table", { name: "Agent updates" });
  expect(within(card).getByText("up to date")).toBeInTheDocument();
  expect(
    within(card).getByText(/refused: no update key in the installed package/),
  ).toBeInTheDocument();
  const row = within(card).getByText("secours").closest("tr") as HTMLElement;
  fireEvent.click(within(row).getByRole("button", { name: "Update" }));
  expect(
    await screen.findByText(/secours will install 0\.2~dev2\+abc/),
  ).toBeInTheDocument();
  expect(
    calls.some(
      (c) => c.method === "POST" && c.url === "/api/agents/s1/upgrade",
    ),
  ).toBe(true);
});

it("forgets an old refusal once the agent runs the package offered", async () => {
  const [mx1, secours] = UPDATE.agents as [
    (typeof UPDATE.agents)[0],
    (typeof UPDATE.agents)[0],
  ];
  open(user("super_admin"), VIEW, {
    ...UPDATE,
    agents: [mx1, { ...secours, version: UPDATE.published.version }],
  });
  const card = await screen.findByRole("table", { name: "Agent updates" });
  expect(within(card).getAllByText("up to date")).toHaveLength(2);
  expect(within(card).queryByText(/refused/)).toBeNull();
});
