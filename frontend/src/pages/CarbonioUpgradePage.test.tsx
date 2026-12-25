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
  { id: "check", label: "Connexion et vérification du serveur" },
  { id: "upgrade", label: "Mise à jour des paquets (apt full-upgrade)" },
  { id: "verify", label: "Vérifications après mise à jour" },
];

it("checks the server, confirms its key and the snapshot, then starts", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  let state: Record<string, unknown> = { status: "idle" };
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/carbonio-upgrade": () => ({
      body: {
        state,
        steps,
        agents: [
          {
            id: "a1",
            name: "mx1",
            ip: "192.168.8.40",
            hostname: "mail.lnhc.dz",
            role: "primary",
            version: "0.1",
          },
          {
            id: "a2",
            name: "secours-vm",
            ip: "192.168.8.42",
            hostname: "secours.lnhc.dz",
            role: "standby",
            version: "0.1",
          },
        ],
        agent_package: "0.2",
        custom: ["lnhc-branding"],
        stale_accounts: 3,
        replication: true,
        ssh_public_key: "ssh-ed25519 AAAAC3Nza carborewind",
        external_address: "veille.lnhc@gmail.com",
      },
    }),
    "POST /api/carbonio-upgrade/check": {
      fingerprint: "SHA256:xyz",
      key_type: "ssh-ed25519",
      hostname: "secours.lnhc.dz",
      version: "Carbonio Release 26.9.2",
      packages: [{ name: "carbonio-appserver", from: "4.19.0", to: "4.20.1" }],
      carbonio_packages: 1,
      free_gb: 40,
      branding: true,
      agent_version: "0.1",
      problems: [],
    },
    "POST /api/carbonio-upgrade/start": () => {
      state = {
        status: "running",
        hostname: "secours.lnhc.dz",
        target: { ip: "192.168.8.42" },
        current: "upgrade",
        created_by: "admin",
        created_at: "2026-12-09T20:00:00Z",
        version_before: "Carbonio Release 26.9.2",
        replication_paused: true,
        steps: {
          check: { status: "done", log: [], error: null },
          upgrade: {
            status: "running",
            log: ["Unpacking carbonio-appserver"],
            error: null,
          },
        },
      };
      return { status: 202, body: { state } };
    },
  });
  window.history.pushState({}, "", "/carbonio-upgrade");
  render(<App />);
  expect(
    await screen.findByRole("heading", { name: "Carbonio server" }),
  ).toBeInTheDocument();
  // Its own entry in the menu (Configuration).
  expect(screen.getByRole("link", { name: /Carbonio update/ })).toHaveAttribute(
    "href",
    "/carbonio-upgrade",
  );
  expect(screen.getByText(/3 mailboxes have no backup/)).toBeInTheDocument();
  // The server is chosen by its agent; no address to type.
  expect(screen.getByLabelText("Server")).toHaveValue("a2");
  expect(
    screen.getByRole("option", { name: /secours-vm — 192\.168\.8\.42/ }),
  ).toBeInTheDocument();
  expect(screen.queryByLabelText("IP address")).not.toBeInTheDocument();
  expect(
    screen.getByText(/echo 'ssh-ed25519 AAAAC3Nza carborewind' \| sudo tee/),
  ).toBeInTheDocument();
  const start = screen.getByRole("button", { name: "Start the update" });
  expect(start).toBeDisabled();

  fireEvent.change(screen.getByLabelText("SSH account"), {
    target: { value: "hb86" },
  });
  fireEvent.change(screen.getByLabelText("Password of hb86 (for sudo)"), {
    target: { value: "Root-Pass-1" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Check" }));
  expect(await screen.findByText("SHA256:xyz")).toBeInTheDocument();
  expect(screen.getByText("carbonio-appserver")).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText(/I checked that this is/));
  expect(start).toBeDisabled(); // no snapshot confirmed
  fireEvent.click(screen.getByLabelText(/I took a snapshot of the VM/));
  fireEvent.click(screen.getByLabelText(/Reboot the server/));
  expect(start).toBeDisabled(); // no test mailbox
  expect(
    screen.getByText(/a message to veille\.lnhc@gmail\.com/),
  ).toBeInTheDocument();
  expect(screen.getByText(/the MX points to the primary/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Test mailbox on this server"), {
    target: { value: "hb86@lnhc.dz" },
  });
  expect(start).toBeEnabled();
  fireEvent.click(start);
  await waitFor(() =>
    expect(
      calls.find((c) => c.url === "/api/carbonio-upgrade/start")?.body,
    ).toEqual({
      agent_id: "a2",
      port: 22,
      username: "hb86",
      password: "Root-Pass-1",
      fingerprint: "SHA256:xyz",
      reboot: false,
      agent: true,
      custom: true,
      mailtest: true,
      rollback: true,
      snapshot_taken: true,
      test_mailbox: "hb86@lnhc.dz",
    }),
  );
  expect(
    await screen.findByRole("heading", { name: "Update of secours.lnhc.dz" }),
  ).toBeInTheDocument();
  expect(screen.getByText("Unpacking carbonio-appserver")).toBeInTheDocument();
});

