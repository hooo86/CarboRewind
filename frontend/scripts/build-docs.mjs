// Builds the user documentation (docs/*.md) into one self-contained HTML page:
// frontend/public/documentation.html, served at /documentation.html and shown by the
// menu Documentation. Run `npm run docs` after changing a page in docs/; a test fails
// when the committed page is out of date.
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { Marked } from "marked";

const here = dirname(fileURLToPath(import.meta.url));
export const DOCS_DIR = join(here, "..", "..", "docs");
export const OUTPUT = join(here, "..", "public", "documentation.html");

/** Chapters and their pages, in reading order. */
export const CHAPTERS = [
  [
    "Installation et architecture",
    ["install", "architecture", "storage", "repository", "agent-settings"],
  ],
  [
    "Comptes",
    [
      "mailboxes",
      "org-units",
      "account-lists",
      "signatures",
      "contacts-export",
    ],
  ],
  [
    "Sauvegarde et restauration",
    [
      "scheduling",
      "backup-engine",
      "restore",
      "server-backup",
      "standby",
      "rebuild",
    ],
  ],
  ["Archives et migrations", ["archives", "migrations"]],
  [
    "Supervision et sécurité",
    [
      "monitoring",
      "notifications",
      "mail-traffic",
      "security-logins",
      "logs",
      "audit",
    ],
  ],
  ["Exploitation de Carbonio", ["carbonio-update", "versions", "https"]],
  ["Utilisateurs et droits", ["rbac", "authentication"]],
  [
    "Référence technique",
    ["carbonio-integration", "agent-protocol", "data-model", "roadmap"],
  ],
];

const escape = (s) =>
  s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

