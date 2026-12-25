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

const steps = [
  { id: "check", label: "Vérification du serveur" },
  { id: "packages", label: "Installation des paquets Carbonio CE" },
  { id: "replicate", label: "Recréation des boîtes depuis les sauvegardes" },
];
const defaults = {
  hostname: "mail.lnhc.dz",
  domains: ["lnhc.dz", "lnhc-dz.com"],
  api_host: "carborewind.lnhc.dz",
  api_ip: "192.168.8.41",
  packages: ["carbonio-mta", "carbonio-appserver"],
  agent_package: true,
  storage_ready: true,
  copy2: true,
  accounts: 120,
};

it("checks the VM, confirms its key and starts the rebuild", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  let state: Record<string, unknown> = { status: "idle" };
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/rebuild": () => ({ body: { state, defaults, steps } }),
    "POST /api/rebuild/check": {
      fingerprint: "SHA256:abcdef",
      key_type: "ssh-ed25519",
      system: "Ubuntu 22.04.4 LTS",
      memory_gb: 15.6,
      disk_gb: 180,
      carbonio_installed: false,
      current_hostname: "ubuntu",
      problems: [],
    },
    "POST /api/rebuild/start": () => {
      state = {
        status: "running",
        target: { ip: "192.168.8.50", hostname: "mail.lnhc.dz" },
        current: "packages",
        created_by: "admin",
        created_at: "2026-12-01T10:00:00Z",
        steps: {
          check: { status: "done", log: [], error: null },
          packages: {
            status: "running",
            log: ["Setting up carbonio-mta"],
            error: null,
          },
          replicate: { status: "pending", log: [], error: null },
        },
      };
      return { status: 202, body: { state } };
    },
  });
  window.history.pushState({}, "", "/rebuild");
  render(<App />);
  expect(
    await screen.findByRole("heading", { name: "1. New VM" }),
  ).toBeInTheDocument();
  expect(screen.getByLabelText("Full server name")).toHaveValue("mail.lnhc.dz");
  expect(screen.getByText(/lnhc-dz\.com/)).toBeInTheDocument();
  const start = screen.getByRole("button", { name: "Start the rebuild" });
  expect(start).toBeDisabled();

  fireEvent.change(screen.getByLabelText("IP address"), {
    target: { value: "192.168.8.50" },
  });
  fireEvent.change(screen.getByLabelText("Password"), {
    target: { value: "Root-Pass-123" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Test the connection" }));
  expect(await screen.findByText("SHA256:abcdef")).toBeInTheDocument();
  expect(screen.getByText(/15.6 GB of memory/)).toBeInTheDocument();
  fireEvent.change(
    screen.getByLabelText("Repository key (content of repository.key)"),
    { target: { value: "a2V5" } },
  );
  expect(start).toBeDisabled(); // the fingerprint is not confirmed yet
  fireEvent.click(screen.getByLabelText(/I checked that this is the new VM/));
  expect(start).toBeEnabled();
  fireEvent.click(start);
  await waitFor(() =>
    expect(calls.find((c) => c.url === "/api/rebuild/start")?.body).toEqual({
      ip: "192.168.8.50",
      port: 22,
      username: "root",
      password: "Root-Pass-123",
      hostname: "mail.lnhc.dz",
      api_ip: "192.168.8.41",
      fingerprint: "SHA256:abcdef",
      repository_key: "a2V5",
      packages: ["carbonio-mta", "carbonio-appserver"],
    }),
  );
  expect(
    await screen.findByRole("heading", {
      name: "Rebuild of mail.lnhc.dz on 192.168.8.50",
    }),
  ).toBeInTheDocument();
  expect(screen.getByText("Setting up carbonio-mta")).toBeInTheDocument();
  expect(screen.getByText("Running")).toBeInTheDocument();
});

it("refuses without backups on a NAS", async () => {
  fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/rebuild": {
      state: { status: "idle" },
      defaults: { ...defaults, storage_ready: false },
      steps,
    },
  });
  window.history.pushState({}, "", "/rebuild");
  render(<App />);
  expect(
    await screen.findByText(/The backups are not on a NAS/),
  ).toBeInTheDocument();
});

