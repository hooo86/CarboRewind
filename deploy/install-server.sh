#!/usr/bin/env bash
# CarboRewind server installer (single host, Docker Compose).
#
#   sudo ./deploy/install-server.sh --server-name carborewind.example.org \
#        [--tls-cert fullchain.pem --tls-key privkey.pem] [--install-dir /opt/carborewind]
#        [--local-ca] [--restore carborewind-<date>.crsb]
#        [--cloudflare [--public-name carborewind.example.com] [--acme-email admin@example.org]
#         [--cloudflare-new-token]]
#
# Without --tls-cert, a local certificate authority (tls/local-ca.crt, to import into the
# browsers' trusted roots) signs the HTTPS certificate. --local-ca re-issues it that way
# (e.g. to replace an older self-signed certificate that browsers refuse).
# --cloudflare: Let's Encrypt certificate through the Cloudflare DNS API (DNS-01 challenge,
# works with a private address), renewed automatically and supervised (docs/https.md). The
# API token (Zone → DNS → Edit) is asked once, or read from CLOUDFLARE_API_TOKEN, and kept
# in secrets/cloudflare.ini (0600); --cloudflare-new-token replaces it. Kept on later runs.
# --public-name: the certificate is for this name of the Cloudflare zone (browsers), while
# --server-name keeps the local CA certificate that the agents use; nginx picks by SNI.
#
# --restore rebuilds the server from an encrypted server backup (Paramètres → Sauvegarde du
# serveur): database, .env, tls/ and the agents' CA come back, so the agents reconnect by
# themselves. Only into a new installation; the key (crsbk1_…) is asked for, never an argument.
#
# Idempotent: re-running it upgrades the stack (rebuild + migrations) and never overwrites
# existing secrets, TLS material or the agents' CA.
set -euo pipefail

INSTALL_DIR=/opt/carborewind
SERVER_NAME=""
TLS_CERT=""
TLS_KEY=""
LOCAL_CA=0
RESTORE=""
CLOUDFLARE=0
CF_NEW_TOKEN=0
FORCE_CLOUDFLARE=0
ACME_EMAIL=""
ACME_EMAIL_SET=0
ACME_STAGING=0
PUBLIC_NAME=""
PUBLIC_NAME_SET=0

die() { echo "error: $*" >&2; exit 1; }
say() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }

while [ $# -gt 0 ]; do
    case "$1" in
        --server-name) SERVER_NAME="${2:-}"; shift 2 ;;
        --tls-cert) TLS_CERT="${2:-}"; shift 2 ;;
        --tls-key) TLS_KEY="${2:-}"; shift 2 ;;
        --install-dir) INSTALL_DIR="${2:-}"; shift 2 ;;
        --local-ca) LOCAL_CA=1; shift ;;
        --restore) RESTORE="${2:-}"; shift 2 ;;
        --cloudflare) CLOUDFLARE=1; shift ;;
        --cloudflare-new-token) CLOUDFLARE=1; CF_NEW_TOKEN=1; shift ;;
        --acme-email) ACME_EMAIL="${2:-}"; ACME_EMAIL_SET=1; shift 2 ;;
        --acme-staging) ACME_STAGING=1; shift ;;
        --force-cloudflare) CLOUDFLARE=1; FORCE_CLOUDFLARE=1; shift ;;
        --public-name) PUBLIC_NAME="${2:-}"; PUBLIC_NAME_SET=1; shift 2 ;;
        -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
        *) die "unknown option $1" ;;
    esac
done

[ "$(id -u)" = "0" ] || die "run as root (sudo)"
[[ "$SERVER_NAME" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$ ]] \
    || die "--server-name must be a DNS name, e.g. carborewind.example.org"
if [ -n "$TLS_CERT$TLS_KEY" ]; then
    [ -r "$TLS_CERT" ] && [ -r "$TLS_KEY" ] || die "--tls-cert and --tls-key must both be readable files"
fi
if [ "$CLOUDFLARE" = 1 ] && { [ -n "$TLS_CERT" ] || [ "$LOCAL_CA" = 1 ]; }; then
    die "--cloudflare cannot be combined with --tls-cert or --local-ca"
