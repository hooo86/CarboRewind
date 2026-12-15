#!/usr/bin/env bash
# lnhc-branding.sh — réapplique la personnalisation LNHC de Carbonio CE :
#   page de connexion « Messagerie Professionnelle LNHC » (thème sombre : carte de
#   connexion à gauche, titre à droite), habillage du webmail (cartes arrondies,
#   teintes LNHC, rouge LNHC comme couleur principale), logo du webmail, icône
#   d'onglet et titre « Messagerie LNHC ».
#
# Une mise à jour de Carbonio remplace /opt/zextras/web : ce script remet tout
# en place. Il ne modifie que ce qui manque (on peut le lancer autant de fois
# qu'on veut). Les fichiers de référence sont gardés hors de Carbonio, dans
# /usr/local/share/lnhc-branding.
#
#   sudo lnhc-branding.sh            # applique et affiche ce qui est fait
#   sudo lnhc-branding.sh --quiet    # idem, sans affichage (déclencheur APT)
#   sudo lnhc-branding.sh --check    # dit seulement si quelque chose manque

set -u

SRC=${LNHC_SRC:-/usr/local/share/lnhc-branding}
WEB=${LNHC_WEB:-/opt/zextras/web}
HOST=${LNHC_HOST:-mail.lnhc.dz}
TITLE="Messagerie LNHC"
LOGOS="$WEB/logos/$HOST"
LOGIN="$WEB/login"
IRIS="$WEB/iris"
PRIMARY="#C82323"
LOG=/var/log/lnhc-branding.log

MODE=apply
case "${1:-}" in
  --quiet) MODE=quiet ;;
  --check) MODE=check ;;
  "") ;;
  *) echo "usage: $0 [--quiet|--check]"; exit 2 ;;
esac

say() { [ "$MODE" = quiet ] || echo "[lnhc] $*"; echo "$(date '+%F %T') $*" >>"$LOG" 2>/dev/null || true; }
missing=0
todo() { missing=1; say "à refaire : $*"; }

if [ "${LNHC_WEB:-}" = "" ] && [ "$(id -u)" != 0 ]; then echo "À lancer avec sudo."; exit 1; fi
if [ ! -d "$LOGIN" ]; then say "$LOGIN introuvable : Carbonio n'est pas installé ici, rien à faire."; exit 0; fi

# ---------------------------------------------------------------- 1. images
mkdir -p "$LOGOS" 2>/dev/null
for f in wallpaper.jpg login-bg.jpg login.png inside_logo.png favicon.png favicon.ico favicon.svg; do
  [ -f "$SRC/$f" ] || continue
  if ! cmp -s "$SRC/$f" "$LOGOS/$f"; then
    if [ "$MODE" = check ]; then todo "image $f"; else install -m 644 "$SRC/$f" "$LOGOS/$f" && say "image $f installée"; fi
  fi
done
[ "$MODE" = check ] || chmod 755 "$WEB/logos" "$LOGOS" 2>/dev/null

# ------------------------------------- 2. script communautaire (logo du webmail)
# La page de connexion (fond, logo, titre, icône, bouton) est imposée par
# lnhc-brand.js (étape 3). Le script communautaire ne sert plus qu'au logo du
# webmail : il remplace le logo Carbonio dans les fichiers de l'interface, que
# chaque mise à jour remet d'origine.
if ! grep -rqs --include='*.js' "inside_logo" "$WEB/iris"; then
  if [ "$MODE" = check ]; then
    todo "logo du webmail (script communautaire)"
  elif [ -f "$SRC/carbonio_customLogo.sh" ]; then
    [ -d "$WEB/backup_orig" ] && mv "$WEB/backup_orig" "$WEB/backup_orig.$(date +%Y%m%d%H%M%S)"
    say "logo du webmail d'origine détecté : application du script communautaire"
    if (cd "$SRC" && bash ./carbonio_customLogo.sh "$HOST" </dev/null >>"$LOG" 2>&1); then
      grep -rqs --include='*.js' "inside_logo" "$WEB/iris" && say "logo du webmail appliqué"         || say "ATTENTION : le script communautaire ne reconnaît pas cette version de Carbonio (logo du webmail inchangé), voir $LOG"
    else
      say "ATTENTION : le script communautaire a échoué, voir $LOG"
    fi
  else
    say "ATTENTION : $SRC/carbonio_customLogo.sh absent, logo du webmail non appliqué"
  fi
