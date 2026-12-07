import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { App } from "../App";
import { setCsrfToken } from "../api/client";
import i18n from "../i18n";
import { fakeApi, user } from "../test/fakeApi";

const TEMPLATE = {
  id: "t1",
  name: "Signature LNHC",
  html: "<p><b>{{display_name}}</b></p>",
  logo: "",
  logo_width: 110,
  set_new: true,
  set_reply: true,
  keep_personal: true,
  max_length: 10240,
};

const VIEW = {
  templates: [TEMPLATE, { ...TEMPLATE, id: "t2", name: "Courte" }],
  fields: [
    { key: "display_name", label: "Nom affiché" },
    { key: "title", label: "Fonction" },
  ],
  last: {
    batch: "b1",
    op: "set",
    at: "2026-12-07T10:00:00Z",
    by: "admin",
    name: "Signature LNHC",
    total: 120,
    too_long: 0,
    pending: 0,
    done: 117,
    failed: 1,
    kept: 2,
    errors: [{ email: "ben@lnhc.dz", error: "account.NO_SUCH_ACCOUNT" }],
  },
};

const PREVIEW = {
  count: 2,
  too_long: [],
  unknown: ["nobody@lnhc.dz"],
  removed: [],
  samples: [
    {
      email: "ana@lnhc.dz",
      html: "<p><b>Ana</b><br>Ingénieure</p>",
      text: "Ana\nIngénieure",
      length: 31,
    },
  ],
};

function open() {
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/signatures": VIEW,
    "GET /api/lists": [
      {
        id: "l1",
        name: "Direction",
        description: null,
        count: 12,
        created_by: null,
        created_at: "2026-12-01T00:00:00Z",
        policies: [],
      },
    ],
    "GET /api/org-units": { units: [], unassigned: 0, accounts: 0 },
    "PUT /api/signatures/templates/t1": (c: { body: unknown }) => ({
      body: { ...(c.body as object), id: "t1", removed: ["<script>"] },
    }),
    "POST /api/signatures/templates": (c: { body: unknown }) => ({
      status: 201,
      body: { ...(c.body as object), id: "t3", removed: [] },
    }),
    "DELETE /api/signatures/templates/t2": { status: 204, body: undefined },
    "POST /api/signatures/preview": PREVIEW,
    "POST /api/signatures/apply": {
      status: 202,
      body: { queued: 2, too_long: 0, batch: "b2" },
    },
  });
  window.history.pushState({}, "", "/signatures");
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
  setCsrfToken(undefined);
});

it("edits the template, previews and applies it to a list", async () => {
  const calls = open();
  // The last run.
  const last = await screen.findByRole("table", { name: "Last run" });
  expect(within(last).getByText("117")).toBeInTheDocument();
  expect(screen.getByText(/ben@lnhc.dz/)).toBeInTheDocument();

  // Insert a field at the end of the HTML, then save.
  const html = screen.getByLabelText("Signature (HTML)");
  (html as HTMLTextAreaElement).setSelectionRange(
    TEMPLATE.html.length,
    TEMPLATE.html.length,
  );
  fireEvent.click(screen.getByRole("button", { name: "Title" }));
  expect(html).toHaveValue("<p><b>{{display_name}}</b></p>{{title}}");
  fireEvent.click(screen.getByLabelText(/Do not replace a default signature/));
  fireEvent.click(screen.getByRole("button", { name: "Save the template" }));
  expect(
    await screen.findByText("Removed from the HTML: <script>"),
  ).toBeInTheDocument();
  const put = calls.find((c) => c.method === "PUT");
  expect(put?.body).toEqual({
    name: TEMPLATE.name,
    logo: "",
    logo_width: 110,
    set_new: true,
    set_reply: true,
    max_length: 10240,
    html: "<p><b>{{display_name}}</b></p>{{title}}",
    keep_personal: false,
  });

  // Target a list, preview, apply.
  fireEvent.click(screen.getByLabelText("An account list"));
  fireEvent.change(screen.getByLabelText("List"), { target: { value: "l1" } });
  fireEvent.click(screen.getByRole("button", { name: "Preview" }));
  expect(await screen.findByText("2 mailboxes")).toBeInTheDocument();
  expect(
    screen.getByText("1 unknown address: nobody@lnhc.dz"),
  ).toBeInTheDocument();
  expect(
    screen.getByTitle("Preview of the signature of ana@lnhc.dz"),
  ).toHaveAttribute("sandbox", "");
  const preview = calls.find((c) => c.url === "/api/signatures/preview");
  expect(preview?.body).toMatchObject({
    target: { mode: "list", list_id: "l1" },
    email: null,
  });
  fireEvent.click(
    screen.getByRole("button", { name: "Set the signature on 2 mailboxes" }),
  );
  expect(
    await screen.findByText("2 mailboxes will be updated by the agent."),
  ).toBeInTheDocument();
  const apply = calls.find((c) => c.url === "/api/signatures/apply");
  expect(apply?.body).toEqual({
    template_id: "t1",
    target: { mode: "list", list_id: "l1" },
    op: "set",
    expected: 2,
  });
  expect(window.confirm).toHaveBeenCalled();
});