fi
if [ -n "$ACME_EMAIL" ] \
        && ! [[ "$ACME_EMAIL" =~ ^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}$ ]]; then
    die "--acme-email must be an e-mail address"
fi
if [ -n "$PUBLIC_NAME" ]; then
    [[ "$PUBLIC_NAME" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$ ]] \
        || die "--public-name must be a DNS name, e.g. carborewind.example.com"
    [ "$CLOUDFLARE" = 1 ] || die "--public-name goes with --cloudflare"
fi
command -v docker >/dev/null || die "Docker is required (https://docs.docker.com/engine/install/)"
docker compose version >/dev/null 2>&1 || die "Docker Compose v2 plugin is required"
command -v openssl >/dev/null || die "openssl is required"
if [ -n "$RESTORE" ]; then
    [ -r "$RESTORE" ] || die "--restore: cannot read $RESTORE"
    RESTORE="$(cd "$(dirname "$RESTORE")" && pwd)/$(basename "$RESTORE")"
    [ ! -f "$INSTALL_DIR/deploy/.env" ] \
        || die "--restore only into a new installation ($INSTALL_DIR/deploy/.env already exists)"
fi

SRC="$(cd "$(dirname "$0")/.." && pwd)"
umask 077

say "installing files into $INSTALL_DIR"
mkdir -p "$INSTALL_DIR"
if [ "$SRC" != "$(cd "$INSTALL_DIR" && pwd)" ]; then
    for part in backend frontend deploy docs LICENSE README.md CHANGELOG.md VERSION; do
        [ -e "$SRC/$part" ] || continue
        rm -rf "${INSTALL_DIR:?}/$part.new"
        cp -a "$SRC/$part" "$INSTALL_DIR/$part.new"
        # Keep the generated secrets and TLS files of a previous installation.
        if [ "$part" = deploy ] && [ -d "$INSTALL_DIR/deploy" ]; then
            for keep in .env tls agent-dist agent-signing.key carbonio-ssh.key carbonio-ssh.key.pub \
                    secrets letsencrypt acme; do
                [ -e "$INSTALL_DIR/deploy/$keep" ] && cp -a "$INSTALL_DIR/deploy/$keep" "$INSTALL_DIR/deploy.new/"
            done
        fi
        rm -rf "${INSTALL_DIR:?}/$part"
        mv "$INSTALL_DIR/$part.new" "$INSTALL_DIR/$part"
    done
fi
cd "$INSTALL_DIR/deploy"
COMPOSE=(docker compose -f docker-compose.prod.yml)

RESTORE_DIR="$INSTALL_DIR/restore"
if [ -n "$RESTORE" ]; then
    # The decrypted archive holds every secret: removed whatever happens.
    trap 'rm -rf "$RESTORE_DIR"' EXIT
    say "restoring from $(basename "$RESTORE"): building the API image"
    docker build -q -t carborewind-api:local ../backend >/dev/null
    rm -rf "$RESTORE_DIR"
    install -d -o 10001 -g 10001 -m 700 "$RESTORE_DIR"
    install -o 10001 -g 10001 -m 600 "$RESTORE" "$RESTORE_DIR/archive.crsb"
    read -rsp "Clé de restauration (crsbk1_…) : " RESTORE_KEY </dev/tty
    echo
    printf '%s\n' "$RESTORE_KEY" | docker run --rm -i --network none \
        -v "$RESTORE_DIR:/restore" carborewind-api:local \
        carborewind-api server-restore unpack /restore/archive.crsb /restore/unpacked \
        || die "the archive could not be decrypted (wrong key or damaged file)"
    unset RESTORE_KEY
    install -m 600 "$RESTORE_DIR/unpacked/env" .env
    rm -rf tls
    cp -a "$RESTORE_DIR/unpacked/tls" tls
    chown -R root:root tls .env
    if [ -f "$RESTORE_DIR/unpacked/agent-signing.key" ]; then
        install -o root -g root -m 600 "$RESTORE_DIR/unpacked/agent-signing.key" agent-signing.key
    fi
    if [ -f "$RESTORE_DIR/unpacked/carbonio-ssh.key" ]; then
        install -o root -g root -m 600 "$RESTORE_DIR/unpacked/carbonio-ssh.key" carbonio-ssh.key
        ssh-keygen -y -f carbonio-ssh.key | sed 's/$/ carborewind/' > carbonio-ssh.key.pub
    fi
    say "secrets and certificates restored (.env, tls/)"
