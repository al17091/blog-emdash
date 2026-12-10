#!/usr/bin/env bash
set -euo pipefail

NS="${1:-blog-stg}"
WS="${2:-lab-infra-workspace-1}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
GEN_DIR="$ROOT_DIR/uploads/generated"
MANIFEST="$GEN_DIR/manifest.json"

if [[ ! -f "$MANIFEST" ]]; then
  echo "Error: $MANIFEST not found. Run 'node scripts/rasterize_media.mjs' first." >&2
  exit 1
fi

APP_POD="$(docker exec "$WS" kubectl get pods -n "$NS" -l app=blog-emdash -o jsonpath='{.items[0].metadata.name}')"
DB_POD="$(docker exec "$WS" kubectl get pods -n "$NS" -l cnpg.io/instanceRole=primary -o jsonpath='{.items[0].metadata.name}')"

if [[ -z "$APP_POD" || -z "$DB_POD" ]]; then
  echo "Error: Could not resolve app/db pod in namespace $NS" >&2
  exit 1
fi

echo "Syncing media to namespace=$NS app_pod=$APP_POD db_pod=$DB_POD"

# 1. Stream all generated files into persistent /data/uploads on PVC
tar -C "$GEN_DIR" -cf - --exclude='manifest.json' . \
  | docker exec -i "$WS" kubectl exec -i -n "$NS" "$APP_POD" -- tar -xf - -C /data/uploads

docker exec "$WS" kubectl exec -n "$NS" "$APP_POD" -- sh -c 'chmod 644 /data/uploads/thumb-* /data/uploads/diag-*'

# 2. Idempotently upsert all 41 records into PostgreSQL media table
python3 - "$MANIFEST" <<'PY' | docker exec -i "$WS" kubectl exec -i -n "$NS" "$DB_POD" -c postgres -- psql -v ON_ERROR_STOP=1 -U postgres -d app
import json, sys

manifest = json.load(open(sys.argv[1], encoding="utf-8"))
now = manifest["generatedAt"]

def sql_str(s):
    if s is None:
        return "NULL"
    return "'" + str(s).replace("'", "''") + "'"

print("BEGIN;")
for item in manifest["items"]:
    print(f"""INSERT INTO media (id, filename, mime_type, size, width, height, alt, storage_key, content_hash, status, created_at)
VALUES ({sql_str(item['id'])}, {sql_str(item['filename'])}, {sql_str(item['mimeType'])}, {int(item['size'])}, {int(item['width'])}, {int(item['height'])}, {sql_str(item['alt'])}, {sql_str(item['storageKey'])}, {sql_str(item['contentHash'])}, 'ready', {sql_str(now)})
ON CONFLICT (id) DO UPDATE SET
  filename = EXCLUDED.filename,
  mime_type = EXCLUDED.mime_type,
  size = EXCLUDED.size,
  width = EXCLUDED.width,
  height = EXCLUDED.height,
  alt = EXCLUDED.alt,
  storage_key = EXCLUDED.storage_key,
  content_hash = EXCLUDED.content_hash,
  status = 'ready';""")
print("COMMIT;")
PY

echo "Synced ${MANIFEST} items to $NS (/data/uploads + media table)."
