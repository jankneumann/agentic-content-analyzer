#!/usr/bin/env bash
set -euo pipefail
umask 077

RUNTIME_DIR="${GX10_RUNTIME_DIR:-/run/aca/gx10}"
RUNTIME_PATH="${GX10_BAO_RUNTIME_PATH:-secret/newsletter/gx10/runtime}"
OPERATOR_PATH="${GX10_BAO_OPERATOR_PATH:-secret/newsletter/gx10/operator}"
PROXY_PATH="${GX10_BAO_PROXY_PATH:-secret/newsletter/gx10/proxy}"
PROVIDERS_PATH="${GX10_BAO_PROVIDERS_PATH:-secret/newsletter/gx10/providers}"
BAO_ADDR="${GX10_BAO_ADDR:-http://10.89.0.250:8200/v1}"
BAO_TOKEN_FILE="${GX10_BAO_TOKEN_FILE:-$RUNTIME_DIR/openbao-token}"

[[ -s "$BAO_TOKEN_FILE" ]] || { echo "gx10 OpenBao token is unavailable" >&2; exit 1; }
# The application refuses a Langfuse public URL whose host is localhost, .local
# or .internal, so there is no safe default: the operator sets the origin in
# /etc/aca/gx10-public.env and the same rule is enforced here, at render time.
PUBLIC_ORIGIN="${GX10_PUBLIC_ORIGIN:-${GX10_PUBLIC_LANGFUSE_URL:+${GX10_PUBLIC_LANGFUSE_URL%/langfuse}}}"
[[ -n "$PUBLIC_ORIGIN" ]] || { echo "gx10 public origin is unset: set GX10_PUBLIC_ORIGIN in /etc/aca/gx10-public.env to the https origin operators will browse" >&2; exit 1; }
PUBLIC_LANGFUSE_URL="${GX10_PUBLIC_LANGFUSE_URL:-$PUBLIC_ORIGIN/langfuse}"
[[ "$PUBLIC_ORIGIN" =~ ^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?$ ]] || { echo "gx10 public origin is invalid" >&2; exit 1; }
origin_host="${PUBLIC_ORIGIN#https://}"; origin_host="${origin_host%%:*}"; origin_host="${origin_host,,}"
case "$origin_host" in
  localhost|*.localhost|*.local|*.internal)
    echo "gx10 public origin host '$origin_host' is internal; the application rejects localhost, .local and .internal" >&2; exit 1 ;;
esac
[[ "$PUBLIC_LANGFUSE_URL" == "$PUBLIC_ORIGIN/langfuse" ]] || { echo "gx10 public Langfuse URL must be the public origin plus /langfuse" >&2; exit 1; }
# Optional, from the same file. The app refuses to start with a value outside this
# range, so refuse it here, where the message names the setting.
ORIGINALS_PER_DAY="${NEWS_ORIGINALS_PER_DAY:-}"
[[ "$ORIGINALS_PER_DAY" =~ ^(|[0-9]|[1-9][0-9]|[1-4][0-9][0-9]|500)$ ]] || {
  echo "NEWS_ORIGINALS_PER_DAY must be a whole number from 0 to 500: correct it in /etc/aca/gx10-public.env" >&2; exit 1; }
# Squid bind-mounts the proxy directory itself and runs as the image user 13,
# so that one directory is root:13 0710; everything else stays 0700 root.
if [[ "$(id -u)" == 0 ]]; then PROXY_DIR_OWNER=(-o 0 -g 13); PROXY_DIR_MODE=0710; else PROXY_DIR_OWNER=(); PROXY_DIR_MODE=0700; fi
install -d -m 0700 "$RUNTIME_DIR" "$RUNTIME_DIR/redis" "$RUNTIME_DIR/falkordb"
install -d "${PROXY_DIR_OWNER[@]}" -m "$PROXY_DIR_MODE" "$RUNTIME_DIR/proxy"
CURL_CONFIG="$(mktemp "$RUNTIME_DIR/bao-curl.XXXXXX")"
printf 'header = "X-Vault-Token: %s"\n' "$(<"$BAO_TOKEN_FILE")" >"$CURL_CONFIG"
chmod 0600 "$CURL_CONFIG"

