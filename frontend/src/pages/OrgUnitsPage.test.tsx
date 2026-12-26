import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { App } from "../App";
import type { AccountItem, OrgTree, OrgUnit } from "../api/types";
import i18n from "../i18n";
import { DOMAIN_ID, fakeApi, user } from "../test/fakeApi";
import { orderTree } from "../utils/org";

beforeEach(async () => {
  await i18n.changeLanguage("en");
  localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const unit = (over: Partial<OrgUnit>): OrgUnit => ({
  id: "u",
  code: "0",
  name: "x",
  kind: "other",
  parent_id: null,
  external_id: null,
  path: [],
  direct: 0,
  total: 0,
  needs_parent: false,
  ...over,
});

const dg = unit({
  id: "dg",
  code: "1",
  name: "Direction Générale",
  kind: "dg",
});
const centre = unit({
  id: "dr4",
  code: "4",
  name: "Direction Régionale Centre",
  kind: "dr",
  total: 3,
  contact: {
    phone: "023 93 57 27",
    address: "Zone industrielle Oued Smar BP 159",
    wilaya: "Alger",
  },
});
const kolea = unit({
  id: "u31",
  code: "31",
  name: "Unité Koléa",
  kind: "unit",
  parent_id: "dr4",
  direct: 2,
  total: 2,
});
const blida = unit({
  id: "u36",
  code: "36",
  name: "Antenne Blida",
  kind: "antenna",
  parent_id: "dr4",
  direct: 1,
  total: 1,
  needs_parent: true,
});
const tree: OrgTree = {
  units: [blida, kolea, centre, dg],
  unassigned: 5,
  accounts: 8,
};

it("orders the tree by parent then code", () => {
  expect(
    orderTree(tree.units).map(({ unit: u, depth }) => [u.code, depth]),
  ).toEqual([
    ["1", 0],
    ["4", 0],
    ["31", 1],
    ["36", 1],
  ]);
});

it("shows the tree, imports a file and moves an antenna under a unit", async () => {
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/org-units": tree,
    "POST /api/org-units/import": {
      created: 2,
      updated: 1,
      errors: [{ line: 7, message: "unknown parent 'x'" }],
      tree,
    },
    "PATCH /api/org-units/u36": { ...blida, parent_id: "u31" },
  });
  window.history.pushState({}, "", "/structures");
  render(<App />);
  const table = await screen.findByRole("table");
  expect(within(table).getByText("Antenne Blida")).toBeInTheDocument();
  expect(within(table).getByText("to place")).toBeInTheDocument();
  expect(
    screen.getByText("1 antenna to place under a unit or a DR"),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("link", { name: "5 accounts without a structure" }),
  ).toHaveAttribute("href", "/accounts?f=org%3Anot_set");

  // The Accounts menu has one entry per direction, once opened.
  fireEvent.click(screen.getByRole("button", { name: "Expand Accounts" }));
  const nav = screen.getByRole("list", { name: "Accounts by direction" });
  expect(
    within(nav).getByRole("link", { name: "Direction Régionale Centre" }),
  ).toHaveAttribute("href", "/accounts?f=org%3Aunder%3Adr4");
  expect(within(nav).queryByText("Unité Koléa")).not.toBeInTheDocument();

  const file = new File(["Code;Nom\n1;DG"], "units.csv", { type: "text/csv" });
  fireEvent.change(screen.getByLabelText("File"), {
    target: { files: [file] },
  });
  expect(
    await screen.findByText(
      "2 structure(s) created, 1 updated — line 7: unknown parent 'x'",
    ),
  ).toBeInTheDocument();
  expect(
    calls.find((c) => c.url === "/api/org-units/import")?.body,
  ).toBeInstanceOf(File);

  const row = within(await screen.findByRole("table"))
    .getByText("Antenne Blida")
    .closest("tr") as HTMLElement;
  fireEvent.click(within(row).getByRole("button", { name: "Move" }));
  const select = within(row).getByLabelText('Place "Antenne Blida" under');
  // Not under itself.
  expect(
    within(select).queryByRole("option", { name: /Antenne Blida/ }),
  ).not.toBeInTheDocument();
  fireEvent.change(select, { target: { value: "u31" } });
  fireEvent.click(
    within(select.closest("form") as HTMLElement).getByRole("button", {
      name: "Move",
    }),
  );
  await waitFor(() =>
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({
      parent_id: "u31",
    }),
  );
});

