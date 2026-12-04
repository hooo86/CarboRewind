import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { Icon } from "../components/Icon";

/** The documentation built from docs/ (npm run docs), served as /documentation.html. */
export const DOC_URL = "/documentation.html";

type Doc = { toc: string; body: string } | "error" | null;

/** Menu Documentation: the same page as the downloadable file, inside the application. */
export function DocumentationPage() {
  const { t } = useTranslation();
  const [doc, setDoc] = useState<Doc>(null);
  // Opened on an anchor (link from the dashboard): go there once the page is shown.
  useEffect(() => {
    if (doc === null || doc === "error") return;
    const id = decodeURIComponent(window.location.hash.slice(1));
    if (id) document.getElementById(id)?.scrollIntoView?.();
  }, [doc]);
  useEffect(() => {
    let live = true;
    fetch(DOC_URL, { credentials: "same-origin" })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(r.statusText))))
      .then((html) => {
        // Our own build output; parsed, never executed (no script in it).
        const page = new DOMParser().parseFromString(html, "text/html");
        page.querySelectorAll("script").forEach((s) => s.remove());
        const toc = page.querySelector("nav.toc ul")?.outerHTML ?? "";
        const body = page.querySelector("main")?.innerHTML ?? "";
        if (live) setDoc(body ? { toc, body } : "error");
      })
      .catch(() => live && setDoc("error"));
    return () => {
      live = false;
    };
  }, []);
  return (
    <>
      <div className="page-head">
        <h1>{t("documentation.title")}</h1>
        <div className="actions-inline">
          <a
            className="button secondary"
            href={DOC_URL}
            target="_blank"
            rel="noopener"
          >
            {t("documentation.open")}
          </a>
          <a
            className="button"
            href={DOC_URL}
            download="documentation-carborewind.html"
          >
            <Icon name="download" size={18} />
            {t("documentation.download")}
          </a>
        </div>
      </div>
      <p className="muted">{t("documentation.intro")}</p>
      {doc === null && <p className="muted">{t("loading")}</p>}
      {doc === "error" && (
        <p role="alert" className="alert error">
          {t("error", { message: DOC_URL })}
        </p>
      )}
      {doc !== null && doc !== "error" && (
        <div className="doc-layout">
          <nav
            className="doc-toc"
            aria-label={t("documentation.toc")}
            dangerouslySetInnerHTML={{ __html: doc.toc }}
          />
          <div
            className="doc-view"
            dangerouslySetInnerHTML={{ __html: doc.body }}
          />
        </div>
      )}
    </>
  );
}
