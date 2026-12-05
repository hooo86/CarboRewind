import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { App } from "../App";
import i18n from "../i18n";
import { fakeApi, user } from "../test/fakeApi";

beforeEach(async () => {
  await i18n.changeLanguage("en");
  URL.createObjectURL = vi.fn(() => "blob:x");
  URL.revokeObjectURL = vi.fn();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("exports the accounts of a domain and the correspondents of a mailbox", async () => {
  const click = vi
    .spyOn(HTMLAnchorElement.prototype, "click")
    .mockImplementation(() => {});
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/domains": {
      items: [
        { id: "d1", name: "lnhc.dz", account_count: 120 },
        { id: "d2", name: "lnhc-dz.com", account_count: 4 },
      ],
      total: 2,
      limit: 200,
      offset: 0,
    },
    "GET /api/accounts": { items: [], total: 0, limit: 15, offset: 0 },
    "POST /api/contacts/export": () => ({
      body: "First Name,E-mail Address\r\n",
      headers: {
        "Content-Disposition": 'attachment; filename="contacts-outlook-x.csv"',
        "X-Contacts-Count": "57",
      },
    }),
  });
  window.history.pushState({}, "", "/contacts-export");
  render(<App />);
  const download = await screen.findByRole("button", {
    name: "Download the CSV",
  });
  expect(download).toBeDisabled();
  fireEvent.click(await screen.findByLabelText(/lnhc\.dz/));
  fireEvent.change(screen.getByLabelText("Mailbox"), {
    target: { value: "Ana@lnhc.dz" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Add" }));
  expect(screen.getByText("ana@lnhc.dz")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Messages received since"), {
    target: { value: "2026-01-01" },
  });
  fireEvent.change(screen.getByLabelText("Encoding"), {
    target: { value: "windows-1252" },
  });
  fireEvent.click(download);
  expect(
    await screen.findByText(
      "57 contact(s) exported into contacts-outlook-x.csv.",
    ),
  ).toBeInTheDocument();
  await waitFor(() => expect(click).toHaveBeenCalled());
  expect(calls.find((c) => c.url === "/api/contacts/export")?.body).toEqual({
    domain_ids: ["d1"],
    include_aliases: false,
    account_ids: [],
    account_emails: ["ana@lnhc.dz"],
    since: "2026-01-01",
    min_messages: 1,
    exclude_internal: true,
    exclude_automated: true,
    category: "",
    encoding: "windows-1252",
  });
});