fi

# ------------------------------------- 3. page de connexion (thème, carte, titre), icône d'onglet
JS_TMP=$(mktemp)
cat >"$JS_TMP" <<'EOF'
/* LNHC : page de connexion « Messagerie Professionnelle LNHC » (lnhc-branding.sh).
   Thème sombre : fond futuriste assombri, carte de connexion à gauche, titre à droite.
   Le formulaire reste celui de Carbonio : seuls l'habillage et les textes autour changent. */
(function () {
  var TITLE = "__TITLE__";
  var ICON = "/static/logos/__HOST__/favicon.png";
  var LOGO = "/static/logos/__HOST__/login.png";
  // Fond sans texte (login-bg.jpg ; wallpaper.jpg porte déjà un titre dessiné), assombri comme
  // sur la maquette. Sans l'image, le dégradé seul reste lisible.
  var BG = "/static/logos/__HOST__/login-bg.jpg";
  var BACKDROP = "linear-gradient(rgba(30,15,14,0.55), rgba(30,15,14,0.55)), url(" + BG + "), " +
    "linear-gradient(135deg, #1E0F0E 0%, #2C1B1A 55%, #180A09 100%)";
  var CSS = [
    ':root{--lnhc-surface:#271716;--lnhc-field:#180A09;--lnhc-outline:#5B403D;--lnhc-text:#FADCD8;',
    '--lnhc-muted:#E4BEB9;--lnhc-accent:#FFB4AB;--lnhc-button:#C82323;--lnhc-on-button:#FFE0DC;--lnhc-on-accent:#690006;',
    '--lnhc-font:"Segoe UI",Roboto,"Helvetica Neue",Arial,"Noto Sans Arabic",sans-serif}',
    '[data-testid="login-container"]{padding-left:clamp(24px,6vw,96px)!important;padding-right:24px!important}',
    '[data-testid="form-container"]{background:var(--lnhc-surface)!important;border:1px solid var(--lnhc-outline)!important;',
    'border-radius:16px!important;box-shadow:0 12px 40px rgba(0,0,0,.45)!important;max-width:448px!important;',
    'color:var(--lnhc-text)!important;font-family:var(--lnhc-font)!important}',
    '[data-testid="form-container"]>div{background:transparent!important}',
    '[data-testid="form-container"] p,[data-testid="form-container"] span,[data-testid="form-container"] label{color:var(--lnhc-text)!important}',
    '[data-testid="form-container"] label{color:var(--lnhc-muted)!important}',
    // Champ Carbonio : un bloc extérieur (fond clair) qui contient le bloc de l'input.
    '[data-testid="form-container"] div:has(>div>input){background:var(--lnhc-field)!important;',
    'box-shadow:inset 0 0 0 1px var(--lnhc-outline)!important;border-radius:8px!important}',
    '[data-testid="form-container"] div:has(>input){background:transparent!important}',
    '[data-testid="form-container"] input{background:transparent!important;color:var(--lnhc-text)!important;',
    'caret-color:var(--lnhc-accent)!important;-webkit-text-fill-color:var(--lnhc-text)!important}',
    '[data-testid="form-container"] input:-webkit-autofill{-webkit-box-shadow:0 0 0 40px var(--lnhc-field) inset!important}',
    '[data-testid="form-container"] div:has(>div>input):focus-within{box-shadow:inset 0 0 0 1px var(--lnhc-accent)!important}',
    '[data-testid="form-container"] svg{color:var(--lnhc-muted)!important;fill:currentColor}',
    '[data-testid="form-container"] button[data-testid],[data-testid="credentials-form"] button:not(:has(svg:only-child)){',
    'background:var(--lnhc-button)!important;border-color:transparent!important;border-radius:8px!important}',
    '[data-testid="form-container"] button[data-testid] *,[data-testid="credentials-form"] button:not(:has(svg:only-child)) *{',
    'color:var(--lnhc-on-button)!important;font-weight:600!important}',
    '[data-testid="form-container"] button[data-testid]:hover,[data-testid="credentials-form"] button:not(:has(svg:only-child)):hover{',
    'background:var(--lnhc-accent)!important}',
    '[data-testid="form-container"] button[data-testid]:hover *,[data-testid="credentials-form"] button:not(:has(svg:only-child)):hover *{',
    'color:var(--lnhc-on-accent)!important}',
    '[data-testid="form-container"] a{color:var(--lnhc-accent)!important}',
    '[data-testid="default-banner"]{color:var(--lnhc-muted)!important;border-top:1px solid var(--lnhc-outline);padding-top:8px}',
    '#lnhc-card-head{display:flex;align-items:baseline;justify-content:space-between;gap:8px;width:100%;',
    'margin:0 0 8px;font-family:var(--lnhc-font)}',
    '#lnhc-card-head .lnhc-brand{display:flex;align-items:baseline;gap:8px}',
    '#lnhc-card-head .lnhc-l{font-size:24px;font-weight:700;color:var(--lnhc-accent)}',
    '#lnhc-card-head .lnhc-ar{font-size:20px;font-weight:600;color:var(--lnhc-text)}',
    '#lnhc-card-head .lnhc-c{font:12px/16px ui-monospace,"Cascadia Mono",Consolas,monospace;color:var(--lnhc-muted)}',
    '#lnhc-hero{position:fixed;top:50%;right:clamp(24px,7vw,120px);transform:translateY(-50%);',
    'width:min(560px,44vw);z-index:1;font-family:var(--lnhc-font);color:var(--lnhc-text);pointer-events:none}',
    '#lnhc-hero .lnhc-kicker{font:12px/16px ui-monospace,"Cascadia Mono",Consolas,monospace;letter-spacing:.12em;',
    'text-transform:uppercase;color:var(--lnhc-accent);margin:0 0 16px}',
    '#lnhc-hero h1{font-size:36px;line-height:42px;letter-spacing:-.5px;font-weight:700;margin:0 0 16px}',
    '#lnhc-hero p.lnhc-lead{font-size:16px;line-height:24px;color:var(--lnhc-muted);margin:0}',
    '@media (max-width:1023px){#lnhc-hero{display:none}}'
  ].join("");

  function set(el, prop, value) {
    if (el.style.getPropertyValue(prop) !== value || el.style.getPropertyPriority(prop) !== "important")
      el.style.setProperty(prop, value, "important");
  }
  function make(tag, attrs, text) {
    var el = document.createElement(tag);
    Object.keys(attrs).forEach(function (k) { el.setAttribute(k, attrs[k]); });
    if (text) el.textContent = text;
    return el;
  }
  function cardHead() {
    var head = make("div", { id: "lnhc-card-head" });
    var brand = make("div", { "class": "lnhc-brand", "aria-label": "LNHC" });
    brand.appendChild(make("span", { "class": "lnhc-l" }, "LNHC"));
    brand.appendChild(make("span", { "class": "lnhc-ar", dir: "rtl", lang: "ar" }, "م.و.س.ب"));
    head.appendChild(brand);
    head.appendChild(make("span", { "class": "lnhc-c" }, "Carbonio"));
    return head;
  }
  function hero() {
    var s = make("section", { id: "lnhc-hero", lang: "fr" });
    s.appendChild(make("p", { "class": "lnhc-kicker" }, "Messagerie institutionnelle"));
    s.appendChild(make("h1", {}, "Messagerie Professionnelle LNHC"));
    s.appendChild(make("p", { "class": "lnhc-lead" },
      "Laboratoire National de l'Habitat et de la Construction — accès unifié à vos courriels et agendas sur serveur Carbonio."));
    return s;
  }

  function apply() {
    if (document.title !== TITLE) document.title = TITLE;
    if (document.head && !document.getElementById("lnhc-login-style")) {
      document.head.appendChild(make("style", { id: "lnhc-login-style" }, CSS));
    }
    var links = document.querySelectorAll('link[rel~="icon"]');
    if (!links.length && document.head) {
      var l = make("link", { rel: "icon" });
      document.head.appendChild(l);
      links = [l];
    }
    Array.prototype.forEach.call(links, function (l) {
      if (l.getAttribute("href") !== ICON) { l.type = "image/png"; l.href = ICON; }
    });

    // Fond de la maquette, à la place de toute image de fond de Carbonio.
    var container = document.querySelector('[data-testid="login-container"]');
    var app = document.getElementById("app") || document.body;
    if (app) {
      [app].concat(Array.prototype.slice.call(app.querySelectorAll("div"))).forEach(function (el) {
        var bg = getComputedStyle(el).backgroundImage || "";
        if (el === container || (bg.indexOf("url(") !== -1 && bg.indexOf(BG) === -1)) {
          set(el, "background-image", BACKDROP);
          set(el, "background-size", "cover");
          set(el, "background-position", "center");
        }
      });
    }

    // Carte : en-tête « LNHC م.و.س.ب · Carbonio » à la place du logo image.
    var card = document.querySelector('[data-testid="form-container"]');
    document.querySelectorAll('img[data-testid="logo"]').forEach(function (img) {
      if (img.getAttribute("src") !== LOGO && img.src.indexOf(LOGO) === -1) img.setAttribute("src", LOGO);
      var box = img.closest("a") || img;
      set(box, "display", "none");
    });
    if (card && !document.getElementById("lnhc-card-head")) {
      var form = card.querySelector('[data-testid="credentials-form"]') || card.querySelector("form");
      var host = form ? form.parentElement : card.firstElementChild;
      if (host) host.insertBefore(cardHead(), form || host.firstChild);
    }

    // Liens en texte coloré (« Mot de passe oublié ? ») : le bleu de Carbonio devient l'accent.
    if (card) card.querySelectorAll("div, span, p").forEach(function (el) {
      if (!el.children.length && getComputedStyle(el).color === "rgb(43, 115, 210)") set(el, "color", "#FFB4AB");
    });

    // Titre institutionnel à droite (grands écrans), seulement sur la page de connexion.
    var heroEl = document.getElementById("lnhc-hero");
    if (container && !heroEl) document.body.appendChild(hero());
    else if (!container && heroEl) heroEl.remove();
  }
  apply();
  new MutationObserver(apply).observe(document.documentElement, {
    childList: true, subtree: true, characterData: true,
    attributes: true, attributeFilter: ["width", "src", "href", "class"]
  });
  window.addEventListener("load", apply);
})();
EOF
sed -i "s#__TITLE__#${TITLE}#; s#__HOST__#${HOST}#g" "$JS_TMP"
if ! cmp -s "$JS_TMP" "$LOGIN/lnhc-brand.js"; then
  if [ "$MODE" = check ]; then todo "lnhc-brand.js"; else install -m 644 "$JS_TMP" "$LOGIN/lnhc-brand.js" && say "lnhc-brand.js installé"; fi
