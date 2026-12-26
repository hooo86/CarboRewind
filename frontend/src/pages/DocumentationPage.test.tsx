import { render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { App } from "../App";
import i18n from "../i18n";
import { fakeApi, user } from "../test/fakeApi";
import {
  CHAPTERS,
  buildDocs,
  committedDocs,
  docPages,
} from "../../scripts/build-docs.mjs";

beforeEach(async () => {
  await i18n.changeLanguage("en");
  localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("the committed documentation is up to date (run: npm run docs)", () => {
  expect(committedDocs()).toBe(buildDocs());
});

it("every page of docs/ is in a chapter", () => {
  expect(CHAPTERS.flatMap(([, slugs]) => slugs).sort()).toEqual(docPages());
});

it("shows the documentation from the main menu, with a download link", async () => {
  fakeApi({
    "GET /api/auth/me": user("restore_operator"),
    "GET /api/org-units": { units: [], unassigned: 0, accounts: 0 },
    "GET /documentation.html": () => ({ body: committedDocs() }),
  });
  window.history.pushState({}, "", "/documentation");
  render(<App />);
  const nav = await screen.findByRole("navigation", { name: "main" });
  expect(
    within(nav).getByRole("link", { name: "Documentation" }),
  ).toHaveAttribute("href", "/documentation");
  const toc = await screen.findByRole("navigation", { name: "Contents" });
  expect(
    within(toc).getByRole("link", { name: "Restauration" }),
  ).toHaveAttribute("href", "#restore");
  expect(
    screen.getByRole("heading", {
      name: "Restauration en masse (plusieurs boîtes en une action)",
    }),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Download (HTML)" })).toHaveAttribute(
    "download",
    "documentation-carborewind.html",
  );
});
