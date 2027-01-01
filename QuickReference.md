# Quick Reference — Mautic MCP Server

> Committed project quickstart notes. Contains NO secrets. Never paste API
> keys, tokens, or passwords here; use `$API_KEY`/env vars.

## Durable Facts
| Item | Value |
|------|-------|
| MCP port | `MCP_SERVER_PORT` (e.g. `9585`) |
| Internal base URL | `MAUTIC_BASE_URL` (e.g. `http://mautic-web`) |
| Public URL | `MAUTIC_PUBLIC_URL` (e.g. `https://mautic.example.com`; defaults to `MAUTIC_BASE_URL`) |
| Auth scheme | Inbound `Authorization: Bearer <token>` forwarded to Mautic as OAuth2 Bearer; the client also forwards `Host` from `MAUTIC_PUBLIC_URL` |
| API quirks | Mautic 7.x serves legacy REST under `/api/...` and Symfony API Platform (JSON-LD) under `/api/v2/...`; API v2 requires a user-bound OAuth2 token (password grant), while client-credentials tokens only authenticate `/api/...` |
| Key API paths | `/api/contacts`, `/api/campaigns`, `/api/points/insights`, `/api/v2/projects`, `/api/v2/contactcategories`, `/api/v2/monitorings`, `/oauth/v2/token` |
| Smoke / audit commands | see below |

