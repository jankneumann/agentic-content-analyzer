#!/usr/bin/env bash
# Operator step: store or rotate one group of third-party credentials that
# render-secrets.sh hands to the containers, and re-upload the aca-gx10 policy
# that grants the renderer read access to them.
#
#   providers  (default) LLM and API keys            -> api + worker
#   ingestion  Gmail token, Substack cookie, Readwise -> worker only
#   alerts     ntfy topic URL for pushed alerts       -> every app role
#
# The provisioning ceremony writes policies once, so a policy edit after first
# install reaches OpenBao only through a step like this one.
#
# Values are read from the terminal, never argv: argv is world-readable in
# /proc and lands in shell history. jq takes them from its environment. A blank
# answer keeps the stored value and "-" removes it, so rotating one key never
# drops the others.
#
#   sudo /opt/aca/deploy/gx10/openbao/seed-providers-secret.sh [providers|ingestion|alerts]
set -euo pipefail
umask 077
BAO_ADDR="${GX10_BAO_ADDR:-http://10.89.0.250:8200/v1}"
TOKEN_FILE="${GX10_BAO_TOKEN_FILE:-/etc/aca/gx10/bao-bootstrap-token}"
GROUP="${1:-providers}"
POLICY_FILE="$(dirname "$0")/aca-gx10.hcl"
# Keep in step with the field tables in render-secrets.sh, which refuse any other field.
case "$GROUP" in
  providers) FIELDS=(gemini_api_key anthropic_api_key openai_api_key youtube_api_key tavily_api_key
    perplexity_api_key xai_api_key semantic_scholar_api_key elevenlabs_api_key
    voyage_api_key cohere_api_key jina_api_key
    typesafe_api_key cloudflare_api_token cloudflare_account_id) ;;
  # gmail_oauth_token_json: paste token.json from `aca auth gmail` on one line.
  ingestion) FIELDS=(gmail_oauth_token_json substack_session_cookie readwise_api_key) ;;
  # ntfy_url: https://ntfy.sh/<long-random-topic>; anyone who knows it can read the alerts.
  alerts) FIELDS=(ntfy_url) ;;
  *) echo "unknown group '$GROUP': use providers, ingestion, or alerts" >&2; exit 2 ;;
esac
PROVIDERS_ENDPOINT="/secret/data/newsletter/gx10/$GROUP"
[[ -s "$TOKEN_FILE" ]] || { echo "OpenBao admin token unavailable at $TOKEN_FILE" >&2; exit 1; }

work="$(mktemp -d)"; trap 'rm -rf -- "$work"' EXIT
printf 'header = "X-Vault-Token: %s"\n' "$(<"$TOKEN_FILE")" >"$work/curl"

# A missing path starts empty; any other failure stops here, because writing
# only the newly typed keys would silently drop every stored one.
status="$(curl -sS --config "$work/curl" -o "$work/current.json" -w '%{http_code}' "$BAO_ADDR$PROVIDERS_ENDPOINT")"
case "$status" in
  200) jq -e '.data.data | objects' "$work/current.json" >"$work/merged.json" ;;
  404) printf '{}\n' >"$work/merged.json" ;;
  *) echo "reading $PROVIDERS_ENDPOINT failed with HTTP $status" >&2; exit 1 ;;
esac

for field in "${FIELDS[@]}"; do
  stored="$(jq -r --arg f "$field" 'if has($f) then "stored" else "unset" end' "$work/merged.json")"
  read -rsp "$field [$stored; blank keeps, - removes] (hidden): " value; echo >&2
  [[ -n "$value" ]] || continue
  if [[ "$value" == - ]]; then
    jq --arg f "$field" 'del(.[$f])' "$work/merged.json" >"$work/next.json"
  else
    VALUE="$value" jq --arg f "$field" '.[$f] = env.VALUE' "$work/merged.json" >"$work/next.json"
  fi
  mv -f "$work/next.json" "$work/merged.json"
done

# The renderer refuses to start without an LLM key; refuse to store that state.
[[ "$GROUP" != providers ]] || jq -e 'has("anthropic_api_key") or has("openai_api_key") or has("gemini_api_key")' "$work/merged.json" >/dev/null || {
  echo "refusing to store provider keys without anthropic_api_key, openai_api_key, or gemini_api_key" >&2; exit 1; }

# Same format the renderer enforces. It checks at restart, once the old
# containers are gone, so a typo stored here would take the stack down.
# Checked on the merged value, so keeping a bad stored one is refused too.
if [[ "$GROUP" == alerts ]]; then
  ntfy_url="$(jq -r '.ntfy_url // ""' "$work/merged.json")"
  [[ -z "$ntfy_url" || "$ntfy_url" =~ ^https://([A-Za-z0-9.-]+)(:[0-9]{1,5})?/[A-Za-z0-9_-]{16,64}$ ]] || {
    echo "refusing to store ntfy_url: it must be https://<host>/<topic of 16-64 [A-Za-z0-9_-]>; nothing was changed" >&2; exit 1; }
fi

jq '{data: .}' "$work/merged.json" >"$work/secret.json"
curl -fsS --config "$work/curl" -X POST --data-binary "@$work/secret.json" "$BAO_ADDR$PROVIDERS_ENDPOINT" >/dev/null
jq -n --rawfile policy "$POLICY_FILE" '{policy:$policy}' >"$work/policy.json"
curl -fsS --config "$work/curl" -X PUT --data-binary "@$work/policy.json" "$BAO_ADDR/sys/policies/acl/aca-gx10" >/dev/null
echo "stored $(jq -r 'keys | join(", ")' "$work/merged.json") and re-uploaded the aca-gx10 policy"
echo "apply with: systemctl restart aca-gx10-secrets.service aca-gx10.service"
