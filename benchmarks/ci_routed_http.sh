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
  # Keep four total workers/32 threads, but let two workers serve either
  # route class. Each class retains a dedicated worker even during overlap.
  # Compare against the previous fixed 2+2 split with untouched HTTP gates.
  echo "CI CPU count: $(nproc); lifecycle=1 worker x 8 threads; interactive=1 worker x 8 threads; shared=2 workers x 8 threads"
  : >/tmp/madaar-http.log
  BENCHMARK_OBSERVABILITY_ENABLED=1 BENCHMARK_SQL_SAMPLE_RATE=0.1 gunicorn config.wsgi:application \
    --bind 127.0.0.1:8766 --workers 1 --threads 8 --timeout 60 >>/tmp/madaar-http.log 2>&1 &
  lifecycle_server=$!
  BENCHMARK_OBSERVABILITY_ENABLED=1 BENCHMARK_SQL_SAMPLE_RATE=0.1 gunicorn config.wsgi:application \
    --bind 127.0.0.1:8767 --workers 1 --threads 8 --timeout 60 >>/tmp/madaar-http.log 2>&1 &
  interactive_server=$!
  BENCHMARK_OBSERVABILITY_ENABLED=1 BENCHMARK_SQL_SAMPLE_RATE=0.1 gunicorn config.wsgi:application \
    --bind 127.0.0.1:8768 --workers 2 --threads 8 --timeout 60 >>/tmp/madaar-http.log 2>&1 &
  shared_server=$!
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
    proxy_set_header Connection close;
    proxy_request_buffering off;
    proxy_buffering off;
    proxy_read_timeout 60s;
    proxy_next_upstream off;
    # Weighted active-connection routing reflects process capacity within
    # each route class; shared workers accept both classes without retries.
    upstream lifecycle {
        least_conn;
        server 127.0.0.1:8766;
        server 127.0.0.1:8768 weight=2;
    }
    upstream interactive {
        least_conn;
        server 127.0.0.1:8767;
        server 127.0.0.1:8768 weight=2;
    }
    server {
        listen 127.0.0.1:8765;
        server_name 127.0.0.1;
        location = /api/v1/quick-exam/start/ { proxy_pass http://lifecycle; }
        location = /api/v1/quick-exam/verify/ { proxy_pass http://lifecycle; }
        location ~ ^/api/v1/quick-exam/attempt/[0-9]+/submit/$ { proxy_pass http://lifecycle; }
        location / { proxy_pass http://interactive; }
    }
}
NGINX
  nginx -p "$routed_dir/" -c "$routed_dir/nginx.conf" >/tmp/madaar-nginx.log 2>&1 &
  proxy_server=$!
  # Wait for all upstreams, not merely the proxy listener.
  curl --fail --retry 20 --retry-connrefused --retry-delay 1 http://127.0.0.1:8766/healthz/
  curl --fail --retry 20 --retry-connrefused --retry-delay 1 http://127.0.0.1:8767/healthz/
  curl --fail --retry 20 --retry-connrefused --retry-delay 1 http://127.0.0.1:8768/healthz/
}
stop_routed_http() {
  kill "${proxy_server:-}" "${lifecycle_server:-}" "${interactive_server:-}" "${shared_server:-}" 2>/dev/null || true
  # Emit only aggregate error classes; raw proxy logs can contain request details.
  python -c 'from collections import Counter; from pathlib import Path; p=Path("/tmp/madaar-nginx.log"); print("CI proxy error classes:", dict(Counter(line.split(" while ", 1)[0].split("] ", 1)[-1].split(": ", 1)[-1].split(",", 1)[0] for line in p.read_text().splitlines() if "upstream" in line and " while " in line))) if p.exists() else None'
  rm -rf "${routed_dir:-/nonexistent}" /tmp/madaar-nginx.log
}
