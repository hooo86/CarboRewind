/* LNHC : habillage du webmail Carbonio, d'après la maquette « Webmail LNHC » (lnhc-branding.sh).
   Ne change que l'apparence : panneaux en cartes arrondies séparées, fond et teintes LNHC.
   - Mode clair : fond #F8F4F3, cartes blanches ; le rouge LNHC vient de la couleur principale
     de Carbonio (carbonioWebUiPrimaryColor, réglée par lnhc-branding.sh).
   - Mode sombre (DarkReader, intégré à Carbonio) : ses gris et ses bleus passent par des
     variables --darkreader-*-RRGGBB, redéfinies ici avec la palette bordeaux de la maquette.
   La feuille porte la classe « darkreader » pour que DarkReader ne la retraite pas. */
(function () {
  var PANELS = ["MainHeaderContainer", "SideMenuContainer", "SideSecondaryBarContainer",
    "list-wrapper", "third-panel"].map(function (t) { return '[data-testid="' + t + '"]'; }).join(",");
  var DARK = {
    // fonds
    "background-ffffff": "#271716", "background-f5f6f8": "#1E0F0E", "background-e6e9ed": "#321F1D",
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
    ':root{--lnhc-page:#F8F4F3;--lnhc-panel:#FFFFFF;--lnhc-line:#E8D6D3}',
    'html[data-darkreader-scheme="dark"]{--lnhc-page:#1E0F0E;--lnhc-panel:#271716;--lnhc-line:#5B403D;',
    '--darkreader-neutral-background:#271716;--darkreader-neutral-text:#FADCD8;',
    '--darkreader-selection-background:#8F1D1D;--darkreader-selection-text:#FFE0DC;', darkVars, '}',
    'body,#app,#app>div{background-color:var(--lnhc-page)!important}',
    // Cartes : une bordure couleur du fond fait l'espacement sans changer la taille des blocs.
    PANELS, '{box-sizing:border-box!important;border:5px solid var(--lnhc-page)!important;',
    'border-radius:21px!important;background-color:var(--lnhc-panel)!important;',
    'background-clip:padding-box!important;box-shadow:inset 0 0 0 1px var(--lnhc-line)!important;',
    'overflow:hidden!important}',
    // Colonne d'applications : 49 px d'origine + 2 × 5 px d'espacement, sinon ses boutons
    // de 36 px sont décalés et rognés.
    '[data-testid="SideMenuContainer"]{width:59px!important;min-width:59px!important;flex-shrink:0!important}'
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
  apply();
  new MutationObserver(keepLast).observe(document.head || document.documentElement, { childList: true });
})();
