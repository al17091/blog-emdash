#!/usr/bin/env sh
set -eu

DATA_DIR="${EMDASH_DATA_DIR:-/data}"
DB_ENGINE="${EMDASH_DB:-sqlite}"
STORAGE_ENGINE="${EMDASH_STORAGE:-local}"

case "$DB_ENGINE" in
  postgres|pg)
    ;;
  *)
    mkdir -p "$DATA_DIR"
    if [ ! -e "/app/data.db" ]; then
      ln -s "$DATA_DIR/data.db" "/app/data.db"
    fi
    ;;
esac

case "$STORAGE_ENGINE" in
  s3)
    ;;
  *)
    mkdir -p "$DATA_DIR/uploads"
    if [ ! -e "/app/uploads" ]; then
      ln -s "$DATA_DIR/uploads" "/app/uploads"
    fi
    ;;
esac

exec "$@"
