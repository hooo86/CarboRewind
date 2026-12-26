import { useTranslation } from "react-i18next";

import { explainError } from "../utils/errors";

/** An error in plain words; the technical message opens on demand. */
export function ErrorText({ error }: { error: string }) {
  const { t } = useTranslation();
  const { text, detail } = explainError(error, t);
  return (
    <span className="error-text">
      {text}
      {detail && (
        <details>
          <summary>{t("explain.detail")}</summary>
          <code>{detail}</code>
        </details>
      )}
    </span>
  );
}
