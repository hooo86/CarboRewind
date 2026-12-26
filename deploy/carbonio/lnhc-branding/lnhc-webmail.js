/* LNHC : habillage du webmail Carbonio, d'après la maquette « Webmail LNHC » (lnhc-branding.sh).
   Ne change que l'apparence : panneaux en cartes arrondies séparées, fond et teintes LNHC.
   - Mode clair : fond #F8F4F3, cartes blanches ; les bleus du thème Carbonio sont remplacés
     par les rouges LNHC dans ses règles de style (en plus de carbonioWebUiPrimaryColor).
   - Mode sombre (DarkReader, intégré à Carbonio) : ses gris et ses bleus passent par des
     variables --darkreader-*-RRGGBB, redéfinies ici avec la palette bordeaux de la maquette.
   La feuille porte la classe « darkreader » pour que DarkReader ne la retraite pas. */
(function () {
  var PANELS = ["MainHeaderContainer", "SideMenuContainer", "SideSecondaryBarContainer",
    "list-wrapper", "third-panel"].map(function (t) { return '[data-testid="' + t + '"]'; }).join(",");
  var DARK = {
    // fonds
    "background-ffffff": "#271716", "background-f5f6f8": "#271716", "background-e6e9ed": "#321F1D",
    "background-e6e6e6": "#331F1E", "background-f0f0f0": "#2C1B1A", "background-d7dbe3": "#3A2624",
    "background-d9d9d9": "#3D2A28", "background-cfd5dc": "#3D2A28",
    // textes
    "text-000000": "#FADCD8", "text-ffffff": "#FFE0DC", "text-0d0d0d": "#F5D8D4", "text-1a1a1a": "#F0D2CE",
    "text-282828": "#EBCAC6", "text-333333": "#E4BEB9", "text-cccccc": "#E4BEB9", "text-e6e6e6": "#EED0CC",
    "text-828282": "#B39490", "text-a9a9a9": "#C4A39F",
    // bordures
    "border-ffffff": "#4A3331", "border-e6e6e6": "#4F3735", "border-d9d9d9": "#553C39",
    "border-cccccc": "#5B403D", "border-aeaeae": "#5B403D", "border-a6a6a6": "#5B403D",
    "border-808080": "#6B4F4B", "border-4c4c4c": "#8C6E6A", "border-414141": "#8C6E6A",
    "border-333333": "#8C6E6A", "border-282828": "#8C6E6A", "border-1b1b1b": "#8C6E6A",
    "border-1a1a1a": "#8C6E6A", "border-0d0d0d": "#8C6E6A",
    // bleus de Carbonio (avant ou sans la couleur principale LNHC) -> rouges LNHC
    "background-2b73d2": "#C82323", "background-225ca8": "#A81C1C", "background-216ba5": "#B01F1F",
    "background-1d5d90": "#9A1B1B", "background-0060d4": "#8F1D1D", "background-abc6ed": "#4A1D1B",
    "text-2b73d2": "#FFB4AB", "text-225ca8": "#FFB4AB", "text-0040ff": "#FFB4AB",
    "border-2b73d2": "#C82323", "border-225ca8": "#C82323", "border-1e5092": "#C82323",
    "border-aac8ee": "#6B2A27", "border-b2d7ff": "#8F1D1D",
    // sélection et survol (dossier actif, message ouvert)
    "background-aac8ee": "#5A221F", "background-aac7ee": "#5A221F", "background-abc7ed": "#4A1D1B",
    "background-96b8e8": "#6B2724", "background-96b8e9": "#6B2724",
    "background-1e5092": "#9A1B1B", "background-1e5093": "#9A1B1B",
    "text-1e5092": "#FFB4AB", "text-aac8ee": "#FFB4AB"
  };
  var darkVars = Object.keys(DARK).map(function (k) { return "--darkreader-" + k + ":" + DARK[k]; }).join(";");
  var CSS = [
    ':root{--lnhc-page:#F8F4F3;--lnhc-panel:#FFFFFF;--lnhc-line:#E8D6D3;--lnhc-av-text:#5B403D;--lnhc-grip:#D4B5B0}',
    'html[data-darkreader-scheme="dark"]{--lnhc-page:#1E0F0E;--lnhc-panel:#271716;--lnhc-line:#5B403D;--lnhc-av-text:#E4BEB9;--lnhc-grip:#8C6E6A;',
    '--darkreader-neutral-background:#271716;--darkreader-neutral-text:#FADCD8;',
    '--darkreader-selection-background:#8F1D1D;--darkreader-selection-text:#FFE0DC;', darkVars, '}',
    'body,#app,#app>div{background-color:var(--lnhc-page)!important}',
    // Conteneurs de Carbonio derrière les cartes : transparents, sinon leur couleur (plus claire
    // que le fond) se voit dans les coins arrondis.
    'div:has(>[data-testid="SideMenuContainer"]),div:has(>[data-testid="list-wrapper"]){background-color:transparent!important}',
    // Cartes : une bordure couleur du fond fait l'espacement sans changer la taille des blocs.
    PANELS, '{box-sizing:border-box!important;border:5px solid var(--lnhc-page)!important;',
    'border-radius:21px!important;background-color:var(--lnhc-panel)!important;',
    'background-clip:padding-box!important;box-shadow:none!important;position:relative!important;',
    'overflow:hidden!important}',
    // Liseré de la carte dessiné par-dessus le contenu : les bandes de titre (compte, « / Envoyé »)
    // ont leur propre fond, qui masquait un liseré dessiné en dessous.
    PANELS.split(",").map(function (p) { return p + "::after"; }).join(","),
    '{content:"";position:absolute;inset:0;border:1px solid var(--lnhc-line);border-radius:16px;',
    'pointer-events:none;z-index:10}',
    // En-tête : 60 px d'origine + 2 × 5 px d'espacement, sinon « Nouveau » (48 px) et la
    // recherche touchent le liseré. La partie basse prend la place restante.
    '[data-testid="MainHeaderContainer"]{height:70px!important;min-height:70px!important;flex-shrink:0!important}',
    '[data-testid="MainHeaderContainer"]+div{height:0!important;min-height:0!important;flex:1 1 auto!important}',
    // Pastilles d'initiales (couleurs au hasard chez Carbonio) : contour dans la liste ;
    // rouge pour un message non lu ou ouvert (data-lnhc-strong), le compte et le message lu.
    '[data-testid="list-wrapper"] [data-testid="avatar"]{background:var(--lnhc-panel)!important;',
    'box-shadow:inset 0 0 0 1px var(--lnhc-line)!important}',
    '[data-testid="list-wrapper"] [data-testid="avatar"] p{color:var(--lnhc-av-text)!important}',
    '[data-testid="list-wrapper"] [data-testid="avatar"][data-lnhc-strong],',
    '[data-testid="SideSecondaryBarContainer"] [data-testid="avatar"],[data-testid="third-panel"] [data-testid="avatar"]{',
    'background:#C82323!important;box-shadow:none!important}',
    '[data-testid="list-wrapper"] [data-testid="avatar"][data-lnhc-strong] p,',
    '[data-testid="SideSecondaryBarContainer"] [data-testid="avatar"] p,[data-testid="third-panel"] [data-testid="avatar"] p{',
    'color:#FFE0DC!important}',
    // Poignée de redimensionnement liste / message (repérée par markAvatars) : son trait
    // d'1 px traversait l'espace entre les cartes. À la place, une barre de prise au milieu
    // de l'espace, rouge au survol ; son conteneur passe au-dessus du panneau de droite.
    '[data-lnhc-handle]{border-color:transparent!important;background-color:transparent!important;',
    'position:relative!important;overflow:visible!important}',
    '[data-lnhc-handle]::before{content:"";position:absolute;top:50%;left:-3px;width:7px;height:44px;',
    'margin-top:-22px;border-radius:4px;background:var(--lnhc-grip);transition:background-color .15s}',
    '[data-lnhc-handle]:hover::before{background:#C82323}',
    '[data-lnhc-handle-box]{overflow:visible!important;position:relative!important;z-index:20!important}',
    // Colonne d'applications : 49 px d'origine + 2 × 5 px d'espacement, sinon ses boutons
    // de 36 px sont décalés et rognés.
    '[data-testid="SideMenuContainer"]{width:59px!important;min-width:59px!important;flex-shrink:0!important}',
    // Séparateur gris d'1 px entre dossiers et liste (porte la flèche de repli) : il élargissait
    // cette jonction et la barrait d'un trait. Invisible et sans largeur ; la flèche reste.
    '[data-testid="SideSecondaryBarContainer"]+div{background-color:transparent!important;width:0!important;',
    'min-width:0!important;overflow:visible!important}'
  ].join("");

  function apply() {
    if (!document.head || document.getElementById("lnhc-webmail-style")) return;
    var s = document.createElement("style");
    s.id = "lnhc-webmail-style";
    s.className = "darkreader lnhc";
    s.textContent = CSS;
    document.head.appendChild(s);
  }
  // Toujours en dernier dans <head>, pour passer après les feuilles de DarkReader.
  function keepLast() {
    var s = document.getElementById("lnhc-webmail-style");
    if (!s) return apply();
    if (s.nextElementSibling) document.head.appendChild(s);
  }
  // Mode clair : les bleus du thème Carbonio deviennent les rouges LNHC, directement dans
  // ses règles de style. Utile tant que la couleur principale réglée par zmprov n'arrive pas
  // au webmail (service /zx/login/v3/config en erreur). Le mode sombre a ses variables.
  var LIGHT = {
    "#2b73d2": "#C82323", "#225ca8": "#A81C1C", "#1e5092": "#9A1B1B", "#1e5093": "#9A1B1B",
    "#216ba5": "#B01F1F", "#1d5d90": "#9A1B1B",
    // bouton désactivé (recherche vide) et contours de focus : rouge clair, pas rose pâle
    "#aac8ee": "#E07F78", "#aac7ee": "#E07F78", "#abc7ed": "#F6D5D1", "#abc6ed": "#F6D5D1",
    "#96b8e8": "#EEBDB8", "#96b8e9": "#EEBDB8", "#bad9f1": "#F8DCD9", "#d5e3f6": "#F8DCD9",
    // gris-bleus des bandes de titre et des séparateurs : blanc et lignes chaudes de la maquette
    "#f5f6f8": "#FFFFFF", "#cfd5dc": "#E8D6D3", "#e6e9ed": "#F3E8E6"
  };
  var RGB = {};
  Object.keys(LIGHT).forEach(function (h) {
    var n = parseInt(h.slice(1), 16);
    RGB["rgb(" + (n >> 16) + ", " + ((n >> 8) & 255) + ", " + (n & 255) + ")"] = LIGHT[h];
  });
  var COLOR = /rgba?\(\d+, \d+, \d+(, [\d.]+)?\)/g;
  var done = typeof WeakSet === "function" ? new WeakSet() : null;
  function recolor(style) {
    for (var i = 0; i < style.length; i++) {
      var p = style[i], v = style.getPropertyValue(p);
      if (v.indexOf("rgb") === -1) continue;
      var nv = v.replace(COLOR, function (c) {
        if (c.indexOf("rgba") !== 0) return RGB[c] || c;
        var base = c.replace(/^rgba/, "rgb").replace(/, [\d.]+\)$/, ")");
        if (!RGB[base]) return c;
        var n = parseInt(RGB[base].slice(1), 16), a = c.match(/, ([\d.]+)\)$/)[1];
        return "rgba(" + (n >> 16) + ", " + ((n >> 8) & 255) + ", " + (n & 255) + ", " + a + ")";
      });
      if (nv !== v) style.setProperty(p, nv, style.getPropertyPriority(p));
    }
  }
  function walk(rules) {
    for (var i = 0; i < rules.length; i++) {
      var r = rules[i];
      if (done && done.has(r)) continue;
      var nested = r.cssRules && r.cssRules.length;
      if (nested) walk(r.cssRules);
      if (r.style) recolor(r.style);
      if (done && !nested) done.add(r);
    }
  }
  function lightRed() {
    if (document.documentElement.getAttribute("data-darkreader-scheme") === "dark") return;
    Array.prototype.forEach.call(document.styleSheets, function (sh) {
      var owner = sh.ownerNode;
      if (owner && /darkreader/.test(owner.className || "")) return;
      var rules;
      try { rules = sh.cssRules; } catch (e) { return; }
      if (rules) walk(rules);
    });
  }

  // Pastille rouge : message non lu (nom en gras) ou ouvert (son numéro est dans l'adresse).
  function markAvatars() {
    var open = (location.pathname.match(/\/(?:conversation|message)\/(-?\d+)/) || [])[1];
    var rows = document.querySelectorAll('[data-testid="list-wrapper"] [data-testid^="ConversationListItem"],' +
      '[data-testid="list-wrapper"] [data-testid^="MessageListItem"]');
    Array.prototype.forEach.call(rows, function (row) {
      var av = row.querySelector('[data-testid="avatar"]');
      if (!av) return;
      var name = row.querySelector('[data-testid="participants-name-label"]');
      var unread = name && parseInt(getComputedStyle(name).fontWeight, 10) >= 600;
      var id = (row.getAttribute("data-testid").match(/ListItem-(-?\d+)$/) || [])[1];
      var strong = unread || (open && id === open);
      if (strong && !av.hasAttribute("data-lnhc-strong")) av.setAttribute("data-lnhc-strong", "");
      else if (!strong && av.hasAttribute("data-lnhc-strong")) av.removeAttribute("data-lnhc-strong");
    });
    // Poignée de redimensionnement : bloc vide de moins de 4 px, curseur « resize ».
    var empties = document.querySelectorAll('[data-testid="LayoutSelectorOuterContainer"] div:empty:not([data-lnhc-handle])');
    Array.prototype.forEach.call(empties, function (d) {
      if (d.offsetWidth > 3 || !/resize/.test(getComputedStyle(d).cursor)) return;
      d.setAttribute("data-lnhc-handle", "");
      var box = d.parentElement && d.parentElement.parentElement;
      if (box) box.setAttribute("data-lnhc-handle-box", "");
    });
  }
  var pending = false;
  function soon() {
    if (pending) return;
    pending = true;
    setTimeout(function () { pending = false; markAvatars(); }, 150);
  }

  apply();
  lightRed();
  markAvatars();
  new MutationObserver(soon).observe(document.documentElement, { childList: true, subtree: true });
  new MutationObserver(function () { keepLast(); lightRed(); })
    .observe(document.head || document.documentElement, { childList: true });
  // Carbonio ajoute ses règles au fil de l'affichage, sans nouvelle balise : passage régulier
  // (les règles déjà vues sont sautées).
  setInterval(lightRed, 1000);
})();