it("filters accounts by direction and assigns the results to a structure", async () => {
  const ana = {
    id: "a1",
    email: "ana@example.org",
    domain_id: DOMAIN_ID,
    domain: "example.org",
    status: "active",
    display_name: "Ana",
    policies: [],
    org_unit_id: "u31",
    org_unit: "Unité Koléa",
    org_path: ["Direction Régionale Centre", "Unité Koléa"],
  } as unknown as AccountItem;
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/org-units": tree,
    "GET /api/lists": [],
    "GET /api/accounts/facets": {
      domains: [],
      cos: [],
      fields: { email: "text", org_unit: "text" },
      groupable: ["org_unit"],
    },
    "GET /api/accounts": { items: [ana], total: 1, limit: 50, offset: 0 },
    "POST /api/org-units/u36/accounts": {
      assigned: 1,
      already: 0,
      refused: 0,
      unknown: [],
      count: 2,
    },
  });
  localStorage.setItem(
    "carborewind.accounts.columns",
    JSON.stringify(["email", "org_unit"]),
  );
  window.history.pushState({}, "", "/accounts?f=org%3Aunder%3Adr4");
  render(<App />);
  expect(
    await screen.findByRole("heading", {
      name: "Accounts — Direction Régionale Centre",
    }),
  ).toBeInTheDocument();
  expect(
    screen.getByText("Structure: Direction Régionale Centre"),
  ).toBeInTheDocument();
  // The breadcrumb names the direction.
  const crumbs = screen.getByRole("navigation", { name: "Breadcrumb" });
  expect(within(crumbs).getByText("Accounts")).toBeInTheDocument();
  expect(
    within(crumbs).getByText("Direction Régionale Centre").closest("li"),
  ).toHaveAttribute("aria-current", "page");
  expect(
    await screen.findByTitle("Direction Régionale Centre › Unité Koléa"),
  ).toHaveTextContent("Unité Koléa");

  fireEvent.click(
    screen.getByRole("button", {
      name: "Assign the result (1) to a structure",
    }),
  );
  fireEvent.change(screen.getByLabelText("Choose a structure…"), {
    target: { value: "u36" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Assign" }));
  expect(await screen.findByText("1 account assigned")).toBeInTheDocument();
  expect(
    calls.find((c) => c.url === "/api/org-units/u36/accounts")?.body,
  ).toEqual({ q: null, filters: ["org:under:dr4"] });

  // The structure picker replaces the structure filter.
  fireEvent.change(screen.getByLabelText("Structure"), {
    target: { value: "org:not_set" },
  });
  await waitFor(() =>
    expect(
      screen
        .getAllByText("Without a structure")
        .some((e) => e.classList.contains("chip")),
    ).toBe(true),
  );
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
    "Accounts",
  );
});

it("edits the code, name and type of a structure; the Accounts menu folds", async () => {
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/org-units": tree,
    "PATCH /api/org-units/u36": { ...blida, kind: "unit", name: "Unité Blida" },
  });
  window.history.pushState({}, "", "/structures");
  render(<App />);
  const table = await screen.findByRole("table");
  const row = within(table)
    .getByText("Antenne Blida")
    .closest("tr") as HTMLElement;
  fireEvent.click(within(row).getByRole("button", { name: "Edit" }));
  const dialog = screen.getByRole("dialog", { name: "Edit the structure" });
  const form = within(dialog).getByRole("form", {
    name: 'Edit "Antenne Blida"',
  });
  const save = within(form).getByRole("button", { name: "Save" });
  expect(save).toBeDisabled();
  // Empty fields show what comes from the direction above.
  expect(within(form).getByLabelText("Phone")).toHaveAttribute(
    "placeholder",
    '023 93 57 27 (from "Direction Régionale Centre")',
  );
  const sample = within(dialog).getByRole("region", {
    name: "In the signature",
  });
  expect(sample).toHaveTextContent(
    "Adresse. Zone industrielle Oued Smar BP 159, Alger",
  );
  fireEvent.change(within(form).getByLabelText("Name"), {
    target: { value: "Unité Blida" },
  });
  fireEvent.change(within(form).getByLabelText("Type"), {
    target: { value: "unit" },
  });
  // Its own wilaya: the address of the direction is no longer taken.
  fireEvent.change(within(form).getByLabelText("Wilaya"), {
    target: { value: "Blida" },
  });
  expect(sample).toHaveTextContent("Adresse. Blida");
  expect(sample).not.toHaveTextContent("Oued Smar");
  expect(sample).toHaveTextContent("Tél. 023 93 57 27");
  fireEvent.change(within(form).getByLabelText("Under"), {
    target: { value: "u31" },
  });
  fireEvent.click(save);
  await waitFor(() =>
    expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({
      name: "Unité Blida",
      kind: "unit",
      parent_id: "u31",
      contact: {
        phone: "",
        fax: "",
        address: "",
        wilaya: "Blida",
        website: "",
      },
    }),
  );
  expect(
    await screen.findByText('Structure "Unité Blida" saved'),
  ).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

  // The Accounts group of the menu closes and opens, and stays as left.
  fireEvent.click(screen.getByRole("button", { name: "Expand Accounts" }));
  const toggle = screen.getByRole("button", { name: "Collapse Accounts" });
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  fireEvent.click(toggle);
  expect(
    screen.queryByRole("list", { name: "Accounts by direction" }),
  ).not.toBeInTheDocument();
  expect(localStorage.getItem("carborewind.nav.accounts")).toBe("closed");
  fireEvent.click(screen.getByRole("button", { name: "Expand Accounts" }));
  expect(
    screen.getByRole("list", { name: "Accounts by direction" }),
  ).toBeInTheDocument();
});