it("pastes addresses and removes the signature", async () => {
  const calls = open();
  fireEvent.click(await screen.findByLabelText("Addresses"));
  fireEvent.change(screen.getByLabelText(/Addresses \(one per line/), {
    target: { value: "Ana@lnhc.dz\nnobody@lnhc.dz" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Preview" }));
  fireEvent.click(
    await screen.findByRole("button", {
      name: "Remove this signature from 2 mailboxes",
    }),
  );
  await screen.findByText("2 mailboxes will be updated by the agent.");
  const apply = calls.find((c) => c.url === "/api/signatures/apply");
  expect(apply?.body).toEqual({
    template_id: "t1",
    target: { mode: "emails", emails: ["ana@lnhc.dz", "nobody@lnhc.dz"] },
    op: "remove",
    expected: 2,
  });
  // The template was not changed: not saved again.
  expect(calls.some((c) => c.method === "PUT")).toBe(false);
});

it("creates a second signature with a logo, applies it, deletes another", async () => {
  const calls = open();
  fireEvent.click(
    await screen.findByRole("button", {
      name: "New signature (copy of this one)",
    }),
  );
  const name = screen.getByLabelText(/Signature name/);
  expect(name).toHaveValue("Signature LNHC (copy)");
  fireEvent.change(name, { target: { value: "Courte réponse" } });
  fireEvent.change(screen.getByLabelText("Image address (https)"), {
    target: { value: "https://www.lnhc-dz.com/logo.png" },
  });
  expect(screen.getByAltText("Logo")).toHaveAttribute(
    "src",
    "https://www.lnhc-dz.com/logo.png",
  );
  fireEvent.click(screen.getByLabelText("Addresses"));
  fireEvent.change(screen.getByLabelText(/Addresses \(one per line/), {
    target: { value: "ana@lnhc.dz" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Preview" }));
  fireEvent.click(
    await screen.findByRole("button", {
      name: "Set the signature on 2 mailboxes",
    }),
  );
  await screen.findByText("2 mailboxes will be updated by the agent.");
  // Not saved yet: created first, then applied with the new id.
  const post = calls.find(
    (c) => c.method === "POST" && c.url === "/api/signatures/templates",
  );
  expect(post?.body).toMatchObject({
    name: "Courte réponse",
    logo: "https://www.lnhc-dz.com/logo.png",
    logo_width: 110,
  });
  const apply = calls.find((c) => c.url === "/api/signatures/apply");
  expect(apply?.body).toMatchObject({ template_id: "t3", op: "set" });

  fireEvent.change(screen.getByLabelText("Signature"), {
    target: { value: "t2" },
  });
  expect(screen.getByLabelText(/Signature name/)).toHaveValue("Courte");
  fireEvent.click(screen.getByRole("button", { name: "Delete" }));
  expect(
    await screen.findByText("Template “Courte” deleted."),
  ).toBeInTheDocument();
  expect(
    within(screen.getByLabelText("Signature")).queryByText("Courte"),
  ).toBeNull();
});
