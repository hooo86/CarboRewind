#!/usr/bin/env bash
# Installe la personnalisation LNHC de Carbonio et la réapplication automatique
# après chaque mise à jour.   Usage : sudo ./install.sh
set -eu
[ "$(id -u)" = 0 ] || { echo "À lancer avec sudo : sudo ./install.sh"; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
SRC=/usr/local/share/lnhc-branding
USER_HOME=$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)

install -d -m 755 "$SRC"
for f in wallpaper.jpg login-bg.jpg login.png inside_logo.png favicon.png favicon.ico favicon.svg lnhc-webmail.js; do
  install -m 644 "$HERE/$f" "$SRC/$f"
done
# Script communautaire (déjà téléchargé et réglé dans ~/lnhc-login)
for c in "$HERE/carbonio_customLogo.sh" "$USER_HOME/lnhc-login/carbonio_customLogo.sh"; do
  if [ -f "$c" ]; then install -m 755 "$c" "$SRC/carbonio_customLogo.sh"; break; fi
done
[ -f "$SRC/carbonio_customLogo.sh" ] || echo "ATTENTION : carbonio_customLogo.sh introuvable : mettez-le dans $SRC"
install -m 755 "$HERE/lnhc-branding.sh" /usr/local/sbin/lnhc-branding.sh

# Réapplication automatique après chaque installation / mise à jour de paquets
cat > /etc/apt/apt.conf.d/99lnhc-branding <<'HOOK'
// Réapplique la personnalisation LNHC de Carbonio après une mise à jour (lnhc-branding.sh)
DPkg::Post-Invoke { "if [ -x /usr/local/sbin/lnhc-branding.sh ]; then /usr/local/sbin/lnhc-branding.sh --quiet || true; fi"; };
HOOK

echo "Installé. Application maintenant :"
/usr/local/sbin/lnhc-branding.sh