## Disposable Dev Stack (dind — §3M)
```bash
export DOCKER_HOST="${DOCKER_HOST:?point at the dind daemon}"
TASK_ID="<short-id>"
OWNER="<agent-name>"
NET="mcpdev-mautic-${TASK_ID}"
DB_CONTAINER="mcpdev-mautic-${TASK_ID}-db"
WEB_CONTAINER="mcpdev-mautic-${TASK_ID}-web"
MCP_CONTAINER="mcpdev-mautic-${TASK_ID}-mcp"
MCP_PORT="9585"
# Backend image/compose source: official Mautic release image
#   mautic/mautic:7.2.4-apache (Digest sha256:b163d05f9e87abff2696a948d23197699acaac0593a1a5cd9ca02ca872a2cb99)
#   + mariadb:11 (Digest sha256:2b25eed044d8a905fc485627cd479a424b44561ae5f5a39b63cc3e89edbb20d8)
# Use Mautic 7.x, not 5.x: the repo's /api/v2/* and /api/points/insights tools need Mautic 7.
# Agent shells may deny /tmp writes; set SB to a writable per-task dir outside the repo if needed.
export SB="${MCPDEV_SANDBOX_DIR:-/tmp/mcpdev/${TASK_ID}}"
# export MCPDEV_SANDBOX_DIR="/repos/.mcpdev/${TASK_ID}"   # fallback outside repo
mkdir -p "$SB" && chmod 700 "$SB"
umask 077
DB_PASSWORD="$(openssl rand -hex 16)"
ADMIN_EMAIL="admin@mcpaudit.local"
ADMIN_PASSWORD="$(openssl rand -hex 12)"
cat > "$SB/sandbox.env" <<EOF
export DOCKER_HOST=tcp://paperclip-docker:2375
export TASK_ID=${TASK_ID}
export OWNER=${OWNER}
export NET=${NET}
export DB_CONTAINER=${DB_CONTAINER}
export WEB_CONTAINER=${WEB_CONTAINER}
export MCP_CONTAINER=${MCP_CONTAINER}
export MCP_PORT=${MCP_PORT}
export DB_PASSWORD=${DB_PASSWORD}
export ADMIN_EMAIL=${ADMIN_EMAIL}
export ADMIN_PASSWORD=${ADMIN_PASSWORD}
export MAUTIC_BASE_URL=http://${WEB_CONTAINER}
export MAUTIC_PUBLIC_URL=http://mautic-public.local
EOF
chmod 600 "$SB/sandbox.env"
source "$SB/sandbox.env"

docker network create --label "mcpdev.task=${TASK_ID}" --label "mcpdev.owner=${OWNER}" "$NET"
docker volume create --label "mcpdev.task=${TASK_ID}" --label "mcpdev.owner=${OWNER}" "mcpdev-mautic-${TASK_ID}-db"
docker run -d --name "$DB_CONTAINER" --network "$NET" \
  --label "mcpdev.task=${TASK_ID}" --label "mcpdev.owner=${OWNER}" \
  -e MARIADB_ROOT_PASSWORD="$DB_PASSWORD" -e MARIADB_DATABASE=mautic \
  -e MARIADB_USER=mautic -e MARIADB_PASSWORD="$DB_PASSWORD" \
  -v "mcpdev-mautic-${TASK_ID}-db:/var/lib/mysql" mariadb:11
for i in $(seq 1 30); do
  docker exec "$DB_CONTAINER" mariadb-admin ping -uroot -p"$DB_PASSWORD" --silent >/dev/null 2>&1 && break
  sleep 1
done
docker run -d --name "$WEB_CONTAINER" --network "$NET" \
  --label "mcpdev.task=${TASK_ID}" --label "mcpdev.owner=${OWNER}" \
  -e MAUTIC_DB_HOST="$DB_CONTAINER" -e MAUTIC_DB_PORT=3306 \
  -e MAUTIC_DB_USER=mautic -e MAUTIC_DB_PASSWORD="$DB_PASSWORD" \
  -e MAUTIC_DB_NAME=mautic -e DOCKER_MAUTIC_ROLE=mautic_web \
  mautic/mautic:7.2.4-apache
sleep 4

# Install Mautic (fresh DB) and create the admin user
docker exec "$WEB_CONTAINER" su -s /bin/bash www-data -c \
  "php /var/www/html/bin/console mautic:install --force --no-interaction \
   --db_driver=pdo_mysql --db_host=${DB_CONTAINER} --db_port=3306 --db_name=mautic \
   --db_user=mautic --db_password='${DB_PASSWORD}' \
   --admin_firstname=Dev --admin_lastname=Admin --admin_username=devadmin \
   --admin_email='${ADMIN_EMAIL}' --admin_password='${ADMIN_PASSWORD}' '${MAUTIC_BASE_URL}'"

# Enable the API and Basic auth in the disposable container config
docker exec "$WEB_CONTAINER" sh -c "php -r '\$f=\"/var/www/html/config/local.php\"; \$s=file_get_contents(\$f); \$s=preg_replace(\"/\\\\);\\s*\$/\", \"\\t\\x27api_enabled\\x27 => true,\\n\\t\\x27api_enable_basic_auth\\x27 => true,\\n);\\n\", \$s); file_put_contents(\$f,\$s);'"
docker exec "$WEB_CONTAINER" su -s /bin/bash www-data -c 'rm -rf /var/www/html/var/cache/prod'

# Create an OAuth2 client with password + client_credentials grants.
# client_id is "<db_id>_<random_id>"; allowed_grant_types is a serialized PHP array.
CID="$(openssl rand -hex 16)"
CSEC="$(openssl rand -hex 16)"
docker exec "$DB_CONTAINER" mariadb -umautic -p"$DB_PASSWORD" mautic -e \
  "INSERT INTO oauth2_clients (role_id,name,random_id,secret,redirect_uris,allowed_grant_types) \
   VALUES (1,'mcpdev-${TASK_ID}','${CID}','${CSEC}','a:0:{}','a:2:{i:0;s:18:\"client_credentials\";i:1;s:8:\"password\";}');"
CID_PUBLIC="1_${CID}"

# Mint a user-bound OAuth2 token (needed for /api/v2/*)
PTOKEN_JSON="$(docker run --rm --network "$NET" curlimages/curl:8.11.0 -sS \
  -X POST "http://${WEB_CONTAINER}/oauth/v2/token" -H "Host: mautic-public.local" \
  -H 'Content-Type: application/x-www-form-urlencoded' \
  --data-urlencode "grant_type=password" --data-urlencode "client_id=${CID_PUBLIC}" \
  --data-urlencode "client_secret=${CSEC}" --data-urlencode "username=${ADMIN_EMAIL}" \
  --data-urlencode "password=${ADMIN_PASSWORD}")"
export API_KEY="$(printf '%s' "$PTOKEN_JSON" | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')"
cat >> "$SB/sandbox.env" <<EOF2
export CID=${CID}
export CSEC=${CSEC}
export CID_PUBLIC=${CID_PUBLIC}
export API_KEY=${API_KEY}
export MAUTIC_OAUTH_CLIENT_ID=${CID_PUBLIC}
export MAUTIC_OAUTH_CLIENT_SECRET=${CSEC}
export AUDIT_OAUTH_CLIENT_ID=${CID_PUBLIC}
export AUDIT_OAUTH_CLIENT_SECRET=${CSEC}
EOF2
# Verify (Host header must match MAUTIC_PUBLIC_HOST for trusted-host checks)
docker run --rm --network "$NET" curlimages/curl:8.11.0 -sS \
  "http://${WEB_CONTAINER}/api/users/self" \
  -H "Host: mautic-public.local" -H "Authorization: Bearer $API_KEY"
```

