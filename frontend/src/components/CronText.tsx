import { useTranslation } from "react-i18next";

import { describeCron } from "../utils/cron";

/** A schedule in words, its cron expression in the tooltip. */
export function CronText({ cron }: { cron: string }) {
  const { t } = useTranslation();
  const text = describeCron(cron, t);
  return text ? <span title={cron}>{text}</span> : <code>{cron}</code>;
}

/** Under a cron field: what the expression typed means. */
export function CronHint({ cron }: { cron: string }) {
  const { t } = useTranslation();
  const text = describeCron(cron, t);
  return text ? <span className="hint">{`→ ${text}`}</span> : null;
}
