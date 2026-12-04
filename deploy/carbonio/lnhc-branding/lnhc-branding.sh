#!/usr/bin/env bash
# lnhc-branding.sh — réapplique la personnalisation LNHC de Carbonio CE :
#   fond et logo de la page de connexion, logo du webmail, icône d'onglet,
#   titre « Messagerie LNHC », taille du logo et couleur du bouton.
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
for f in wallpaper.jpg login.png inside_logo.png favicon.png favicon.ico favicon.svg; do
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

# ------------------------------------- 3. titre, icône, taille du logo, couleur du bouton
JS_TMP=$(mktemp)
cat >"$JS_TMP" <<'EOF'
/* LNHC : titre, icône d'onglet, taille du logo et couleur du bouton (lnhc-branding.sh) */
(function () {
  var TITLE = "__TITLE__";
  var ICON = "/static/logos/__HOST__/favicon.png";
  var LOGO = "/static/logos/__HOST__/login.png";
  var WALL = "/static/logos/__HOST__/wallpaper.jpg";
  function set(el, prop, value) {
    if (el.style.getPropertyValue(prop) !== value || el.style.getPropertyPriority(prop) !== "important")
      el.style.setProperty(prop, value, "important");
  }
  function apply() {
    if (document.title !== TITLE) document.title = TITLE;
    var links = document.querySelectorAll('link[rel~="icon"]');
    if (!links.length) {
      var l = document.createElement("link");
      l.rel = "icon";
      document.head.appendChild(l);
      links = [l];
    }
    links.forEach(function (l) {
      if (l.getAttribute("href") !== ICON) { l.type = "image/png"; l.href = ICON; }
    });
    // Fond : tout bloc de la page qui affiche une image de fond autre que la nôtre.
    var app = document.getElementById("app") || document.body;
    if (app) {
      [app].concat(Array.prototype.slice.call(app.querySelectorAll("div"))).forEach(function (el) {
        var bg = getComputedStyle(el).backgroundImage || "";
        if (bg.indexOf("url(") !== -1 && bg.indexOf(WALL) === -1) {
          set(el, "background-image", "url(" + WALL + ")");
          set(el, "background-size", "cover");
          set(el, "background-position", "center");
        }
      });
    }
    document.querySelectorAll('img[data-testid="logo"]').forEach(function (img) {
      if (img.getAttribute("src") !== LOGO && img.src.indexOf(LOGO) === -1) img.setAttribute("src", LOGO);
      if (img.hasAttribute("width")) img.removeAttribute("width");
      set(img, "width", "100%");
      set(img, "max-width", "340px");
      set(img, "height", "auto");
      set(img, "max-height", "none");
    });
    document.querySelectorAll('[data-testid="form-container"] button, form[data-testid="credentials-form"] button').forEach(function (b) {
      if (!b.textContent.trim()) return; // l'œil du mot de passe : on n'y touche pas
      set(b, "background", "linear-gradient(90deg, #E52528, #F26F22)");
      set(b, "border-color", "transparent");
      set(b, "color", "#ffffff");
      set(b, "font-weight", "700");
      set(b, "border-radius", "6px");
    });
    document.querySelectorAll('[data-testid="form-container"] a').forEach(function (a) {
      if (a.querySelector("img")) return; // le lien du logo
      set(a, "color", "#E52528");
    });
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

if [ "$MODE" = check ]; then
  [ $missing = 0 ] && say "tout est en place" ; exit $missing
fi
say "terminé"
exit 0