fi

if [ ! -f .env ]; then
    say "generating secrets (.env, mode 0600)"
    rand() { openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c "$1"; }
    cat > .env <<ENV
# Generated by install-server.sh — keep this file secret and backed up.
SERVER_NAME=$SERVER_NAME
POSTGRES_DB=carborewind
POSTGRES_USER=carborewind
POSTGRES_PASSWORD=$(rand 40)
CARBOREWIND_AGENT_PROXY_SECRET=$(rand 48)
CARBOREWIND_LOG_LEVEL=INFO
ENV
else
    say "keeping existing .env"
    sed -i "s/^SERVER_NAME=.*/SERVER_NAME=$SERVER_NAME/" .env
fi
# Encrypts secrets stored in the database (SMTP password…). Added to older installs too;
# losing it means re-entering those secrets, never losing backups.
if ! grep -q '^CARBOREWIND_SECRET_KEY=' .env; then
    say "generating CARBOREWIND_SECRET_KEY"
    echo "CARBOREWIND_SECRET_KEY=$(openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 48)" >> .env
fi
# Bearer token for Prometheus to scrape https://<server>/metrics.
if ! grep -q '^CARBOREWIND_METRICS_TOKEN=' .env; then
    say "generating CARBOREWIND_METRICS_TOKEN (Prometheus)"
    echo "CARBOREWIND_METRICS_TOKEN=$(openssl rand -base64 48 | tr -dc 'A-Za-z0-9' | head -c 40)" >> .env
fi
chmod 600 .env

# .env helpers (values are validated before: no shell nor sed metacharacters).
env_get() { sed -n "s/^$1=//p" .env | tail -1; }
env_set() {
    if grep -q "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi
}
# HTTPS certificate mode: cloudflare (Let's Encrypt), local_ca or custom (--tls-cert).
PREV_MODE="$(env_get CARBOREWIND_TLS_MODE)"
if [ -n "$TLS_CERT" ]; then TLS_MODE=custom
elif [ "$LOCAL_CA" = 1 ]; then TLS_MODE=local_ca
elif [ "$CLOUDFLARE" = 1 ]; then TLS_MODE=cloudflare
elif [ -n "$PREV_MODE" ]; then TLS_MODE="$PREV_MODE"
elif [ -f tls/local-ca.key ] || [ ! -f tls/server.crt ]; then TLS_MODE=local_ca
else TLS_MODE=custom
fi
case "$TLS_MODE" in cloudflare|local_ca|custom) ;; *) TLS_MODE=local_ca ;; esac
# Let's Encrypt state (acme service): status.json (read by the API), requests/ (written by it).
install -d -m 755 acme
install -d -o 10001 -g 10001 -m 700 acme/requests

mkdir -p tls
if [ -n "$TLS_CERT" ]; then
    say "installing the provided TLS certificate"
    install -m 0644 "$TLS_CERT" tls/server.crt
    install -m 0600 "$TLS_KEY" tls/server.key
