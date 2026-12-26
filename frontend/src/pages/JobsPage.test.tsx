import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { App } from "../App";
import i18n from "../i18n";
import { fakeApi, job, user } from "../test/fakeApi";

beforeEach(async () => {
  await i18n.changeLanguage("en");
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("shows the throughput, sorts and pages the jobs", async () => {
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/jobs": {
      items: [job({ throughput_bps: 12_400_000, bytes_done: 5 * 1024 ** 3 })],
      total: 60,
      limit: 50,
      offset: 0,
    },
  });
  window.history.pushState({}, "", "/jobs");
  render(<App />);
  expect(await screen.findByText("12.4 MB/s")).toBeInTheDocument();
  expect(screen.getByText(/GB read/)).toBeInTheDocument();
  expect(screen.getByText("1–50 of 60")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /^Duration/ }));
  await waitFor(() =>
    expect(calls.some((c) => c.url.includes("sort=duration"))).toBe(true),
  );
  fireEvent.click(screen.getByRole("button", { name: "Next" }));
  await waitFor(() =>
    expect(calls.some((c) => c.url.includes("offset=50"))).toBe(true),
  );
});

it("lists what the dashboard counts: recent failures not recovered", async () => {
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/jobs": {
      items: [job({ kind: "standby_sync", status: "failed" })],
      total: 1,
      limit: 50,
      offset: 0,
    },
  });
  const last = () =>
    new URLSearchParams(
      calls
        .filter((c) => c.url.startsWith("/api/jobs?"))
        .at(-1)
        ?.url.split("?")[1],
    );
  window.history.pushState(
    {},
    "",
    "/jobs?status=failed&hours=24&unresolved=1",
  );
  render(<App />);
  expect(
    await screen.findByRole("cell", { name: /standby replay/ }),
  ).toBeInTheDocument();
  expect(last().get("hours")).toBe("24");
  expect(last().get("unresolved")).toBe("true");
  expect(screen.getByLabelText("Period")).toHaveValue("24");

  const box = screen.getByRole("checkbox", { name: "Hide recovered failures" });
  expect(box).toBeChecked();
  fireEvent.click(box);
  await waitFor(() => expect(last().has("unresolved")).toBe(false));
  fireEvent.click(box);
  await waitFor(() => expect(last().get("unresolved")).toBe("true"));

  fireEvent.change(screen.getByLabelText("Period"), {
    target: { value: "168" },
  });
  await waitFor(() => expect(last().get("hours")).toBe("168"));
  fireEvent.change(screen.getByLabelText("Period"), { target: { value: "" } });
  await waitFor(() => expect(last().has("hours")).toBe(false));

  // The box only means something for the failures.
  fireEvent.change(screen.getByLabelText("Filter"), {
    target: { value: "succeeded" },
  });
  await waitFor(() => expect(last().get("status")).toBe("succeeded"));
  expect(last().has("unresolved")).toBe(false);
  expect(screen.queryByRole("checkbox")).toBeNull();
  expect(window.location.search).toBe("?status=succeeded");
});

it("says a failure in plain words, the technical message on demand", async () => {
  const raw = "client.BAD_RESPONSE: non-JSON answer (HTTP 502): '<html>'";
  fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/jobs": {
      items: [
        job({ status: "failed", error: raw }),
        job({ id: "j2", status: "failed", error: "mailbox is locked" }),
      ],
      total: 2,
      limit: 50,
      offset: 0,
    },
  });
  window.history.pushState({}, "", "/jobs");
  render(<App />);
  expect(
    await screen.findByText(/Carbonio did not answer/),
  ).toBeInTheDocument();
  expect(screen.getByText(raw)).not.toBeVisible();
  fireEvent.click(screen.getByText("Technical detail"));
  expect(screen.getByText(raw)).toBeVisible();
  // A short message needs no detail.
  expect(screen.getByText("mailbox is locked")).toBeInTheDocument();
  expect(screen.getAllByText("Technical detail")).toHaveLength(1);
});
