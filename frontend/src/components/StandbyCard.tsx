import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

import type { StandbySummary } from "../api/types";
import { formatRelative } from "../utils/format";
import { useLagText } from "../utils/lag";
import { Icon } from "./Icon";

/** Dashboard → overview: the standby server, always shown when there is one. */
export function StandbyCard({
  s,
  canManage,
}: {
  s: StandbySummary;
  canManage: boolean;
}) {
  const { t } = useTranslation();
  const lagText = useLagText();
  return (
    <section className="widget half" aria-label={t("standby.title")}>
      <div className="widget-head">
        <h2>
          <span className="widget-icon">
            <Icon name="server" size={18} />
          </span>
          {t("standby.title")}
        </h2>
        <span className={`badge ${s.level}`}>
          {t(`dashboard.standby.state.${s.state}`)}
        </span>
        {canManage && (
          <Link className="with-icon" to="/standby">
            {t("dashboard.capacity.details")}
            <Icon name="arrow_forward" size={16} />
          </Link>
        )}
      </div>
      <dl className="facts">
        <div>
          <dt>{t("standby.lag")}</dt>
          <dd className={s.state === "late" ? `${s.level}-text` : undefined}>
            {s.state === "paused" ? "—" : lagText(s.lag_seconds)}
          </dd>
        </div>
        <div>
          <dt>{t("standby.synced")}</dt>
          <dd>
            {t("standby.syncedValue", { synced: s.synced, total: s.accounts })}
          </dd>
        </div>
        <div>
          <dt>{t("standby.failed")}</dt>
          <dd className={s.failed ? "bad-text" : undefined}>{s.failed}</dd>
        </div>
        <div>
          <dt>{t("standby.lastApplied")}</dt>
          <dd>
            {s.last_applied_at
              ? formatRelative(s.last_applied_at)
              : "—"}
          </dd>
        </div>
      </dl>
    </section>
  );
}

/** Banner above the dashboard's tabs: what is wrong with the standby server. */
export function StandbyAlert({
  s,
  canManage,
}: {
  s: StandbySummary;
  canManage: boolean;
}) {
  const { t } = useTranslation();
  const lagText = useLagText();
  if (s.state === "ok") return null;
  return (
    <p
      role="alert"
      className={`alert ${s.level === "bad" ? "error" : "warn"}`}
    >
      {t(`dashboard.standby.alert.${s.state}`, {
        agent: s.agent,
        count: s.failed,
        lag: lagText(s.lag_seconds),
      })}{" "}
      {canManage && <Link to="/standby">{t("dashboard.standby.see")}</Link>}
    </p>
  );
}