elif [ "$LOCAL_CA" = 1 ] || [ ! -f tls/server.crt ]; then
    # A local CA (CA:TRUE, signs certificates only) and a server certificate it signs
    # (CA:FALSE, serverAuth): browsers accept it once local-ca.crt is a trusted root, which
    # they refuse for a self-signed certificate that is its own CA.
    if [ ! -f tls/local-ca.key ]; then
        say "creating the local certificate authority (tls/local-ca.crt, 10 years)"
        openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 \
            -subj "/CN=CarboRewind local CA ($SERVER_NAME)" \
            -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
            -addext "keyUsage=critical,keyCertSign,cRLSign" \
            -keyout tls/local-ca.key -out tls/local-ca.crt 2>/dev/null
        chmod 600 tls/local-ca.key
        chmod 644 tls/local-ca.crt
    fi
    say "issuing the HTTPS certificate of $SERVER_NAME with the local CA (825 days)"
    ext="$(mktemp)"
    printf '%s\n' "basicConstraints=critical,CA:FALSE" \
        "keyUsage=critical,digitalSignature,keyEncipherment" \
        "extendedKeyUsage=serverAuth" "subjectAltName=DNS:$SERVER_NAME" > "$ext"
    openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
        -subj "/CN=$SERVER_NAME" -keyout tls/server.key.new -out tls/server.csr 2>/dev/null
    openssl x509 -req -in tls/server.csr -CA tls/local-ca.crt -CAkey tls/local-ca.key \
        -CAcreateserial -days 825 -sha256 -extfile "$ext" -out tls/server.leaf 2>/dev/null
    rm -f "$ext" tls/server.csr
    cat tls/server.leaf tls/local-ca.crt > tls/server.crt
    mv tls/server.key.new tls/server.key
    rm -f tls/server.leaf
    chmod 644 tls/server.crt
fi
# The nginx master process reads the key as root at startup: owner-only is enough.
chmod 600 tls/server.key

CF_INI=secrets/cloudflare.ini
# Mounted into the acme service whatever the mode (only cloudflare uses them).
install -d -m 700 secrets letsencrypt
if [ "$TLS_MODE" = cloudflare ]; then
    if [ "$CF_NEW_TOKEN" = 1 ] || [ ! -s "$CF_INI" ] || [ -n "${CLOUDFLARE_API_TOKEN:-}" ]; then
        CF_TOKEN="${CLOUDFLARE_API_TOKEN:-}"
        if [ -z "$CF_TOKEN" ]; then
            echo "Jeton d'API Cloudflare (droit Zone → DNS → Modifier sur la zone du nom à certifier)"
            read -rsp "Jeton (non affiché) : " CF_TOKEN </dev/tty
            echo
        fi
        [[ "$CF_TOKEN" =~ ^[A-Za-z0-9_-]{20,200}$ ]] \
            || die "the Cloudflare API token looks wrong (letters, digits, _ and - only)"
        printf '# Cloudflare API token (Zone → DNS → Edit), written by install-server.sh\n%s\n' \
            "dns_cloudflare_api_token = $CF_TOKEN" > "$CF_INI.new"
        unset CF_TOKEN
        chown root:root "$CF_INI.new"
        chmod 600 "$CF_INI.new"
        mv "$CF_INI.new" "$CF_INI"
        say "Cloudflare API token saved in $INSTALL_DIR/deploy/$CF_INI (mode 0600)"
    fi
    if [ "$ACME_EMAIL_SET" = 1 ]; then env_set CARBOREWIND_ACME_EMAIL "$ACME_EMAIL"; fi
    if [ "$PUBLIC_NAME_SET" = 1 ]; then
        if [ -n "$PUBLIC_NAME" ] && [ "$PUBLIC_NAME" != "$SERVER_NAME" ]; then
            env_set CARBOREWIND_PUBLIC_NAME "$PUBLIC_NAME"
        else
            sed -i '/^CARBOREWIND_PUBLIC_NAME=/d' .env
        fi
    fi
    PUBLIC_NAME="$(env_get CARBOREWIND_PUBLIC_NAME)"
    if [ "$CLOUDFLARE" = 1 ]; then env_set CARBOREWIND_ACME_STAGING "$ACME_STAGING"; fi
else
    env_set CARBOREWIND_TLS_MODE "$TLS_MODE"
    sed -i '/^COMPOSE_PROFILES=/d; /^CARBOREWIND_PUBLIC_NAME=/d' .env
    PUBLIC_NAME=""
fi
chmod 600 .env
# nginx serves tls/public.* for the public name (SNI): Let's Encrypt writes them; until
# then, and without a public name, they are a copy of the server certificate.
if [ -z "$PUBLIC_NAME" ] || [ ! -f tls/public.crt ]; then
    install -m 0644 tls/server.crt tls/public.crt
    install -m 0600 tls/server.key tls/public.key
