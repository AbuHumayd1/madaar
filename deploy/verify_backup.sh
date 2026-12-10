#!/usr/bin/env bash
set -euo pipefail
umask 077
[[ $# == 2 ]] || { echo 'Usage: verify_backup.sh backup-dir offline-private-key-path' >&2; exit 2; }
# Always create a fresh namespace, even when invoked from another container.
[[ $(id -u) != 0 ]] || { echo 'STOP: run the restore as the unprivileged backup owner.' >&2; exit 2; }
exec unshare --user --map-root-user --net bash -s -- "$(id -u)" "$(id -g)" "$@" <<'ISOLATED'
set -euo pipefail
owner_uid=$1 owner_gid=$2
shift 2
# Bring up only loopback in the fresh namespace; no physical interface or route.
python3 - <<'PYTHON'
import fcntl
import socket
import struct

with open("/proc/net/dev") as devices:
    assert {line.split(":", 1)[0].strip() for line in devices if ":" in line} == {"lo"}
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as handle:
    flags = struct.unpack("16sh22x", fcntl.ioctl(handle, 0x8913, struct.pack("16sh22x", b"lo", 0)))[1]
    fcntl.ioctl(handle, 0x8914, struct.pack("16sh22x", b"lo", flags | 1))
PYTHON
# Map the original UID back before running PostgreSQL (which rejects root).
exec unshare --user --map-user="$owner_uid" --map-group="$owner_gid" bash -s -- "$@" <<'RESTORE'
set -euo pipefail
umask 077
d=$(realpath "$1") key=$(realpath "$2")
(
  cd "$d"
  [[ $(wc -l < SHA256SUMS) == 1 && $(cat SHA256SUMS) =~ ^[0-9a-f]{64}\ \ database\.dump\.age$ ]]
  sha256sum --check --strict SHA256SUMS
)
unset PGHOST PGHOSTADDR PGPORT PGUSER PGPASSWORD PGSERVICE PGSERVICEFILE PGPASSFILE PGDATABASE PGOPTIONS PGSSLMODE PGSSLROOTCERT
tmp=$(mktemp -d /dev/shm/madaar-restore.XXXXXX)
trap 'pg_ctl -D "$tmp/db" -m immediate stop >/dev/null 2>&1 || true; rm -rf -- "$tmp"' EXIT
initdb --pgdata="$tmp/db" --auth=trust --username=madaar_restore --no-locale --encoding=UTF8 >/dev/null
pg_ctl -D "$tmp/db" -l "$tmp/server.log" -o "-h 127.0.0.1 -p 55460 -k ''" -w start >/dev/null
export PGHOST=127.0.0.1 PGPORT=55460 PGUSER=madaar_restore PGDATABASE=madaar_restore
createdb madaar_restore
if ! age -d -i "$key" "$d/database.dump.age" | pg_restore --single-transaction --exit-on-error --no-owner --no-privileges --dbname=madaar_restore >"$tmp/restore.out" 2>"$tmp/restore.err"; then
  echo 'STOP: decryption or isolated database restore failed.' >&2
  exit 1
fi
psql --no-psqlrc -At -v ON_ERROR_STOP=1 -c \
  "SELECT count(*) FROM django_migrations; SELECT count(*) FROM accounts_user; SELECT count(*) FROM attempts_attempt; SELECT count(*) FROM attempts_attemptgradingjob; SELECT count(*) FROM results_result;" > "$tmp/counts"
[[ $(wc -l < "$tmp/counts") == 5 && $(head -1 "$tmp/counts") -gt 0 ]]
printf 'archive_sha256=%s\nverified_utc=%s\nresult=isolated-restore-and-critical-table-queries-passed\n' \
  "$(cut -d' ' -f1 "$d/SHA256SUMS")" "$(date -u +%FT%TZ)" > "$d/restore-receipt.tmp"
mv -- "$d/restore-receipt.tmp" "$d/restore-receipt.txt"
echo 'PASS: encrypted archive restored without network, and critical tables were readable.'
RESTORE
ISOLATED