declare -a TEMPS=()
new_env() { local name="$1"; local path; path="$(mktemp "$RUNTIME_DIR/$name.XXXXXX")"; TEMPS+=("$path"); printf '%s' "$path"; }
COMMON_TMP="$(new_env common.env)"; API_TMP="$(new_env api.env)"; WORKER_TMP="$(new_env worker.env)"
SCHEDULER_TMP="$(new_env scheduler.env)"; MAINTENANCE_TMP="$(new_env maintenance.env)"
PROXY_TMP="$(new_env proxy.env)"; APP_POSTGRES_TMP="$(new_env app-postgres.env)"
LANGFUSE_POSTGRES_TMP="$(new_env langfuse-postgres.env)"; REDIS_TMP="$(new_env redis.env)"
FALKORDB_TMP="$(new_env falkordb.env)"; CLICKHOUSE_TMP="$(new_env clickhouse.env)"
MINIO_TMP="$(new_env minio.env)"; LANGFUSE_TMP="$(new_env langfuse.env)"; CADDY_TMP="$(new_env caddy.env)"
HOST_TMP="$(new_env host-maintenance.env)"; ALERT_TMP="$(new_env alert.env)"
PASSWD_TMP="$(mktemp "$RUNTIME_DIR/proxy/squid.passwd.XXXXXX")"; TEMPS+=("$PASSWD_TMP")
REDIS_ACL_TMP="$(mktemp "$RUNTIME_DIR/redis/users.acl.XXXXXX")"; TEMPS+=("$REDIS_ACL_TMP")
FALKORDB_ACL_TMP="$(mktemp "$RUNTIME_DIR/falkordb/users.acl.XXXXXX")"; TEMPS+=("$FALKORDB_ACL_TMP")
cleanup() { rm -f -- "$CURL_CONFIG" "${TEMPS[@]}"; }
trap cleanup EXIT

kv_endpoint() { printf '%s/%s' "${BAO_ADDR%/}" "${1/secret\//secret/data/}"; }
fetch() {
  local path="$1" field="$2" value
  value="$(curl --silent --show-error --fail --config "$CURL_CONFIG" "$(kv_endpoint "$path")" | jq -er --arg field "$field" '.data.data[$field]')"
  [[ -n "$value" && "$value" != *$'\n'* && "$value" != *$'\r'* ]] || { echo "gx10 secret field is missing or unsafe: $field" >&2; exit 1; }
  printf '%s' "$value"
}
emit() { printf '%s=%s\n' "$2" "$(fetch "$3" "$4")" >>"$1"; }

emit "$COMMON_TMP" GX10_APP_DATABASE_URL "$RUNTIME_PATH" database_url
emit "$COMMON_TMP" GX10_APP_SECRET_KEY "$RUNTIME_PATH" app_secret_key
emit "$COMMON_TMP" GX10_CONFIGURED_SOURCE_KEY_SECRET "$RUNTIME_PATH" configured_source_key_secret
emit "$COMMON_TMP" GX10_OPERATION_CURSOR_SIGNING_KEY "$RUNTIME_PATH" operation_cursor_signing_key
emit "$COMMON_TMP" GX10_LANGFUSE_PUBLIC_KEY "$RUNTIME_PATH" langfuse_public_key
emit "$COMMON_TMP" GX10_LANGFUSE_SECRET_KEY "$RUNTIME_PATH" langfuse_secret_key
emit "$COMMON_TMP" GX10_FALKORDB_PASSWORD "$RUNTIME_PATH" falkordb_password
emit "$COMMON_TMP" GX10_RELEASE_REVISION "$RUNTIME_PATH" release_revision
emit "$COMMON_TMP" GX10_AUTHORITY_FINGERPRINT "$RUNTIME_PATH" authority_fingerprint
printf 'GX10_PUBLIC_ORIGIN=%s\nGX10_PUBLIC_LANGFUSE_URL=%s\n' "$PUBLIC_ORIGIN" "$PUBLIC_LANGFUSE_URL" >>"$COMMON_TMP"
emit "$API_TMP" GX10_ADMIN_API_KEY "$RUNTIME_PATH" admin_api_key
emit "$API_TMP" GX10_OPERATOR_API_KEY "$OPERATOR_PATH" operator_api_key

