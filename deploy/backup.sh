#!/usr/bin/env bash
# Encrypt the custom archive before it touches persistent storage.
set -euo pipefail
umask 077
[[ $# == 3 ]] || { echo 'Usage: backup.sh output-dir approved-full-sha age-public-recipient' >&2; exit 2; }
out=$1 revision=$2 recipient=$3
[[ $revision =~ ^[0-9a-f]{40}$ && $recipient =~ ^age1[0-9a-z]+$ ]] || exit 2
[[ -n ${PGHOST:-} && -n ${PGDATABASE:-} && -n ${PGUSER:-} && -n ${PGPASSFILE:-} && -r $PGPASSFILE ]] ||
  { echo 'STOP: configure the private PostgreSQL connection first.' >&2; exit 2; }
source_type=${MADAAR_BACKUP_SOURCE:-neon}
[[ $PGDATABASE == madaar && $PGUSER == madaar_owner && ${PGSSLMODE:-} == verify-full ]] ||
  { echo 'STOP: use the dedicated Madaar database with verified TLS.' >&2; exit 2; }
case $source_type in
  neon) [[ $PGHOST == *.neon.tech && $PGHOST != *-pooler.* ]] || exit 2 ;;
  synthetic) [[ $PGHOST == 127.0.0.1 ]] || exit 2 ;;
  *) exit 2 ;;
esac
[[ ! -v PGPASSWORD && ! -v PGSERVICE && ! -v PGHOSTADDR && -r ${PGSSLROOTCERT:-/nonexistent} ]] ||
  { echo 'STOP: use a private passfile and verified CA bundle; no overrides.' >&2; exit 2; }
[[ $(stat -c %a "$PGPASSFILE") == 600 && $(stat -c %u "$PGPASSFILE") == "$(id -u)" ]] ||
  { echo 'STOP: the PostgreSQL passfile must be owner-only.' >&2; exit 2; }
export PGCONNECT_TIMEOUT=8
mkdir -p -m 700 -- "$out"
[[ $(stat -c %a "$out") == 700 && ! -L $out ]] || { echo 'STOP: backup directory must be private.' >&2; exit 2; }
dest=$(mktemp -d "$out/madaar-$(date -u +%Y%m%dT%H%M%SZ)-XXXXXX")
complete=0
trap 'if (( ! complete )); then rm -f -- "$dest/database.dump.age" "$dest/SHA256SUMS" "$dest/manifest.txt"; rmdir -- "$dest"; fi' EXIT
ver=$(psql --no-psqlrc -XAt -v ON_ERROR_STOP=1 -c 'SHOW server_version_num' 2>/dev/null) ||
  { echo 'STOP: could not establish the verified TLS database connection.' >&2; exit 1; }
[[ $ver =~ ^[0-9]+$ ]] || exit 1
if ! pg_dump --no-password --format=custom --no-owner --no-privileges 2>/dev/null | age -r "$recipient" -o "$dest/database.dump.age" ; then
  echo 'STOP: database export/encryption failed. No backup was retained.' >&2
  exit 1
fi
(
  cd "$dest"
  sha256sum database.dump.age > SHA256SUMS
  printf 'source=%s\ncreated_utc=%s\nrevision=%s\npostgresql_version_num=%s\nencrypted_bytes=%s\nrestore=not-yet-verified\n' \
    "$source_type" "$(date -u +%FT%TZ)" "$revision" "$ver" "$(stat -c %s database.dump.age)" > manifest.txt
)
complete=1
echo "Encrypted archive created. Run the isolated restore verifier before relying on it: $dest"
