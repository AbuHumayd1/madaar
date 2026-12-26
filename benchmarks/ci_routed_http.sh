#!/usr/bin/env bash
# Sourced by disposable capacity workflows only. No external listener or deployment.
start_routed_http() {
  if [[ "${GITHUB_ACTIONS:-}" != true ||
        "${GITHUB_REPOSITORY,,}" != abuhumayd1/madaar ||
        "${DJANGO_SETTINGS_MODULE:-}" != benchmarks.ci_capacity_settings ||
        "${DATABASE_URL:-}" != postgresql://madaar_capacity_ci:ci-only@127.0.0.1:5432/madaar_capacity_ci ]]; then
    echo "Refusing routed HTTP outside disposable CI" >&2
    return 1
  fi
  # Same measured two disjoint 2x8 worker pools. At 100 candidates the
  # prior steady median was 1.507 CPU cores on reads and 0.953 on writes.
  # Divert 20% of reads (~0.30 cores) to balance that 0.55-core gap.
  # Admission/start/submit bursts use both pools; no double-counted shared
  # upstream, retry, altered request mix, credentials or relaxed gate.
  echo "CI CPU count: $(nproc); 2+2 workers x 8 threads; read split 20:80; burst split 50:50; upstream keepalive=32"
  : >/tmp/madaar-http.log
  BENCHMARK_OBSERVABILITY_ENABLED=1 BENCHMARK_SQL_SAMPLE_RATE=0.1 gunicorn config.wsgi:application \
    --bind 127.0.0.1:8766 --workers 2 --threads 8 --keep-alive 15 --timeout 60 >>/tmp/madaar-http.log 2>&1 &
  lifecycle_server=$!
  BENCHMARK_OBSERVABILITY_ENABLED=1 BENCHMARK_SQL_SAMPLE_RATE=0.1 gunicorn config.wsgi:application \
    --bind 127.0.0.1:8767 --workers 2 --threads 8 --keep-alive 15 --timeout 60 >>/tmp/madaar-http.log 2>&1 &
  interactive_server=$!
  routed_dir=$(mktemp -d)
  cat >"$routed_dir/nginx.conf" <<'NGINX'
worker_processes 1;
daemon off;
pid nginx.pid;
error_log stderr warn;
events { worker_connections 8192; }
http {
    access_log off;
    client_body_temp_path client_body;
    proxy_temp_path proxy_temp;
    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
    proxy_set_header Connection "";
    proxy_request_buffering off;
    proxy_buffering off;
    proxy_read_timeout 60s;
    proxy_next_upstream off;
    upstream lifecycle {
        server 127.0.0.1:8766;
        keepalive 32;
        # Expire idle proxy connections before Gunicorn can close them.
        keepalive_timeout 2s;
    }
    upstream interactive {
        server 127.0.0.1:8767;
        keepalive 32;
        # Expire idle proxy connections before Gunicorn can close them.
        keepalive_timeout 2s;
    }
    # Stable incoming connection serials, not session cookies or identity
    # data, determine the split. Both names refer to the same existing,
    # disjoint upstream groups and preserve their keepalive configuration.
    split_clients "$connection" $quick_read_pool {
        20% lifecycle;
        * interactive;
    }
    split_clients "$connection" $quick_burst_pool {
        50% lifecycle;
        * interactive;
    }
    server {
        listen 127.0.0.1:8765;
        server_name 127.0.0.1;
        location = /api/v1/quick-exam/start/ { proxy_pass http://$quick_burst_pool; }
        location = /api/v1/quick-exam/verify/ { proxy_pass http://$quick_burst_pool; }
        location ~ ^/api/v1/quick-exam/attempt/[0-9]+/submit/$ { proxy_pass http://$quick_burst_pool; }
        location ~ ^/api/v1/quick-exam/attempt/[0-9]+/questions/[0-9]+/(answer|review)/$ { proxy_pass http://lifecycle; }
        location /api/v1/quick-exam/ { proxy_pass http://$quick_read_pool; }
        location / { proxy_pass http://interactive; }
    }
}
NGINX
  nginx -p "$routed_dir/" -c "$routed_dir/nginx.conf" >/tmp/madaar-nginx.log 2>&1 &
  proxy_server=$!
  # Wait for both upstreams, not merely the proxy listener.
  curl --fail --retry 20 --retry-connrefused --retry-delay 1 http://127.0.0.1:8766/healthz/
  curl --fail --retry 20 --retry-connrefused --retry-delay 1 http://127.0.0.1:8767/healthz/
}
stop_routed_http() {
  kill "${proxy_server:-}" "${lifecycle_server:-}" "${interactive_server:-}" 2>/dev/null || true
  # Emit only aggregate error classes; raw proxy logs can contain request details.
  python -c 'from collections import Counter; from pathlib import Path; p=Path("/tmp/madaar-nginx.log"); print("CI proxy error classes:", dict(Counter(line.split(" while ", 1)[0].split("] ", 1)[-1].split(": ", 1)[-1].split(",", 1)[0] for line in p.read_text().splitlines() if "upstream" in line and " while " in line))) if p.exists() else None'
  rm -rf "${routed_dir:-/nonexistent}" /tmp/madaar-nginx.log
}