fi

# Agent updates from the interface: packages are signed with this key (root only); the agents
# install a package only when its signature verifies with the public key built into them.
if [ ! -f agent-signing.key ]; then
    say "generating the agent update signing key (agent-signing.key, mode 0600)"
    openssl genpkey -algorithm ed25519 -out agent-signing.key
fi
chown root:root agent-signing.key
chmod 600 agent-signing.key
PUBKEY_DIR=/usr/local/share/carborewind
install -d -m 755 "$PUBKEY_DIR"
openssl pkey -in agent-signing.key -pubout -out "$PUBKEY_DIR/agent-signing.pub"
chmod 644 "$PUBKEY_DIR/agent-signing.pub"

# SSH key of CarboRewind for the root access to the Carbonio servers (Mise à jour Carbonio):
# its public half goes into /root/.ssh/authorized_keys there; no root password needed.
if [ ! -f carbonio-ssh.key ]; then
    say "generating the SSH key for the Carbonio servers (carbonio-ssh.key, mode 0600)"
    ssh-keygen -q -t ed25519 -N '' -C carborewind -f carbonio-ssh.key
fi
chown root:root carbonio-ssh.key carbonio-ssh.key.pub
chmod 600 carbonio-ssh.key
chmod 644 carbonio-ssh.key.pub

# What the API puts into the encrypted server backup (it cannot read the root-only originals).
copy_server_state_tls() {
    install -o 10001 -g 10001 -m 600 .env server-state/env
    rm -rf server-state/tls
    cp -a tls server-state/tls
    chown -R 10001:10001 server-state/tls
    chmod -R u=rwX,go= server-state/tls
}
rm -rf server-state
install -d -o 10001 -g 10001 -m 700 server-state
copy_server_state_tls
install -o 10001 -g 10001 -m 600 agent-signing.key server-state/agent-signing.key
install -o 10001 -g 10001 -m 600 carbonio-ssh.key server-state/carbonio-ssh.key
install -o 10001 -g 10001 -m 644 carbonio-ssh.key.pub server-state/carbonio-ssh.key.pub
# Version shown in the interface (tableau de bord): the release of the VERSION file and the
# build (commit and its date) when installed from a git clone.
RELEASE="$(tr -d '[:space:]' < "$SRC/VERSION" 2>/dev/null || echo unknown)"
COMMIT="" COMMIT_DATE=""
if [ -d "$SRC/.git" ]; then
    COMMIT="$(git -C "$SRC" rev-parse --short HEAD 2>/dev/null || true)"
    COMMIT_DATE="$(git -C "$SRC" log -1 --format=%cI 2>/dev/null || true)"
fi
printf '{"version": "%s", "commit": "%s", "commit_date": "%s", "installed_at": "%s"}\n' \
    "$RELEASE" "$COMMIT" "$COMMIT_DATE" "$(date -Iseconds)" > server-state/version.json
chown 10001:10001 server-state/version.json
chmod 644 server-state/version.json
say "CarboRewind $RELEASE${COMMIT:+ (build $COMMIT)}"

# Reconstruction (menu of the interface) installs this package on the new Carbonio VM.
mkdir -p agent-dist
# Built as the user who ran sudo, else as the owner of the clone (root included: a root
# shell has no SUDO_USER, and the package must still be rebuilt, or the agents keep being
# offered the old one and never update).
BUILD_USER="${SUDO_USER:-}"
if [ -z "$BUILD_USER" ] || [ "$BUILD_USER" = root ]; then
    BUILD_USER="$(stat -c %U "$SRC")"
elif ! sudo -u "$BUILD_USER" test -w "$SRC" -a -x "$SRC" 2>/dev/null; then
    # « sudo -i » from a personal account, clone under /root: that account cannot enter it.
    echo "    $BUILD_USER cannot write to $SRC: building as its owner instead"
    BUILD_USER="$(stat -c %U "$SRC")"