## Build & Run MCP Server (task network)
```bash
docker build --label "mcpdev.task=${TASK_ID}" -t mautic-mcp .
docker rm -f "$MCP_CONTAINER" 2>/dev/null
docker run -d --name "$MCP_CONTAINER" --network "$NET" \
  --label "mcpdev.task=${TASK_ID}" \
  -e MAUTIC_BASE_URL="http://${WEB_CONTAINER}" \
  -e MAUTIC_PUBLIC_URL="http://mautic-public.local" \
  -e MCP_SERVER_PORT=9585 \
  mautic-mcp
sleep 3
```

## Run Tests and Semantic Audit
```bash
docker exec "$MCP_CONTAINER" \
  env API_KEY="$API_KEY" MCP_URL="http://${MCP_CONTAINER}:9585/mcp" \
  python -m src.test_runner
docker exec "$MCP_CONTAINER" \
  env API_KEY="$API_KEY" MCP_URL="http://${MCP_CONTAINER}:9585/mcp" \
  MAUTIC_BASE_URL="http://${WEB_CONTAINER}" MAUTIC_PUBLIC_URL="http://mautic-public.local" \
  AUDIT_OAUTH_CLIENT_ID="$CID_PUBLIC" AUDIT_OAUTH_CLIENT_SECRET="$CSEC" \
  python -m src.audit.runner --all \
  --report /tmp/mautic-audit.md --json /tmp/mautic-audit.json
docker exec "$MCP_CONTAINER" python -m src.audit.selftest

# Optional PUBLIC_URL fallback check: recreate the MCP container without
# MAUTIC_PUBLIC_URL and run the audit URL domain against the configured base.
```

## Teardown
```bash
docker ps -aq --filter "label=mcpdev.task=${TASK_ID}" | xargs -r docker rm -f
docker network rm "$NET" 2>/dev/null || true
docker volume ls -q --filter "label=mcpdev.task=${TASK_ID}" | xargs -r docker volume rm 2>/dev/null || true
docker images -q --filter "label=mcpdev.task=${TASK_ID}" | xargs -r docker rmi 2>/dev/null || true
rm -f "$SB/sandbox.env"
```

## Files
- `src/main.py` — Tool definitions, Pydantic input models, MCP entrypoint
- `src/client.py` — Mautic API client, projection, ISO dates, public URL rewriting
- `src/test_runner.py` — Smoke test harness
- `src/audit/` — Semantic audit suite (`python -m src.audit.runner`)