/** The page of an update already started, in the given state. */
function openStarted(state: Record<string, unknown>, extra = {}) {
  const calls = fakeApi({
    "GET /api/auth/me": user("super_admin"),
    "GET /api/carbonio-upgrade": {
      state: {
        target: { ip: "192.168.8.42", username: "hb86" },
        created_by: "admin",
        created_at: "2026-12-09T20:00:00Z",
        ...state,
      },
      steps,
      agents: [],
      ssh_public_key: null,
    },
    ...extra,
  });
  window.history.pushState({}, "", "/carbonio-upgrade");
  render(<App />);
  return calls;
}

it("resumes a failed update with the password typed again", async () => {
  const calls = openStarted(
    {
      status: "failed",
      error: "apt failed",
      replication_paused: true,
      version_before: "26.9.2",
      version_after: "26.12.0",
      steps: {
        check: { status: "done", log: ["connected"], error: null },
        upgrade: { status: "failed", log: ["E: broken"], error: "exit 100" },
      },
    },
    { "POST /api/carbonio-upgrade/resume": { state: { status: "queued" } } },
  );
  expect(
    await screen.findByRole("heading", { name: "Update of 192.168.8.42" }),
  ).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent("apt failed");
  expect(screen.getByText(/26\.9\.2 → 26\.12\.0/)).toBeInTheDocument();
  // The log of the failed step shows first; another step opens on a click.
  expect(screen.getByText("E: broken")).toBeInTheDocument();
  fireEvent.click(
    screen.getByRole("button", { name: "Connexion et vérification du serveur" }),
  );
  expect(screen.getByText("connected")).toBeInTheDocument();

  const resume = screen.getByRole("button", { name: "Resume" });
  expect(resume).toBeDisabled(); // no key for this account: the password is needed
  fireEvent.change(screen.getByLabelText(/^Root password/), {
    target: { value: "test-pass" },
  });
  fireEvent.click(resume);
  expect(await screen.findByText("Resume queued.")).toBeInTheDocument();
  expect(
    calls.find((c) => c.url === "/api/carbonio-upgrade/resume")?.body,
  ).toEqual({ password: "test-pass" });
});

it("tells why an update could not be resumed", async () => {
  openStarted(
    { status: "interrupted" },
    {
      "POST /api/carbonio-upgrade/resume": {
        status: 409,
        body: { detail: "wrong password" },
      },
    },
  );
  fireEvent.change(await screen.findByLabelText(/^Root password/), {
    target: { value: "test-pass" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Resume" }));
  expect(await screen.findByText("Error: wrong password")).toBeInTheDocument();
});

it("cancels a running update only once confirmed", async () => {
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  const calls = openStarted(
    { status: "running", current: "upgrade" },
    { "POST /api/carbonio-upgrade/cancel": { state: { status: "cancelled" } } },
  );
  const sent = () =>
    calls.filter((c) => c.url === "/api/carbonio-upgrade/cancel").length;
  const cancel = await screen.findByRole("button", { name: "Cancel" });
  expect(screen.queryByRole("button", { name: "Finish" })).toBeNull();
  fireEvent.click(cancel);
  expect(confirm).toHaveBeenCalledOnce();
  expect(sent()).toBe(0);
  confirm.mockReturnValue(true);
  fireEvent.click(cancel);
  await waitFor(() => expect(sent()).toBe(1));
});

it("closes a finished update, and shows a refusal of the server", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  const calls = openStarted(
    { status: "done" },
    {
      "POST /api/carbonio-upgrade/finish": {
        status: 409,
        body: { detail: "still running" },
      },
    },
  );
  fireEvent.click(await screen.findByRole("button", { name: "Finish" }));
  expect(await screen.findByText("Error: still running")).toBeInTheDocument();
  expect(calls.some((c) => c.url === "/api/carbonio-upgrade/finish")).toBe(
    true,
  );
});
