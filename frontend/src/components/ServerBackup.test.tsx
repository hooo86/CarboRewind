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

const base = {
  enabled: false,
  schedule: "20 2 * * *",
  timezone: "UTC",
  keep: 14,
  key_set: false,
  key_id: null,
  key_created_at: null,
  last: null,
  next_run: null,
  copy2: true,
  runs: [],
};

it("creates the key once, schedules and runs a server backup", async () => {
  let state: Record<string, unknown> = { ...base };
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/server-backup": () => ({ body: state }),
    "POST /api/server-backup/key": () => {
      state = {
        ...state,
        key_set: true,
        key_id: "0123456789abcdef",
        key_created_at: "2026-11-30T10:00:00Z",
      };
      return {
        body: {
          private_key: "crsbk1_SECRETKEYVALUE",
          key_id: "0123456789abcdef",
        },
      };
    },
    "PUT /api/server-backup": (c: { body: unknown }) => {
      state = {
        ...state,
        ...(c.body as object),
        next_run: "2026-12-01T02:20:00Z",
      };
      return { body: state };
    },
    "POST /api/server-backup/run": {
      status: 202,
      body: {
        id: "j1",
        status: "queued",
        created_at: "2026-11-30T10:00:00Z",
        finished_at: null,
        error: null,
        manual: true,
      },
    },
  });
  window.history.pushState({}, "", "/settings?tab=serverBackup");
  render(<App />);
  expect(
    await screen.findByText("No key: create it before the first backup."),
  ).toBeInTheDocument();
  expect(screen.getByLabelText("Back up automatically")).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Create the key" }));
  const key = (await screen.findByLabelText(
    "Private key 0123456789abcdef",
  )) as HTMLTextAreaElement;
  expect(key.value).toBe("crsbk1_SECRETKEYVALUE");
  const done = screen.getByRole("button", { name: "Done" });
  expect(done).toBeDisabled();
  fireEvent.click(screen.getByLabelText("I stored the key in a safe place"));
  fireEvent.click(done);
  expect(screen.queryByText("crsbk1_SECRETKEYVALUE")).toBeNull();
  expect(await screen.findByText(/Key 0123456789abcdef/)).toBeInTheDocument();

  fireEvent.click(screen.getByLabelText("Back up automatically"));
  fireEvent.change(screen.getByLabelText("Frequency"), {
    target: { value: "20 2,14 * * *" },
  });
  fireEvent.change(screen.getByLabelText("Archives kept"), {
    target: { value: "30" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() =>
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
      enabled: true,
      schedule: "20 2,14 * * *",
      timezone: "UTC",
      keep: 30,
    }),
  );
  expect(await screen.findByText(/Next backup:/)).toBeInTheDocument();
  expect(screen.getByText(/mirrored onto NAS 02/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Back up now" }));
  expect(
    await screen.findByText(/the agent stores it on the NAS/),
  ).toBeInTheDocument();
});