const slugify = (s) =>
  s
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/<[^>]+>/g, "")
    .replace(/&[a-z]+;/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");

/** `<!-- include: path -->` (from the repository root): the file, as a code block. */
function withIncludes(source) {
  return source.replace(/<!-- include: ([\w./-]+) -->/g, (_, path) => {
    if (path.includes(".."))
      throw new Error(`include outside the repository: ${path}`);
    const text = readFileSync(join(DOCS_DIR, "..", path), "utf8").trimEnd();
    const lang = path.endsWith(".sh") ? "bash" : "";
    return "```" + lang + "\n" + text + "\n```";
  });
}

function renderPage(slug, source) {
  const headings = [];
  const used = new Set();
  const marked = new Marked({ gfm: true });
  marked.use({
    renderer: {
      heading({ tokens, depth }) {
        const text = this.parser.parseInline(tokens);
        let id = depth === 1 ? slug : `${slug}--${slugify(text) || "s"}`;
        while (used.has(id)) id += "-";
        used.add(id);
        if (depth === 2) headings.push({ id, text });
        const level = Math.min(depth + 1, 6); // h1 of the page = h2 of the book
        return `<h${level} id="${id}">${text}</h${level}>\n`;
      },
      link({ href, title, tokens }) {
        const text = this.parser.parseInline(tokens);
        if (/^(https?:|mailto:)/.test(href)) {
          const t = title ? ` title="${escape(title)}"` : "";
          return `<a href="${escape(href)}"${t} rel="noopener noreferrer">${text}</a>`;
        }
        if (href.startsWith("#"))
          return `<a href="#${slug}--${escape(href.slice(1))}">${text}</a>`;
        const page = /^(?:\.\/)?([a-z0-9-]+)\.md(?:#.*)?$/.exec(href);
        if (page) return `<a href="#${page[1]}">${text}</a>`;
        return text; // a file of the repository: no link outside the page
      },
      image({ text }) {
        return `<em>${escape(text)}</em>`;
      },
    },
  });
  const html = marked.parse(source);
  const title = /^#\s+(.+)$/m.exec(source)?.[1]?.trim() ?? slug;
  return { slug, title, html, headings };
}

export function buildDocs() {
  const chapters = CHAPTERS.map(([name, slugs]) => ({
    name,
    pages: slugs.map((slug) =>
      renderPage(
        slug,
        withIncludes(readFileSync(join(DOCS_DIR, `${slug}.md`), "utf8")),
      ),
    ),
  }));
  const toc = chapters
    .map(
      (c) =>
        `<li><span class="toc-chapter">${escape(c.name)}</span><ul>${c.pages
          .map(
            (p) =>
              `<li><a href="#${p.slug}">${escape(p.title.split(" / ")[0])}</a></li>`,
          )
          .join("")}</ul></li>`,
    )
    .join("\n");
  const body = chapters
    .map(
      (c, i) =>
        `<section class="chapter" id="chapitre-${i + 1}"><h1>${escape(c.name)}</h1>\n${c.pages
          .map(
            (p) =>
              `<article class="doc-page" id="page-${p.slug}">\n${p.html}</article>`,
          )
          .join("\n")}</section>`,
    )
    .join("\n");
  return `<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Documentation CarboRewind</title>
<style>
:root{--bg:#ffffff;--text:#1b2233;--muted:#5b6478;--line:#d9dee8;--code:#f2f4f8;--accent:#2563eb;--side:#f7f8fb}
@media (prefers-color-scheme:dark){:root{--bg:#0b1326;--text:#dae2fd;--muted:#9aa5c3;--line:#2a3550;--code:#131b2e;--accent:#b4c5ff;--side:#0f1830}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.layout{display:flex;min-height:100vh}
nav.toc{position:sticky;top:0;align-self:flex-start;width:280px;height:100vh;overflow:auto;padding:24px 16px;background:var(--side);border-right:1px solid var(--line);font-size:14px}
nav.toc h2{margin:0 0 12px;font-size:18px}
nav.toc ul{list-style:none;margin:0;padding:0}
nav.toc ul ul{margin:4px 0 12px;padding-left:10px;border-left:1px solid var(--line)}
nav.toc li{margin:2px 0}
.toc-chapter{display:block;margin-top:10px;font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
main{flex:1;min-width:0;max-width:960px;padding:32px 40px 80px}
a{color:var(--accent)}
.cover{padding:24px 0 8px;border-bottom:1px solid var(--line);margin-bottom:24px}
.cover h1{margin:0;font-size:32px}
.cover p{color:var(--muted);margin:6px 0 0}
section.chapter>h1{font-size:26px;margin:48px 0 8px;padding-bottom:6px;border-bottom:2px solid var(--accent)}
article.doc-page{padding-top:8px}
article h2{font-size:22px;margin:32px 0 8px}
article h3{font-size:18px;margin:24px 0 6px}
article h4,article h5,article h6{font-size:15px;margin:18px 0 4px}
code{background:var(--code);padding:1px 4px;border-radius:4px;font:13px/1.5 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
pre{background:var(--code);padding:12px 14px;border-radius:6px;overflow:auto;border:1px solid var(--line)}
pre code{padding:0;background:none}
table{border-collapse:collapse;width:100%;margin:12px 0;display:block;overflow-x:auto}
th,td{border:1px solid var(--line);padding:6px 10px;text-align:left;vertical-align:top}
th{background:var(--code)}
blockquote{margin:12px 0;padding:4px 14px;border-left:4px solid var(--accent);color:var(--muted)}
@media (max-width:900px){.layout{display:block}nav.toc{position:static;width:auto;height:auto;border-right:0;border-bottom:1px solid var(--line)}main{padding:16px}}
@media print{nav.toc{display:none}main{max-width:none;padding:0}section.chapter{break-before:page}a{color:inherit}}
</style>
</head>
<body>
<div class="layout">
<nav class="toc" aria-label="Sommaire">
<h2>Sommaire</h2>
<ul>
${toc}
</ul>
</nav>
<main>
<header class="cover">
<h1>Documentation CarboRewind</h1>
<p>Sauvegarde et restauration à chaud pour Carbonio CE — guide d'installation, d'utilisation et référence technique.</p>
</header>
${body}
</main>
</div>
</body>
</html>
`;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  writeFileSync(OUTPUT, buildDocs());
  console.log(`written ${OUTPUT}`);
}

/** The page as committed in public/ (for the up-to-date test). */
export function committedDocs() {
  return readFileSync(OUTPUT, "utf8");
}

/** Every page of docs/, by name (for the test that each one is in a chapter). */
export function docPages() {
  return readdirSync(DOCS_DIR)
    .filter((f) => f.endsWith(".md"))
    .map((f) => f.replace(/\.md$/, ""))
    .sort();
}