fi
rm -f "$JS_TMP"

INDEX="$LOGIN/index.html"
if [ -f "$INDEX" ] && ! grep -q 'lnhc-brand.js' "$INDEX"; then
  if [ "$MODE" = check ]; then
    todo "chargement de lnhc-brand.js dans index.html"
  else
    cp -f "$INDEX" "$INDEX.orig"
    sed -i 's#</head>#<script src="/static/login/lnhc-brand.js"></script></head>#' "$INDEX"
    sed -i 's#<style id="lnhc-logo">[^<]*</style>##' "$INDEX"
    grep -q 'lnhc-brand.js' "$INDEX" && say "index.html : lnhc-brand.js ajouté" || say "ATTENTION : index.html non modifié (pas de </head> ?)"
  fi
fi

# ---------------------------------------------------------------- 4. icônes d'onglet
while IFS= read -r -d '' f; do
  case "$f" in
    *.ico) s="$SRC/favicon.ico" ;;
    *.svg) s="$SRC/favicon.svg" ;;
    *.png) s="$SRC/favicon.png" ;;
    *) continue ;;
  esac
  [ -f "$s" ] || continue
  if ! cmp -s "$s" "$f"; then
    if [ "$MODE" = check ]; then todo "icône ${f#$WEB/}"; else [ -e "$f.orig" ] || cp "$f" "$f.orig"; install -m 644 "$s" "$f" && say "icône ${f#$WEB/} remplacée"; fi
  fi
