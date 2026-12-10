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

if [[ "$NS" == "blog" ]]; then
  BUCKET="emdash-media"
else
  BUCKET="emdash-media-stg"
fi

DB_POD="$(docker exec "$WS" kubectl get pods -n "$NS" -l cnpg.io/instanceRole=primary -o jsonpath='{.items[0].metadata.name}')"
if [[ -z "$DB_POD" ]]; then
  echo "Error: Could not resolve DB pod in namespace $NS" >&2
  exit 1
fi

echo "Syncing media to namespace=$NS bucket=s3://$BUCKET db_pod=$DB_POD"

# 1. Stream all generated files into MinIO bucket via aws-cli inside workspace container
tar -C "$GEN_DIR" -cf - --exclude='manifest.json' . \
  | docker exec -i "$WS" bash -c "
    set -euo pipefail
    export AWS_ACCESS_KEY_ID=\$(kubectl get secret -n minio minio-creds -o jsonpath='{.data.MINIO_ROOT_USER}' | base64 -d)
    export AWS_SECRET_ACCESS_KEY=\$(kubectl get secret -n minio minio-creds -o jsonpath='{.data.MINIO_ROOT_PASSWORD}' | base64 -d)
    export AWS_DEFAULT_REGION=us-east-1
    rm -rf /tmp/emdash-media-sync && mkdir -p /tmp/emdash-media-sync
    tar -xf - -C /tmp/emdash-media-sync
    kubectl port-forward -n minio svc/minio 19001:9000 >/tmp/pf-emdash-sync.log 2>&1 &
    PF_PID=\$!
    trap 'kill \$PF_PID 2>/dev/null || true; rm -rf /tmp/emdash-media-sync' EXIT
    sleep 2
    aws --endpoint-url http://127.0.0.1:19001 s3 cp /tmp/emdash-media-sync s3://$BUCKET/ --recursive >/dev/null
    echo \"MinIO s3://$BUCKET object count: \$(aws --endpoint-url http://127.0.0.1:19001 s3 ls s3://$BUCKET/ | wc -l)\"
  "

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

echo "Synced ${MANIFEST} items to $NS (s3://$BUCKET + media table)."
