#!/usr/bin/env bash
# Put the search model and its server image on the host, verified, once.
#
# The embeddings container has no route to the internet, so it cannot download
# its own model. Files come from a pinned revision and must match the checksums
# below; a complete, matching copy is left alone.
set -euo pipefail

ROOT_DIR="${GX10_ROOT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)}"
TARGET="${GX10_EMBEDDING_MODEL_DIR:-/var/lib/aca/gx10/models/bge-small-en-v1.5}"
SOURCE="${GX10_EMBEDDING_MODEL_URL:-https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a}"
PODMAN="${GX10_PODMAN_BIN:-/usr/bin/podman}"
CHECKSUMS="\
d1caf60c96f5fba2157c0c26b76d80818fad6cf0b8eb5e73ec372ff9818eba5c  1_Pooling/config.json
094f8e891b932f2000c92cfc663bac4c62069f5d8af5b5278c4306aef3084750  config.json
828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35  onnx/model.onnx
84e39fda68ccbff05bfa723ae9c0e70e23e2ec373b76e0f8c6e71af72a693cbf  sentence_bert_config.json
b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3  special_tokens_map.json
d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66  tokenizer.json
9261e7d79b44c8195c1cada2b453e55b00aeb81e907a6664974b4d7776172ab3  tokenizer_config.json"

complete() { [[ -d "$1" ]] && (cd "$1" && sha256sum --check --status <<<"$CHECKSUMS" 2>/dev/null); }

image="$(sed -n 's/^ *image: \(ghcr\.io\/huggingface\/[^ ]*\)$/\1/p' "$ROOT_DIR/docker-compose.gx10.yml")"
[[ -n "$image" ]] || { echo "gx10 embedding server image not found in the overlay" >&2; exit 1; }
"$PODMAN" image exists "$image" || "$PODMAN" pull "$image"

if complete "$TARGET"; then
  echo "gx10 embedding model is present" >&2
  exit 0
fi

install -d "$(dirname "$TARGET")"
staging="$(mktemp -d "$TARGET.XXXXXX")"
trap 'rm -rf -- "$staging"' EXIT
while read -r _ file; do
  install -d "$staging/$(dirname "$file")"
  curl --fail --silent --show-error --location --retry 3 --max-time 600 -o "$staging/$file" "$SOURCE/$file"
done <<<"$CHECKSUMS"
complete "$staging" || { echo "gx10 embedding model does not match its checksums; nothing installed" >&2; exit 1; }
# The container's user is neither the owner nor in the group.
chmod -R u=rwX,go=rX "$staging"

# Move a damaged copy aside instead of mixing files from two downloads.
[[ ! -e "$TARGET" ]] || mv -- "$TARGET" "$TARGET.replaced.$(date +%s)"
mv -- "$staging" "$TARGET"
echo "gx10 embedding model installed in $TARGET" >&2