done < <(find "$WEB" -type f -iname 'favicon*' -not -name '*.orig' -not -path "$LOGOS/*" -not -path "$WEB/backup_orig*" -print0 2>/dev/null)

# ------------------------------------------ 5. habillage du webmail (lnhc-webmail.js)
# Cartes arrondies et teintes LNHC, chargé par la page du webmail (carbonio-shell-ui).
if [ -f "$SRC/lnhc-webmail.js" ] && [ -d "$IRIS" ]; then
  if ! cmp -s "$SRC/lnhc-webmail.js" "$IRIS/lnhc-webmail.js"; then
    if [ "$MODE" = check ]; then todo "lnhc-webmail.js"; else install -m 644 "$SRC/lnhc-webmail.js" "$IRIS/lnhc-webmail.js" && say "lnhc-webmail.js installé"; fi
  fi
  while IFS= read -r -d '' idx; do
    grep -q 'lnhc-webmail.js' "$idx" && continue
    name=${idx#"$WEB"/}
    if [ "$MODE" = check ]; then
      todo "chargement de lnhc-webmail.js dans $name"
    else
      cp -f "$idx" "$idx.orig"
      sed -i 's#</head>#<script src="/static/iris/lnhc-webmail.js"></script></head>#' "$idx"
      if grep -q 'lnhc-webmail.js' "$idx"; then say "$name : lnhc-webmail.js ajouté"; else say "ATTENTION : $name non modifié (pas de </head> ?)"; fi
    fi
  done < <(find "$IRIS/carbonio-shell-ui" -name index.html -print0 2>/dev/null)
fi

# ------------------------------------- 6. couleur principale du webmail (rouge LNHC)
# Réglage officiel de Carbonio, gardé dans LDAP (une mise à jour ne l'efface pas) :
# boutons, sélection, liens et pastilles passent du bleu Carbonio au rouge LNHC.
ZMPROV=/opt/zextras/bin/zmprov
if [ -z "${LNHC_WEB:-}" ] && [ -x "$ZMPROV" ]; then
  colors=$(su - zextras -c "$ZMPROV -l gcf carbonioWebUiPrimaryColor carbonioWebUiDarkPrimaryColor" 2>/dev/null)
  if [ "$(printf '%s\n' "$colors" | grep -c ": $PRIMARY\$")" != 2 ]; then
    if [ "$MODE" = check ]; then
      todo "couleur principale du webmail"
    elif su - zextras -c "$ZMPROV -l mcf carbonioWebUiPrimaryColor '$PRIMARY' carbonioWebUiDarkPrimaryColor '$PRIMARY'" >/dev/null 2>&1; then
      say "couleur principale du webmail : $PRIMARY"
    else
      say "ATTENTION : couleur principale non réglée (zmprov indisponible ?), à refaire plus tard"
    fi
  fi
fi

if [ "$MODE" = check ]; then
  [ $missing = 0 ] && say "tout est en place" ; exit $missing
fi
say "terminé"
exit 0
