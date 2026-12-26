import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../api/endpoints";
import type { BulkRestoreRequest } from "../api/types";
import { errorMessage } from "./common";
import { Icon } from "./Icon";
import type { Notice } from "./notices";

/** « Restaurer » several mailboxes at once: one restore job per mailbox. */
export function BulkRestore({
  label,
  count,
  target,
  onDone,
}: {
  label: string;
  count: number;
  target: Pick<BulkRestoreRequest, "account_ids" | "q" | "filters">;
  onDone: (n: Notice) => void;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<BulkRestoreRequest["mode"]>("original");
  const [before, setBefore] = useState("");
  const [dryRun, setDryRun] = useState(false);
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (
      !dryRun &&
      !window.confirm(
        t("bulkRestore.confirmMessage", {
          count,
          mode: t(
            mode === "original"
              ? "bulkRestore.modeOriginal"
              : "bulkRestore.modeNewFolder",
          ),
        }),
      )
    )
      return;
    setBusy(true);
    try {
      const r = await api.bulkRestore({
        ...target,
        mode,
        dry_run: dryRun,
        before: before ? new Date(before).toISOString() : null,
      });
      onDone({
        kind: r.queued > 0 ? "ok" : "error",
        text: t(dryRun ? "bulkRestore.queuedDry" : "bulkRestore.queued", {
          count: r.queued,
          none: r.no_snapshot,
          busy: r.busy,
          refused: r.refused,
        }),
      });
      setOpen(false);
    } catch (err) {
      onDone({
        kind: "error",
        text: t("error", { message: errorMessage(err) }),
      });
    } finally {
      setBusy(false);
    }
  };
  if (!open)
    return (
      <button
        type="button"
        className="small secondary"
        onClick={() => setOpen(true)}
      >
        <Icon name="history" size={18} />
        {label}
      </button>
    );
  return (
    <form
      className="bulk-restore"
      aria-label={label}
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <p className="bulk-restore-intro">
        <strong>{label}</strong> — {t("bulkRestore.intro", { count })}
      </p>
      <label>
        {t("bulkRestore.mode")}
        <select
          value={mode}
          onChange={(e) =>
            setMode(e.target.value as BulkRestoreRequest["mode"])
          }
        >
          <option value="original">{t("bulkRestore.modeOriginal")}</option>
          <option value="new_folder">{t("bulkRestore.modeNewFolder")}</option>
        </select>
      </label>
      <label>
        {t("bulkRestore.before")}
        <input
          type="datetime-local"
          value={before}
          onChange={(e) => setBefore(e.target.value)}
        />
      </label>
      <label className="check">
        <input
          type="checkbox"
          checked={dryRun}
          onChange={(e) => setDryRun(e.target.checked)}
        />
        {t("bulkRestore.dryRun")}
      </label>
      <span className="bulk-restore-buttons">
        <button type="submit" disabled={busy}>
          {t(dryRun ? "bulkRestore.submitDry" : "bulkRestore.submit", {
            count,
          })}
        </button>
        <button
          type="button"
          className="link small"
          onClick={() => setOpen(false)}
        >
          {t("cancel")}
        </button>
      </span>
    </form>
  );
}
