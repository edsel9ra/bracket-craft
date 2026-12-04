#!/bin/sh
set -eu
case "$(printf '%s' "${APP_ENV:-}" | tr '[:upper:]' '[:lower:]')" in
    development|dev|local) ;;
    *) echo 'El overlay de observabilidad solo se puede ejecutar en desarrollo' >&2; exit 2 ;;
esac
if [ -f /run/local-observability/sampler-dsn ]; then
    OBSERVABILITY_DATABASE_URL=$(cat /run/local-observability/sampler-dsn)
    export OBSERVABILITY_DATABASE_URL
fi
exec "$@"