# Third-party provider keys rotate on the provider's schedule, not ours, so they
# live on their own path. Only the API (chat) and the worker (every operation)
# call providers; the scheduler and maintenance roles never receive them. Every
# field is optional except that at least one LLM key must exist, and an unknown
# field is refused so a misspelt or legacy name (google_api_key) fails loudly.
declare -A PROVIDER_ENV=(
  [anthropic_api_key]=ANTHROPIC_API_KEY [openai_api_key]=OPENAI_API_KEY [gemini_api_key]=GEMINI_API_KEY
  [youtube_api_key]=YOUTUBE_API_KEY [tavily_api_key]=TAVILY_API_KEY [perplexity_api_key]=PERPLEXITY_API_KEY
  [xai_api_key]=XAI_API_KEY [semantic_scholar_api_key]=SEMANTIC_SCHOLAR_API_KEY
  [elevenlabs_api_key]=ELEVENLABS_API_KEY [voyage_api_key]=VOYAGE_API_KEY
  [cohere_api_key]=COHERE_API_KEY [jina_api_key]=JINA_API_KEY [typesafe_api_key]=TYPESAFE_API_KEY
  [cloudflare_api_token]=CLOUDFLARE_API_TOKEN [cloudflare_account_id]=CLOUDFLARE_ACCOUNT_ID
)
PROVIDERS="$(curl --silent --show-error --fail --config "$CURL_CONFIG" "$(kv_endpoint "$PROVIDERS_PATH")" | jq -ec '.data.data | objects')" || {
  echo "gx10 provider credentials are unavailable at $PROVIDERS_PATH: write at least one LLM key there (docs/GX10_HANDOFF.md)" >&2; exit 1; }
while IFS= read -r field; do
  [[ -n "${PROVIDER_ENV[$field]+set}" ]] || { echo "gx10 provider field is not recognised: $field" >&2; exit 1; }
done < <(jq -r 'keys[]' <<<"$PROVIDERS")
llm_keys=0
for field in "${!PROVIDER_ENV[@]}"; do
  value="$(jq -er --arg field "$field" '.[$field] // "" | strings' <<<"$PROVIDERS")" || { echo "gx10 provider field is not a string: $field" >&2; exit 1; }
  [[ -n "$value" ]] || continue
  [[ "$value" != *$'\n'* && "$value" != *$'\r'* ]] || { echo "gx10 provider field is unsafe: $field" >&2; exit 1; }
  case "$field" in anthropic_api_key|openai_api_key|gemini_api_key) llm_keys=$((llm_keys + 1)) ;; esac
  printf '%s=%s\n' "${PROVIDER_ENV[$field]}" "$value" | tee -a "$API_TMP" >>"$WORKER_TMP"
done
((llm_keys > 0)) || { echo "gx10 provider credentials hold no LLM key: set anthropic_api_key, openai_api_key, or gemini_api_key at $PROVIDERS_PATH" >&2; exit 1; }

# Optional groups: a missing path renders nothing (with a warning), any other
# read failure stops the render, and an unknown field is refused as above.
INGESTION_PATH="${GX10_BAO_INGESTION_PATH:-secret/newsletter/gx10/ingestion}"
ALERTS_PATH="${GX10_BAO_ALERTS_PATH:-secret/newsletter/gx10/alerts}"
OPTIONAL_BODY="$(mktemp "$RUNTIME_DIR/bao-optional.XXXXXX")"; TEMPS+=("$OPTIONAL_BODY")
fetch_optional() {
  local path="$1" body="$OPTIONAL_BODY" status
  status="$(curl --silent --show-error --config "$CURL_CONFIG" -o "$body" -w '%{http_code}' "$(kv_endpoint "$path")")" || {
    echo "gx10 OpenBao is unreachable reading $path" >&2; exit 1; }
  case "$status" in
    200) jq -ec '.data.data | objects' "$body" || { echo "gx10 secret at $path is not an object" >&2; exit 1; } ;;
    404) printf '{}' ;;
    *) echo "gx10 reading $path failed with HTTP $status" >&2; exit 1 ;;
  esac
}
optional_field() { jq -er --arg field "$2" '.[$field] // "" | strings' <<<"$1" || { echo "gx10 field is not a string: $2" >&2; exit 1; }; }

