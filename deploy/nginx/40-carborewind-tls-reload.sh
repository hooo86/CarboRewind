#!/bin/sh
# Run by the nginx image before nginx starts (/docker-entrypoint.d): watches the HTTPS
# certificate and reloads nginx when it is replaced (Let's Encrypt renewal by the acme
# service, see certbot/acme.py). The configuration is tested first; a failed test is
# retried on the next pass instead of being forgotten.
# server.crt: certificate of the server name; public.crt: of the public name (SNI).
CERTS="/etc/nginx/tls/server.crt /etc/nginx/tls/public.crt"
(
    # shellcheck disable=SC2086  # two fixed paths
    last="$(stat -c '%i %Y %s' $CERTS 2>/dev/null)"
    while sleep 60; do
        # shellcheck disable=SC2086
        current="$(stat -c '%i %Y %s' $CERTS 2>/dev/null)"
        [ "$current" = "$last" ] && continue
        if nginx -t -q 2>/dev/null && nginx -s reload; then
            echo "carborewind: HTTPS certificate changed, nginx reloaded"
            last="$current"
        fi
    done
) &
