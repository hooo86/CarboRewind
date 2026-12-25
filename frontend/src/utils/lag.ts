import { useTranslation } from "react-i18next";

/** « 19 heures »: how far the standby server is behind the primary. */
export function useLagText(): (seconds: number) => string {
  const { t } = useTranslation();
  return (seconds) => {
    if (seconds < 60) return t("standby.lagNone");
    const minutes = Math.round(seconds / 60);
    return minutes < 120
      ? t("standby.lagMinutes", { count: minutes })
      : t("standby.lagHours", { count: Math.round(minutes / 60) });
  };
}