fi
BUILD_LOG="$(mktemp)"
if [ -d "$SRC/.git" ]; then
    say "building the agent package (updates, Reconstruction) as $BUILD_USER"
    # shellcheck disable=SC2024  # the log is written by root, on purpose
    if sudo -u "$BUILD_USER" -H env UPDATE_PUBKEY="$PUBKEY_DIR/agent-signing.pub" \
            PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
            bash -c 'cd "$1" && rm -f dist/carborewind-agent_*.deb \
            && deploy/packaging/agent/build-deb.sh dist' _ "$SRC" >"$BUILD_LOG" 2>&1; then
        rm -f agent-dist/carborewind-agent_*.deb agent-dist/agent-update.json
        cp "$SRC"/dist/carborewind-agent_*_amd64.deb agent-dist/
        DEB_FILE="$(ls agent-dist/carborewind-agent_*_amd64.deb)"
        echo "    $(basename "$DEB_FILE")"
        # Offered to the agents (Serveur de secours page): version, checksum, signature.
        DEB_VERSION="$(dpkg-deb -f "$DEB_FILE" Version)"
        DEB_SHA="$(sha256sum "$DEB_FILE" | cut -d' ' -f1)"
        SIGN_DIR="$(mktemp -d)"
        printf 'carborewind-agent %s %s' "$DEB_VERSION" "$DEB_SHA" > "$SIGN_DIR/message"
        openssl pkeyutl -sign -inkey agent-signing.key -rawin \
            -in "$SIGN_DIR/message" -out "$SIGN_DIR/signature"
        printf '{"file": "%s", "version": "%s", "sha256": "%s", "size": %s, "signature": "%s"}\n' \
            "$(basename "$DEB_FILE")" "$DEB_VERSION" "$DEB_SHA" "$(stat -c %s "$DEB_FILE")" \
            "$(base64 -w0 "$SIGN_DIR/signature")" > agent-dist/agent-update.json
        rm -rf "$SIGN_DIR"
        echo "    signed for the agent updates (version $DEB_VERSION)"
    else
        # An old package would still be offered: the agents would stay on their version.
        rm -f agent-dist/agent-update.json
        echo "    warning: the agent package could not be built; the agents will NOT update." >&2
        tail -5 "$BUILD_LOG" | sed 's/^/      /' >&2
        echo "    uv missing? as $BUILD_USER: curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
        echo "    then run install-server.sh again." >&2
    fi
else
    rm -f agent-dist/agent-update.json
    echo "    warning: $SRC is not a git clone: no agent package, the agents will NOT update." >&2
