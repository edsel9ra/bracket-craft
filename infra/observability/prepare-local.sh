#!/bin/sh
set -eu
case "${APP_ENV:-development}" in
    development|dev|local) ;;
    *) echo 'Solo para un ensayo local' >&2; exit 2 ;;
esac
umask 077
root=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)
dir=${OBS_LOCAL_DIR:-"$root/.local-observability"}
mkdir -m 0700 "$dir"
mkdir -m 0733 "$dir/state"
for file in bearer receiver-token grafana-password; do
    openssl rand -hex 32 > "$dir/$file"
done
openssl req -x509 -newkey rsa:2048 -nodes -days 7 -subj /CN=receiver \
    -addext subjectAltName=DNS:receiver -keyout "$dir/receiver.key" -out "$dir/receiver.crt" 2>/dev/null
openssl rand -hex 32 > "$dir/sampler-password"
python3 -c 'import sys, urllib.parse; print("postgresql+asyncpg://bracket_observability_sampler:" + sys.stdin.read().strip() + "@db:5432/" + urllib.parse.quote(sys.argv[1], safe=""))' \
    "${POSTGRES_DB:-bracket_craft}" < "$dir/sampler-password" > "$dir/sampler-dsn"
python3 "$root/infra/observability/rules.py" --output "$dir/rules.json"
chmod 0644 "$dir/bearer" "$dir/receiver-token" "$dir/receiver.key" "$dir/receiver.crt" \
    "$dir/grafana-password" "$dir/sampler-dsn" "$dir/rules.json"
