import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { App } from "../App";
import i18n from "../i18n";
import { fakeApi, user } from "../test/fakeApi";

beforeEach(async () => {
  await i18n.changeLanguage("en");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("lists the locked accounts and unlocks one", async () => {
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/accounts": {
      items: [
        {
          id: "a1",
          email: "ana@lnhc.dz",
          display_name: "Ana",
          status: "locked",
          last_login_at: "2026-11-20T10:00:00Z",
        },
      ],
      total: 1,
      limit: 200,
      offset: 0,
    },
    "POST /api/mail/accounts/a1/unlock": {
      id: "x",
      action: "unlock",
      queued: true,
    },
  });
  window.history.pushState({}, "", "/blocking?tab=accounts");
  render(<App />);
  expect(await screen.findByText("ana@lnhc.dz")).toBeInTheDocument();
  const list = calls.find((c) => c.url.startsWith("/api/accounts?"));
  expect(list?.url).toContain("f=status%3Ain%3Alocked");
  fireEvent.click(screen.getByRole("button", { name: "Unlock" }));
  expect(
    await screen.findByText(
      "ana@lnhc.dz will be unlocked by the agent within a minute.",
    ),
  ).toBeInTheDocument();
  // every blocking feature is a tab of this menu
  for (const name of [
    "Blocked senders",
    "Trusted senders",
    "Spam origin",
    "Blocked IPs",
    "Firewall (pfSense)",
    "Locked accounts",
    "Sending limits",
    "Blacklists (DNSBL)",
  ])
    expect(screen.getByRole("tab", { name })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Blocking" })).toHaveAttribute(
    "href",
    "/blocking",
  );
});

it("adds a trusted sender", async () => {
  const list = {
    revision: 1,
    entries: [
      {
        value: "@partner.example",
        kind: "domain",
        by: "admin",
        at: "2026-11-26T10:00:00Z",
        reason: "supplier",
      },
    ],
    agents: [],
  };
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/mail/trustlist": { ...list, revision: 0, entries: [] },
    "POST /api/mail/trustlist": list,
  });
  window.history.pushState({}, "", "/blocking?tab=trusted");
  render(<App />);
  expect(await screen.findByText("No trusted sender.")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Address or domain"), {
    target: { value: "partner.example" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Trust" }));
  expect(
    await screen.findByText(/partner.example added to the trusted senders/),
  ).toBeInTheDocument();
  const post = calls.find((c) => c.method === "POST");
  expect(post?.url).toBe("/api/mail/trustlist");
});

it("blocks an address on the firewall and gives the pfBlockerNG URL", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  const firewall = {
    blocks: [
      {
        id: "f1",
        network: "45.1.2.3",
        reason: "scan",
        created_by: "admin",
        created_at: "2026-11-30T08:00:00Z",
        expires_at: null,
        expired: false,
        whitelisted: false,
      },
    ],
    settings: {
      include_suspended: true,
      suspended_days: 7,
      exclude: [],
      allowed_sources: [],
      token_set: false,
      token_hint: null,
      token_created_at: null,
      last_fetch: null,
    },
    whitelist: ["192.168.3.15"],
    counts: { manual: 1, automatic: 0, excluded: 0, ipv4: 1, ipv6: 0 },
    paths: {
      ipv4: "/api/feeds/firewall/{token}/ipv4.txt",
      ipv6: "/api/feeds/firewall/{token}/ipv6.txt",
    },
  };
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/firewall": firewall,
    "POST /api/firewall/blocks": { status: 201, body: firewall.blocks[0] },
    "POST /api/firewall/blocks/remove": { status: 204, body: null },
    "POST /api/firewall/token": { token: "secret-token-value" },
    "PUT /api/firewall/settings": firewall.settings,
  });
  window.history.pushState({}, "", "/blocking?tab=firewall");
  render(<App />);
  expect(await screen.findByText("45.1.2.3")).toBeInTheDocument();
  expect(screen.getByText("192.168.3.15")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Address or network"), {
    target: { value: "203.0.113.0/24" },
  });
  fireEvent.change(screen.getByLabelText("Duration"), {
    target: { value: "7" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Block" }));
  expect(
    await screen.findByText(/203.0.113.0\/24 is added to the firewall list/),
  ).toBeInTheDocument();
  expect(calls.find((c) => c.url === "/api/firewall/blocks")?.body).toEqual({
    ip: "203.0.113.0/24",
    reason: null,
    days: 7,
  });
  fireEvent.click(screen.getByRole("button", { name: "Generate the URL" }));
  const url = (await screen.findByLabelText("IPv4 URL")) as HTMLInputElement;
  expect(url.value).toBe(
    `${window.location.origin}/api/feeds/firewall/secret-token-value/ipv4.txt`,
  );
  fireEvent.change(
    screen.getByLabelText(/Addresses allowed to download the list/),
    { target: { value: "192.168.3.254" } },
  );
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() =>
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
      include_suspended: true,
      suspended_days: 7,
      exclude: [],
      allowed_sources: ["192.168.3.254"],
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Unblock" }));
  await waitFor(() =>
    expect(
      calls.find((c) => c.url === "/api/firewall/blocks/remove")?.body,
    ).toEqual({ ip: "45.1.2.3" }),
  );
});

it("is reserved to super administrators", async () => {
  fakeApi({ "GET /api/auth/me": user("viewer") });
  window.history.pushState({}, "", "/blocking");
  render(<App />);
  expect(await screen.findByRole("alert")).toBeInTheDocument();
});
