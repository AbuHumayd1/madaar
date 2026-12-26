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
  # Keep the measured 2+2 process/connection budget. During the sustained
  # exam workload both lifecycle workers previously sat idle while the
  # interactive workers saturated. Route answer and review writes to the
  # existing lifecycle pool, leaving candidate read paths in the other pool.
  # No duplicated shared upstream, retries, altered request mix or gates.
  echo "CI CPU count: $(nproc); lifecycle-and-writes=2 workers x 8 threads; reads=2 workers x 8 threads; upstream keepalive=32"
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
    server {
        listen 127.0.0.1:8765;
        server_name 127.0.0.1;
        location = /api/v1/quick-exam/start/ { proxy_pass http://lifecycle; }
        location = /api/v1/quick-exam/verify/ { proxy_pass http://lifecycle; }
        location ~ ^/api/v1/quick-exam/attempt/[0-9]+/submit/$ { proxy_pass http://lifecycle; }
        location ~ ^/api/v1/quick-exam/attempt/[0-9]+/questions/[0-9]+/(answer|review)/$ { proxy_pass http://lifecycle; }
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