# Credential-gated ingestion sources run only in the worker. The token file
# points into the writable /tmp tmpfs: the root filesystem is read-only, and
# the token in the environment rehydrates it on every start.
INGESTION="$(fetch_optional "$INGESTION_PATH")"
declare -A INGESTION_ENV=(
  [gmail_oauth_token_json]=GMAIL_OAUTH_TOKEN_JSON [substack_session_cookie]=SUBSTACK_SESSION_COOKIE
  [readwise_api_key]=READWISE_API_KEY
)
while IFS= read -r field; do
  [[ -n "${INGESTION_ENV[$field]+set}" ]] || { echo "gx10 ingestion field is not recognised: $field" >&2; exit 1; }
done < <(jq -r 'keys[]' <<<"$INGESTION")
for field in "${!INGESTION_ENV[@]}"; do
  value="$(optional_field "$INGESTION" "$field")"
  [[ -n "$value" ]] || continue
  if [[ "$field" == gmail_oauth_token_json ]]; then
    # Compact one-line JSON; it must be an authorized-user token with a refresh token.
    value="$(jq -ec 'select(type == "object" and (.refresh_token | type) == "string")' <<<"$value")" || {
      echo "gx10 gmail_oauth_token_json is not a token.json with a refresh_token" >&2; exit 1; }
  fi
  [[ "$value" != *$'\n'* && "$value" != *$'\r'* && "$value" != *'$'* ]] || { echo "gx10 ingestion field is unsafe: $field" >&2; exit 1; }
  printf '%s=%s\n' "${INGESTION_ENV[$field]}" "$value" >>"$WORKER_TMP"
done
printf 'GMAIL_TOKEN_FILE=/tmp/gmail-token.json\n' >>"$WORKER_TMP"
[[ -n "$(optional_field "$INGESTION" gmail_oauth_token_json)" ]] || echo "gx10 warning: no gmail_oauth_token_json at $INGESTION_PATH; Gmail ingestion will fail" >&2

# Alerts go to a person through ntfy, from every app role (any of them can hold
# the delivery lease). The containers have no direct egress, so the sink uses
# Squid; the alert carries a diagnostic link to the public origin.
ALERTS="$(fetch_optional "$ALERTS_PATH")"
while IFS= read -r field; do
  [[ "$field" == ntfy_url ]] || { echo "gx10 alerts field is not recognised: $field" >&2; exit 1; }
