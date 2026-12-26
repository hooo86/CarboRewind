import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { App } from "../App";
import i18n from "../i18n";
import { fakeApi, user } from "../test/fakeApi";

beforeEach(async () => {
  localStorage.clear();
  await i18n.changeLanguage("en");
});

afterEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

async function open(path: string, role = user("super_admin")) {
  fakeApi({ "GET /api/auth/me": role });
  window.history.pushState({}, "", path);
  const view = render(<App />);
  const nav = await screen.findByRole("navigation", { name: "main" });
  return { ...view, nav };
}
const sections = (nav: HTMLElement) =>
  within(nav)
    .getAllByRole("button")
    .map((b) => b.textContent)
    .filter(Boolean);

it("groups the pages under headings that close, and stay as left", async () => {
  const { nav, unmount } = await open("/jobs");
  expect(sections(nav)).toEqual([
    "Organisation",
    "Backup",
    "Watch",
    "Configuration",
  ]);
  const heading = within(nav).getByRole("button", { name: "Backup" });
  const jobs = () => within(nav).queryByRole("link", { name: "Jobs" });
  expect(jobs()).toHaveAttribute("aria-current", "page");
  fireEvent.click(heading);
  expect(heading).toHaveAttribute("aria-expanded", "false");
  expect(jobs()).toBeNull();
  expect(heading).toHaveClass("current"); // its page is the one shown
  unmount();

  const again = await open("/jobs");
  const kept = within(again.nav).getByRole("button", { name: "Backup" });
  expect(kept).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(kept);
  expect(
    within(again.nav).getByRole("link", { name: "Jobs" }),
  ).toBeInTheDocument();
});

it("keeps the Carbonio update in the settings only", async () => {
  const { nav } = await open("/carbonio-upgrade");
  expect(within(nav).queryByRole("link", { name: /Carbonio update/ })).toBeNull();
  expect(within(nav).getByRole("link", { name: "Settings" })).toHaveClass(
    "active",
  );
});

it("shows a viewer the sections it may use", async () => {
  localStorage.setItem("carborewind.nav.closed", "not json");
  const { nav } = await open("/jobs", user("viewer"));
  expect(sections(nav)).toEqual(["Organisation", "Backup"]);
  expect(within(nav).queryByRole("link", { name: "Archives" })).toBeNull();
});
