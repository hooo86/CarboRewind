# Shared by the two HTTPS server blocks of carborewind.conf.template (server name and
# public name): TLS settings, agents' client certificates and the routes. Included as is
# (not a template): the proxy secret comes from $carborewind_proxy_secret.
http2 on;
server_tokens off;
ssl_protocols TLSv1.2 TLSv1.3;
ssl_prefer_server_ciphers off;
ssl_session_cache shared:SSL:10m;

# Agents present a client certificate signed by the CarboRewind CA; browsers do not.
ssl_client_certificate /pki/ca.crt;
ssl_verify_client optional;
ssl_verify_depth 1;

# X-Forwarded-For is always replaced, never appended to: the API trusts it for the audit
# trail and the login limits, and a client may send its own.
client_max_body_size 64m;
add_header Strict-Transport-Security "max-age=63072000; includeSubDomains" always;

# Agent protocol: forward the verified client certificate and the proxy secret.
location ^~ /api/agent/ {
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Client-Verify $ssl_client_verify;
    proxy_set_header X-Client-Cert $ssl_client_escaped_cert;
    proxy_set_header X-Proxy-Auth $carborewind_proxy_secret;
    proxy_read_timeout 300s;
    proxy_pass http://api:8000;
}

location = /api/auth/login {
    limit_req zone=login burst=5 nodelay;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Client-Verify "";
    proxy_set_header X-Client-Cert "";
    proxy_set_header X-Proxy-Auth "";
    proxy_pass http://api:8000;
}

# Everything else from browsers: never forward certificate headers or the secret.
location ~ ^/(api|healthz|readyz)(/|$) {
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Client-Verify "";
    proxy_set_header X-Client-Cert "";
    proxy_set_header X-Proxy-Auth "";
    proxy_pass http://api:8000;
}

# Prometheus: the API requires "Authorization: Bearer $CARBOREWIND_METRICS_TOKEN" for
# requests coming through this proxy (404 otherwise, or when no token is set).
location = /metrics {
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Client-Verify "";
    proxy_set_header X-Client-Cert "";
    proxy_set_header X-Proxy-Auth "";
    proxy_pass http://api:8000;
}

location / {
    proxy_set_header Host $host;
    proxy_pass http://frontend:8080;
}