fi
rm -f "$BUILD_LOG"
chmod 755 agent-dist
chmod 644 agent-dist/*.deb agent-dist/*.json 2>/dev/null || true

say "building images (first run: several minutes)"
"${COMPOSE[@]}" build --pull

say "starting PostgreSQL and Redis"
"${COMPOSE[@]}" up -d --wait db redis

"${COMPOSE[@]}" run --rm --user root --entrypoint sh api -c \
    'chown 10001:10001 /var/lib/carborewind/pki && chmod 700 /var/lib/carborewind/pki'

if [ -n "$RESTORE" ]; then
    say "restoring the database and the agents' certificate authority"
    "${COMPOSE[@]}" run --rm -v "$RESTORE_DIR/unpacked:/restore:ro" api \
        carborewind-api server-restore load /restore
    rm -rf "$RESTORE_DIR"
fi

say "applying database migrations"
"${COMPOSE[@]}" run --rm api alembic upgrade head

say "agents' certificate authority"
if "${COMPOSE[@]}" run --rm --entrypoint sh api -c 'test -f /var/lib/carborewind/pki/ca.key'; then
    echo "    CA already present: kept"
else
    "${COMPOSE[@]}" run --rm api carborewind-api pki-init
fi
# nginx needs to read ca.crt (public) through the read-only volume.
"${COMPOSE[@]}" run --rm --user root --entrypoint sh api -c 'chmod 755 /var/lib/carborewind/pki'

if [ "$TLS_MODE" = cloudflare ]; then
    say "Let's Encrypt certificate of ${PUBLIC_NAME:-$SERVER_NAME} (DNS-01 challenge through Cloudflare)"
    # Agents older than 1.1.0 trust only the local CA: they would lose the server, and
    # could not even download the update that fixes it. With a public name, the server name
    # keeps the local CA certificate: nothing changes for the agents.
    if [ "$PREV_MODE" != cloudflare ] && [ "$FORCE_CLOUDFLARE" != 1 ] && [ -z "$PUBLIC_NAME" ] \
            && ! "${COMPOSE[@]}" run --rm api carborewind-api tls-agents-ready; then
        echo "    warning: the agents above must update first (automatic, within about ten" >&2
        echo "    minutes when idle; versions on the Tableau de bord). The current certificate" >&2
        echo "    is kept; run the same command with --cloudflare again afterwards" >&2
        echo "    (--force-cloudflare to switch anyway)." >&2
        TLS_MODE="${PREV_MODE:-local_ca}"
        env_set CARBOREWIND_TLS_MODE "$TLS_MODE"
        sed -i '/^COMPOSE_PROFILES=/d; /^CARBOREWIND_PUBLIC_NAME=/d' .env
        PUBLIC_NAME=""
    else
        env_set CARBOREWIND_TLS_MODE cloudflare
        sed -i '/^COMPOSE_PROFILES=/d' .env
        if "${COMPOSE[@]}" run --rm acme issue; then
            echo "    certificate installed into tls/ (renewed automatically 30 days before expiry)"
        else
            echo "    warning: the certificate could not be issued (see the certbot output above);" >&2
            echo "    HTTPS keeps the previous certificate and the acme service retries every 12 h." >&2
        fi
    fi
    chmod 600 .env
    copy_server_state_tls
fi

say "starting the whole stack"
# The containers that bind-mount files of deploy/ (server-state/, agent-dist/, tls/) are
# always recreated: deploy/ and server-state/ were replaced above, and a container kept
# from the previous run would still see the deleted directories (« env is missing » on a
# server backup, an old agent package). nginx also reloads a new or renewed certificate.
"${COMPOSE[@]}" up -d --wait --force-recreate --no-deps api scheduler
"${COMPOSE[@]}" up -d --wait
"${COMPOSE[@]}" up -d --wait --force-recreate --no-deps proxy
# The renewal service follows the mode just set (TLS_MODE in .env).
"${COMPOSE[@]}" up -d --wait --force-recreate --no-deps acme
"${COMPOSE[@]}" exec -T api test -f /etc/carborewind-server/env \
    || die "the API does not see server-state/env — see: ${COMPOSE[*]} logs api"

say "health check"
for _ in $(seq 1 30); do
    if curl -fsk --resolve "$SERVER_NAME:443:127.0.0.1" "https://$SERVER_NAME/readyz" >/dev/null; then
        ok=1; break
    fi
    sleep 2
done
[ "${ok:-0}" = 1 ] || die "the API does not answer on https://$SERVER_NAME/readyz — see: ${COMPOSE[*]} logs api proxy"

cat <<EOF

CarboRewind server is running: https://${PUBLIC_NAME:-$SERVER_NAME}

Next steps (see docs/install.md):
  1. First super-admin:
       cd $INSTALL_DIR/deploy && docker compose -f docker-compose.prod.yml run --rm api carborewind-api create-user admin
  2. Register the agent of your Carbonio server and get its one-time token:
       docker compose -f docker-compose.prod.yml run --rm api carborewind-api agent-create mx1 mail.example.org
EOF
if [ "$TLS_MODE" = cloudflare ]; then
    cat <<EOF
  3. HTTPS: Let's Encrypt certificate through Cloudflare, renewed automatically; state and
     alerts on the Tableau de bord (Certificat HTTPS).
       docker compose -f docker-compose.prod.yml logs acme
EOF
elif [ "$TLS_MODE" = local_ca ]; then
    cat <<EOF
  3. Copy the local CA to the Carbonio server, and import it into the browsers' trusted
     roots (Windows: certutil -addstore -user Root local-ca.crt):
       $INSTALL_DIR/deploy/tls/local-ca.crt   ->   /etc/carborewind/api-ca.crt
     Or a Let's Encrypt certificate, nothing to import: --cloudflare (docs/https.md).
EOF
fi
