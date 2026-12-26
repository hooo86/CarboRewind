import type { TFunction } from "i18next";

/** Technical messages of the agent, of Carbonio and of the IMAP servers, and the sentence
 * (``explain.*``) that says what happened. The first match wins. */
const KNOWN: [RegExp, string][] = [
  [/AUTH_EXPIRED/, "authExpired"],
  [/AUTH_FAILED|INVALID_CREDENTIALS/, "authFailed"],
  [/ApiError\('HTTP 5\d\d/, "serverError"],
  [/HTTP 50[234]|<html|BAD_RESPONSE/i, "carbonioDown"],
  [/QUOTA_EXCEEDED/, "quota"],
  [/^manifest .* not found/, "manifestMissing"],
  [/IntegrityError/, "unreadable"],
  [/FileNotFoundError/, "fileMissing"],
  [/No space left|ENOSPC/i, "diskFull"],
  [/Host is down|Stale file handle|mount error|Input\/output error/i, "nasDown"],
  [/IMAP authentication failed for (?<name>\S+)/, "imapLogin"],
  [/cannot connect to (?<name>[^\s:]+)/i, "noConnection"],
  [/lease expired/, "interrupted"],
  [/no agent took/, "noAgent"],
  [/^(?<count>\d+) message\(s\) not copied/, "notCopied"],
  [/^(?<count>\d+) message\(s\) not archived/, "notArchived"],
  [/^(?<count>\d+) item\(s\) not replicated/, "notReplicated"],
  [/^(?<count>\d+) item\(s\) could not be restored/, "notRestored"],
  [/^(?<count>\d+) file\(s\) not copied/, "filesNotCopied"],
  [/(?<count>\d+) backup\(s\) no longer in the repository/, "backupsLost"],
  [/^(?<count>\d+) corrupted file\(s\)/, "corrupted"],
  [/Connection refused|ConnectError/i, "refused"],
  [/timed? ?out|Timeout/i, "timeout"],
];

/** Long, or a web page: not something to read in a table. */
const TECHNICAL = /<\/?[a-z]+[\s>]|Traceback|\n/i;

/** ``text``: what to show; ``detail``: the raw message, when the text does not say it all. */
export function explainError(
  raw: string,
  t: TFunction,
): { text: string; detail: string | null } {
  for (const [pattern, key] of KNOWN) {
    const m = pattern.exec(raw);
    if (!m) continue;
    const { name, count } = m.groups ?? {};
    return {
      text: t(`explain.${key}`, {
        name,
        count: count === undefined ? undefined : Number(count),
      }),
      detail: raw,
    };
  }
  if (raw.length > 160 || TECHNICAL.test(raw))
    return { text: t("explain.unknown"), detail: raw };
  return { text: raw, detail: null };
}
