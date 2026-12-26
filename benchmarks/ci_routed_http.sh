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
  # Each phase can use all four CPU cores while reserving a separate read/write
  # pool during start and submission waves. 64 HTTP threads remain below the
  # unmodified PostgreSQL 100-connection limit with the grading/monitor clients.
  echo "CI CPU count: $(nproc); lifecycle=4 workers x 8 threads; interactive=4 workers x 8 threads"
  : >/tmp/madaar-http.log
  BENCHMARK_OBSERVABILITY_ENABLED=1 BENCHMARK_SQL_SAMPLE_RATE=0.1 gunicorn config.wsgi:application \
    --bind 127.0.0.1:8766 --workers 4 --threads 8 --timeout 60 >>/tmp/madaar-http.log 2>&1 &
  lifecycle_server=$!
  BENCHMARK_OBSERVABILITY_ENABLED=1 BENCHMARK_SQL_SAMPLE_RATE=0.1 gunicorn config.wsgi:application \
    --bind 127.0.0.1:8767 --workers 4 --threads 8 --timeout 60 >>/tmp/madaar-http.log 2>&1 &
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
    upstream lifecycle { server 127.0.0.1:8766; keepalive 32; }
    upstream interactive { server 127.0.0.1:8767; keepalive 64; }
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
  # Wait for both upstreams, not merely the proxy listener.
  curl --fail --retry 20 --retry-connrefused --retry-delay 1 http://127.0.0.1:8766/healthz/
  curl --fail --retry 20 --retry-connrefused --retry-delay 1 http://127.0.0.1:8767/healthz/
}
stop_routed_http() {
  kill "${proxy_server:-}" "${lifecycle_server:-}" "${interactive_server:-}" 2>/dev/null || true
  rm -rf "${routed_dir:-/nonexistent}" /tmp/madaar-nginx.log
}