it("assigns pasted addresses to a structure and names the unknown ones", async () => {
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/org-units": tree,
    "POST /api/org-units/u31/accounts": {
      assigned: 2,
      already: 1,
      refused: 1,
      unknown: ["zed@lnhc.dz"],
    },
  });
  window.history.pushState({}, "", "/structures");
  render(<App />);
  const row = within(await screen.findByRole("table"))
    .getByText("Unité Koléa")
    .closest("tr") as HTMLElement;
  const paste = within(row).getByRole("button", { name: "Paste addresses" });
  fireEvent.click(paste);
  expect(paste).toHaveAttribute("aria-expanded", "true");
  const assign = within(row).getByRole("button", { name: "Assign" });
  expect(assign).toBeDisabled();
  fireEvent.change(within(row).getByRole("textbox"), {
    target: { value: "ana@lnhc.dz\nben@lnhc.dz\nzed@lnhc.dz" },
  });
  expect(within(row).getByText("3 addresses")).toBeInTheDocument();
  fireEvent.click(assign);
  const notice = await screen.findByText(/2 accounts assigned/);
  expect(notice).toHaveTextContent("1 already in the list");
  expect(notice).toHaveTextContent("1 refused (domain not managed)");
  expect(notice).toHaveTextContent("1 unknown address: zed@lnhc.dz");
  expect(calls.find((c) => c.method === "POST")?.body).toEqual({
    emails: ["ana@lnhc.dz", "ben@lnhc.dz", "zed@lnhc.dz"],
  });
  fireEvent.click(paste);
  expect(within(row).queryByRole("textbox")).toBeNull();
});

it("adds a structure, and deletes one only once confirmed", async () => {
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/org-units": tree,
    "POST /api/org-units": unit({ id: "u40", code: "40" }),
    "DELETE /api/org-units/u36": { status: 409, body: { detail: "in use" } },
  });
  window.history.pushState({}, "", "/structures");
  render(<App />);
  const table = await screen.findByRole("table");
  const add = screen.getByRole("button", { name: "Add" });
  expect(add).toBeDisabled();
  for (const [label, value] of [
    ["Code", " 40 "],
    ["Name", " Unité Médéa "],
    ["Type", "unit"],
    ["Under", "dr4"],
  ] as const)
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  fireEvent.click(add);
  expect(
    await screen.findByText('Structure "Unité Médéa" added.'),
  ).toBeInTheDocument();
  expect(calls.find((c) => c.method === "POST")?.body).toEqual({
    code: "40",
    name: "Unité Médéa",
    kind: "unit",
    parent_id: "dr4",
  });

  const remove = within(
    within(table).getByText("Antenne Blida").closest("tr") as HTMLElement,
  ).getByRole("button", { name: "Delete" });
  fireEvent.click(remove);
  expect(confirm).toHaveBeenCalledOnce();
  expect(calls.some((c) => c.method === "DELETE")).toBe(false);
  confirm.mockReturnValue(true);
  fireEvent.click(remove);
  expect(await screen.findByText("Error: in use")).toBeInTheDocument();
});