done < <(jq -r 'keys[]' <<<"$ALERTS")
NTFY_URL="$(optional_field "$ALERTS" ntfy_url)"
if [[ -n "$NTFY_URL" ]]; then
  [[ "$NTFY_URL" =~ ^https://([A-Za-z0-9.-]+)(:[0-9]{1,5})?/[A-Za-z0-9_-]{16,64}$ ]] || {
    echo "gx10 ntfy_url must be https://<host>/<topic of 16-64 [A-Za-z0-9_-]>" >&2; exit 1; }
  NTFY_HOST="${BASH_REMATCH[1],,}"
  printf 'WORKFLOW_ALERT_SINK=webhook\nWORKFLOW_ALERT_WEBHOOK_FORMAT=ntfy\nWORKFLOW_ALERT_WEBHOOK_ENDPOINT=%s\nWORKFLOW_ALERT_ALLOWED_HOSTS=%s\nWORKFLOW_ALERT_DIAGNOSTIC_ORIGIN=%s\n' \
    "$NTFY_URL" "$NTFY_HOST" "$PUBLIC_ORIGIN" >>"$COMMON_TMP"
  # Host units (maintenance alerts) post directly; the host has egress.
  printf 'GX10_NTFY_URL=%s\n' "$NTFY_URL" >"$ALERT_TMP"
else
  echo "gx10 warning: no ntfy_url at $ALERTS_PATH; workflow and maintenance alerts reach no one" >&2
  : >"$ALERT_TMP"
fi
# Host units must still find the URL after a reboot, when /run is empty and this
# renderer may never run: keep a persistent copy beside the other host config
# (only where that directory is ours to write, so unprivileged test runs skip it).
ALERT_PERSIST_FILE="${GX10_ALERT_PERSIST_FILE:-/etc/aca/gx10/alert.env}"
if [[ -w "$(dirname "$ALERT_PERSIST_FILE")" ]]; then
  install -m 0600 "$ALERT_TMP" "$ALERT_PERSIST_FILE.new"; mv -f "$ALERT_PERSIST_FILE.new" "$ALERT_PERSIST_FILE"
fi

[[ -z "$ORIGINALS_PER_DAY" ]] || printf 'NEWS_ORIGINALS_PER_DAY=%s\n' "$ORIGINALS_PER_DAY" >>"$WORKER_TMP"

OPERATOR_GENERATION="$(fetch "$OPERATOR_PATH" rotation_generation)"; PROXY_GENERATION="$(fetch "$PROXY_PATH" rotation_generation)"
for generation in "$OPERATOR_GENERATION" "$PROXY_GENERATION"; do [[ "$generation" =~ ^[1-9][0-9]*$ ]] || { echo "gx10 rotation generation invalid" >&2; exit 1; }; done
printf 'GX10_OPERATOR_ROTATION_GENERATION=%s\nGX10_PROCESS_ROLE=api\nOTEL_SERVICE_NAME=aca-gx10-api\nTELEMETRY_SERVICE_INSTANCE_ID=aca-gx10-api\n' "$OPERATOR_GENERATION" >>"$API_TMP"
printf 'GX10_PROCESS_ROLE=worker\nOTEL_SERVICE_NAME=aca-gx10-worker\nTELEMETRY_SERVICE_INSTANCE_ID=aca-gx10-worker\n' >>"$WORKER_TMP"
printf 'GX10_PROCESS_ROLE=scheduler\nOTEL_SERVICE_NAME=aca-gx10-scheduler\nTELEMETRY_SERVICE_INSTANCE_ID=aca-gx10-scheduler\n' >>"$SCHEDULER_TMP"
printf 'GX10_PROCESS_ROLE=maintenance\nOTEL_SERVICE_NAME=aca-gx10-maintenance\nTELEMETRY_SERVICE_INSTANCE_ID=aca-gx10-maintenance\n' >>"$MAINTENANCE_TMP"
printf 'GX10_ROTATION_GENERATION=%s\n' "$PROXY_GENERATION" >>"$COMMON_TMP"

PROXY_USERNAME="$(fetch "$PROXY_PATH" username)"; PROXY_PASSWORD="$(fetch "$PROXY_PATH" password)"
[[ "$PROXY_USERNAME" =~ ^[A-Za-z0-9._~-]+$ && "$PROXY_PASSWORD" =~ ^[A-Za-z0-9._~-]{32,}$ ]] || { echo "gx10 proxy credentials invalid" >&2; exit 1; }
printf 'GX10_PROXY_USERNAME=%s\nGX10_PROXY_PASSWORD=%s\n' "$PROXY_USERNAME" "$PROXY_PASSWORD" >>"$PROXY_TMP"
printf 'HTTP_PROXY=http://%s:%s@squid:3128\nHTTPS_PROXY=http://%s:%s@squid:3128\nALL_PROXY=http://%s:%s@squid:3128\n' "$PROXY_USERNAME" "$PROXY_PASSWORD" "$PROXY_USERNAME" "$PROXY_PASSWORD" "$PROXY_USERNAME" "$PROXY_PASSWORD" >>"$PROXY_TMP"
# gRPC (X search through xai-sdk) reads only lowercase names. Not https_proxy or
# http_proxy: trafilatura takes a lowercase http_proxy for a SOCKS proxy.
printf 'grpc_proxy=http://%s:%s@squid:3128\n' "$PROXY_USERNAME" "$PROXY_PASSWORD" >>"$PROXY_TMP"
# The alert sink ignores *_PROXY on purpose (no ambient proxy for an SSRF-bounded client).
printf 'WORKFLOW_ALERT_PROXY_URL=http://%s:%s@squid:3128\n' "$PROXY_USERNAME" "$PROXY_PASSWORD" >>"$PROXY_TMP"
PROXY_HASH="$(printf '%s\n' "$PROXY_PASSWORD" | openssl passwd -apr1 -stdin)"
printf '%s:%s\n' "$PROXY_USERNAME" "$PROXY_HASH" >"$PASSWD_TMP"

APP_DB="$(fetch "$RUNTIME_PATH" app_postgres_password)"; LF_DB="$(fetch "$RUNTIME_PATH" langfuse_postgres_password)"
REDIS="$(fetch "$RUNTIME_PATH" redis_password)"; FALKORDB="$(fetch "$RUNTIME_PATH" falkordb_password)"
CLICKHOUSE="$(fetch "$RUNTIME_PATH" clickhouse_password)"; MINIO_USER="$(fetch "$RUNTIME_PATH" minio_root_user)"; MINIO_PASSWORD="$(fetch "$RUNTIME_PATH" minio_root_password)"
printf 'POSTGRES_PASSWORD=%s\n' "$APP_DB" >"$APP_POSTGRES_TMP"; printf 'POSTGRES_PASSWORD=%s\n' "$LF_DB" >"$LANGFUSE_POSTGRES_TMP"
[[ "$REDIS" =~ ^[A-Za-z0-9._~-]{32,}$ ]] || { echo "gx10 Redis credential is unsafe for ACL configuration" >&2; exit 1; }
printf 'REDISCLI_AUTH=%s\n' "$REDIS" >"$REDIS_TMP"
printf 'user default on >%s ~* +@all\n' "$REDIS" >"$REDIS_ACL_TMP"
printf 'REDISCLI_AUTH=%s\n' "$FALKORDB" >"$FALKORDB_TMP"
printf 'user default on >%s ~* +@all\n' "$FALKORDB" >"$FALKORDB_ACL_TMP"
printf 'CLICKHOUSE_PASSWORD=%s\n' "$CLICKHOUSE" >"$CLICKHOUSE_TMP"; printf 'MINIO_ROOT_USER=%s\nMINIO_ROOT_PASSWORD=%s\n' "$MINIO_USER" "$MINIO_PASSWORD" >"$MINIO_TMP"
printf 'DATABASE_URL=postgresql://langfuse:%s@langfuse-postgres:5432/langfuse\nNEXTAUTH_URL=%s\n' "$LF_DB" "$PUBLIC_LANGFUSE_URL" >"$LANGFUSE_TMP"
emit "$LANGFUSE_TMP" NEXTAUTH_SECRET "$RUNTIME_PATH" langfuse_nextauth_secret; emit "$LANGFUSE_TMP" SALT "$RUNTIME_PATH" langfuse_salt; emit "$LANGFUSE_TMP" ENCRYPTION_KEY "$RUNTIME_PATH" langfuse_encryption_key
emit "$LANGFUSE_TMP" LANGFUSE_INIT_ORG_ID "$RUNTIME_PATH" langfuse_init_org_id
emit "$LANGFUSE_TMP" LANGFUSE_INIT_ORG_NAME "$RUNTIME_PATH" langfuse_init_org_name
emit "$LANGFUSE_TMP" LANGFUSE_INIT_PROJECT_ID "$RUNTIME_PATH" langfuse_init_project_id
emit "$LANGFUSE_TMP" LANGFUSE_INIT_PROJECT_NAME "$RUNTIME_PATH" langfuse_init_project_name
emit "$LANGFUSE_TMP" LANGFUSE_INIT_PROJECT_PUBLIC_KEY "$RUNTIME_PATH" langfuse_public_key
emit "$LANGFUSE_TMP" LANGFUSE_INIT_PROJECT_SECRET_KEY "$RUNTIME_PATH" langfuse_secret_key
emit "$LANGFUSE_TMP" LANGFUSE_INIT_USER_EMAIL "$RUNTIME_PATH" langfuse_init_user_email
emit "$LANGFUSE_TMP" LANGFUSE_INIT_USER_NAME "$RUNTIME_PATH" langfuse_init_user_name
emit "$LANGFUSE_TMP" LANGFUSE_INIT_USER_PASSWORD "$RUNTIME_PATH" langfuse_init_user_password
printf 'CLICKHOUSE_URL=http://clickhouse:8123\nCLICKHOUSE_MIGRATION_URL=clickhouse://clickhouse:9000\nCLICKHOUSE_USER=langfuse\nCLICKHOUSE_PASSWORD=%s\nREDIS_HOST=redis\nREDIS_PORT=6379\nREDIS_AUTH=%s\nLANGFUSE_S3_EVENT_UPLOAD_ENABLED=true\nLANGFUSE_S3_EVENT_UPLOAD_ENDPOINT=http://minio:9000\nLANGFUSE_S3_EVENT_UPLOAD_BUCKET=langfuse-events\nLANGFUSE_S3_EVENT_UPLOAD_ACCESS_KEY_ID=%s\nLANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY=%s\nLANGFUSE_S3_EVENT_UPLOAD_FORCE_PATH_STYLE=true\nLANGFUSE_S3_EVENT_UPLOAD_REGION=us-east-1\n' "$CLICKHOUSE" "$REDIS" "$MINIO_USER" "$MINIO_PASSWORD" >>"$LANGFUSE_TMP"
emit "$CADDY_TMP" CADDY_USERNAME "$RUNTIME_PATH" caddy_username; emit "$CADDY_TMP" CADDY_PASSWORD_HASH "$RUNTIME_PATH" caddy_password_hash
printf 'GX10_PUBLIC_ORIGIN=%s\n' "$PUBLIC_ORIGIN" >>"$CADDY_TMP"

# The backup, the restore drill, and the storage monitor run on the host, not
# in a container, and each reserves its operation in the application database
# before doing any work. The host has no container DNS, so the container-side
# URL's `app-postgres` host is unresolvable there; the service holds a fixed
# stateful address for exactly this. Same credentials, reachable host.
APP_DATABASE_URL="$(fetch "$RUNTIME_PATH" database_url)"
HOST_DATABASE_URL="${APP_DATABASE_URL/@app-postgres:/@10.89.0.251:}"
[[ "$HOST_DATABASE_URL" != "$APP_DATABASE_URL" ]] || { echo "gx10 application database URL does not name app-postgres; refusing to guess a host route" >&2; exit 1; }
printf 'DATABASE_URL=%s\n' "$HOST_DATABASE_URL" >"$HOST_TMP"

for pair in "$COMMON_TMP:common.env" "$API_TMP:api.env" "$WORKER_TMP:worker.env" "$SCHEDULER_TMP:scheduler.env" "$MAINTENANCE_TMP:maintenance.env" "$PROXY_TMP:proxy.env" "$APP_POSTGRES_TMP:app-postgres.env" "$LANGFUSE_POSTGRES_TMP:langfuse-postgres.env" "$REDIS_TMP:redis.env" "$FALKORDB_TMP:falkordb.env" "$CLICKHOUSE_TMP:clickhouse.env" "$MINIO_TMP:minio.env" "$LANGFUSE_TMP:langfuse.env" "$CADDY_TMP:caddy.env" "$HOST_TMP:host-maintenance.env" "$ALERT_TMP:alert.env"; do source_file="${pair%%:*}"; destination="${pair#*:}"; install -m 0600 "$source_file" "$RUNTIME_DIR/$destination.new"; mv -f "$RUNTIME_DIR/$destination.new" "$RUNTIME_DIR/$destination"; done
# Files the containers read directly are owned by the image user that reads
# them (squid proxy 13:13, redis 999:1000, falkordb 999:999); mode stays 0600. Only root can
# assign ownership; unprivileged test runs keep the invoking user.
if [[ "$(id -u)" == 0 ]]; then PASSWD_OWNER=(-o 13 -g 13); REDIS_ACL_OWNER=(-o 999 -g 1000); FALKORDB_ACL_OWNER=(-o 999 -g 999); else PASSWD_OWNER=(); REDIS_ACL_OWNER=(); FALKORDB_ACL_OWNER=(); fi
install "${PASSWD_OWNER[@]}" -m 0600 "$PASSWD_TMP" "$RUNTIME_DIR/proxy/squid.passwd.new"; mv -f "$RUNTIME_DIR/proxy/squid.passwd.new" "$RUNTIME_DIR/proxy/squid.passwd"
install "${REDIS_ACL_OWNER[@]}" -m 0600 "$REDIS_ACL_TMP" "$RUNTIME_DIR/redis/users.acl.new"; mv -f "$RUNTIME_DIR/redis/users.acl.new" "$RUNTIME_DIR/redis/users.acl"
install "${FALKORDB_ACL_OWNER[@]}" -m 0600 "$FALKORDB_ACL_TMP" "$RUNTIME_DIR/falkordb/users.acl.new"; mv -f "$RUNTIME_DIR/falkordb/users.acl.new" "$RUNTIME_DIR/falkordb/users.acl"
echo "gx10 secrets rotated operator_generation=$OPERATOR_GENERATION proxy_generation=$PROXY_GENERATION" >&2
