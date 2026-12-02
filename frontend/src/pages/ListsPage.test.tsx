import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { App } from "../App";
import i18n from "../i18n";
import type { AccountListInfo } from "../api/types";
import { fakeApi, user } from "../test/fakeApi";
import { parseAddresses } from "./ListsPage";

beforeEach(async () => {
  await i18n.changeLanguage("en");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const direction: AccountListInfo = {
  id: "l1",
  name: "Direction",
  description: "Comité de direction",
  count: 3,
  created_by: "admin",
  created_at: "2026-12-02T10:00:00Z",
  policies: [],
};

it("reads pasted addresses", () => {
  expect(
    parseAddresses("Ana@lnhc.dz\n<ben@lnhc.dz>, ana@lnhc.dz; not-an-address"),
  ).toEqual(["ana@lnhc.dz", "ben@lnhc.dz"]);
});

it("creates a list, adds pasted addresses and schedules its backup", async () => {
  let lists = [direction];
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/lists": () => ({ body: lists }),
    "POST /api/lists": (c: { body: unknown }) => {
      const created = {
        ...direction,
        id: "l2",
        name: (c.body as { name: string }).name,
        description: null,
        count: 0,
      };
      lists = [...lists, created];
      return { status: 201, body: created };
    },
    "POST /api/lists/l1/members": {
      added: 2,
      already: 0,
      refused: 0,
      unknown: ["nobody@lnhc.dz"],
      count: 5,
    },
    "GET /api/policies": [],
    "GET /api/domains": { items: [], total: 0, limit: 200, offset: 0 },
  });
  window.history.pushState({}, "", "/lists");
  render(<App />);
  expect(await screen.findByText("Direction")).toBeInTheDocument();
  expect(screen.getByText("No scheduled backup")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "3" })).toHaveAttribute(
    "href",
    "/accounts?f=list%3Ain%3Al1",
  );

  fireEvent.change(screen.getByLabelText("Name"), {
    target: { value: "Comptabilité" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Create" }));
  expect(
    await screen.findByText('List "Comptabilité" created.'),
  ).toBeInTheDocument();

  fireEvent.click(
    screen.getAllByRole("button", {
      name: "Paste addresses",
    })[0] as HTMLElement,
  );
  fireEvent.change(screen.getByLabelText(/Addresses to add to "Direction"/), {
    target: { value: "ana@lnhc.dz\nben@lnhc.dz\nnobody@lnhc.dz" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Add" }));
  expect(
    await screen.findByText(
      /2 accounts added · 1 unknown address: nobody@lnhc.dz/,
    ),
  ).toBeInTheDocument();
  expect(calls.find((c) => c.url === "/api/lists/l1/members")?.body).toEqual({
    emails: ["ana@lnhc.dz", "ben@lnhc.dz", "nobody@lnhc.dz"],
  });

  // « Schedule the backup » opens a new policy aimed at the list.
  fireEvent.click(
    screen.getAllByRole("button", {
      name: "Schedule the backup",
    })[0] as HTMLElement,
  );
  await waitFor(() => expect(window.location.pathname).toBe("/policies"));
  expect(
    await screen.findByDisplayValue("Backup of list Direction"),
  ).toBeInTheDocument();
  expect(screen.getByDisplayValue("A list of accounts")).toBeInTheDocument();
});