/** The page of a rebuild already started, in the given state. */
function openStarted(state: Record<string, unknown>, extra = {}) {
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/rebuild": {
      state: {
        target: { ip: "192.168.8.50", hostname: "mail.lnhc.dz" },
        created_by: "admin",
        created_at: "2026-12-01T10:00:00Z",
        ...state,
      },
      defaults,
      steps,
    },
    ...extra,
  });
  window.history.pushState({}, "", "/rebuild");
  render(<App />);
  return calls;
}

it("resumes a failed rebuild with the password and the repository key", async () => {
  const calls = openStarted(
    {
      status: "failed",
      error: "no space left",
      steps: {
        check: { status: "done", log: ["Ubuntu 22.04"], error: null },
        packages: { status: "failed", log: ["E: dpkg"], error: "exit 1" },
      },
    },
    { "POST /api/rebuild/resume": { state: { status: "queued" } } },
  );
  expect(await screen.findByRole("alert")).toHaveTextContent("no space left");
  expect(screen.getByText("E: dpkg")).toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "Vérification du serveur" }),
  );
  expect(screen.getByText("Ubuntu 22.04")).toBeInTheDocument();

  const resume = screen.getByRole("button", { name: "Resume" });
  expect(resume).toBeDisabled();
  const form = screen.getByRole("form", { name: "Resume" });
  const [password, key] = Array.from(form.querySelectorAll("input"));
  fireEvent.change(password as HTMLElement, { target: { value: "test-pass" } });
  fireEvent.change(key as HTMLElement, { target: { value: " a2V5 " } });
  fireEvent.click(resume);
  expect(await screen.findByText(/Rebuild queued again/)).toBeInTheDocument();
  expect(calls.find((c) => c.url === "/api/rebuild/resume")?.body).toEqual({
    password: "test-pass",
    repository_key: "a2V5",
  });
});

it("tells why a rebuild could not be resumed", async () => {
  openStarted(
    { status: "cancelled" },
    {
      "POST /api/rebuild/resume": {
        status: 409,
        body: { detail: "key needed" },
      },
    },
  );
  const form = await screen.findByRole("form", { name: "Resume" });
  fireEvent.change(form.querySelector("input") as HTMLElement, {
    target: { value: "test-pass" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Resume" }));
  expect(await screen.findByText("Error: key needed")).toBeInTheDocument();
});

it("follows the replay, and cancels only once confirmed", async () => {
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  const calls = openStarted(
    {
      status: "running",
      current: "replicate",
      progress: { done: 40, total: 120, failed: 1, pending_jobs: 79 },
    },
    { "POST /api/rebuild/cancel": { state: { status: "cancelled" } } },
  );
  const sent = () =>
    calls.filter((c) => c.url === "/api/rebuild/cancel").length;
  const cancel = await screen.findByRole("button", { name: "Cancel" });
  expect(screen.getByText(/40.*120/)).toBeInTheDocument();
  fireEvent.click(cancel);
  expect(confirm).toHaveBeenCalledOnce();
  expect(sent()).toBe(0);
  confirm.mockReturnValue(true);
  fireEvent.click(cancel);
  await waitFor(() => expect(sent()).toBe(1));
});

it("leads to the switch-over when ready, and shows a refusal to finish", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  openStarted(
    { status: "ready" },
    {
      "POST /api/rebuild/finish": { status: 409, body: { detail: "not yet" } },
    },
  );
  expect(
    await screen.findByRole("link", { name: /Switch over/ }),
  ).toHaveAttribute("href", "/standby");
  fireEvent.click(screen.getByRole("button", { name: "Finish" }));
  expect(await screen.findByText("Error: not yet")).toBeInTheDocument();
});
