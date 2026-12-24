#!/usr/bin/env bash
# Move the gx-10 to the newest commit on main, in two halves.
#
#   prepare  rollback point, backup, pull, venv, image, pin. No downtime.
#   apply    stop, provenance gate, install, start, verify. A few minutes down.
#
# Run through `make prepare-update` and `make apply-update`. Stops at the first
# failure; both halves can be run again. docs/runbooks/gx10-update.md has the
# same steps by hand, and the rollback.
set -euo pipefail

ROOT_DIR="${GX10_ROOT_DIR:-/opt/aca}"
IMAGES_ENV="${GX10_IMAGES_ENV:-/etc/aca/gx10-images.env}"
RUNTIME_DIR="${GX10_RUNTIME_DIR:-/run/aca/gx10}"
ROLLBACK_DIR="${GX10_ROLLBACK_DIR:-/var/lib/aca/gx10/rollback}"
POLL_SECONDS="${GX10_POLL_SECONDS:-10}"
PROJECT="${COMPOSE_PROJECT_NAME:-aca-gx10}"
PIN_LINE='^GX10_APP_IMAGE=[^[:space:]@|&\\]+:gx10-[0-9a-f]+@sha256:[0-9a-f]{64}$'

say() { printf '\n==> %s\n' "$*"; }
die() { echo "gx10 update: $*" >&2; exit 1; }
operator() { make -C "$ROOT_DIR/deploy/gx10" "$@"; }
revision() { git -C "$ROOT_DIR" rev-parse "$1"; }
unit_property() { systemctl show -p "$2" --value "$1.service"; }

pin_in() { sed -n 's/^GX10_APP_IMAGE=//p' "$1" 2>/dev/null || true; }
# The provenance gate writes this file on every start of the stack, so it names
# the image that is running, whatever the images file says by now.
running_pin() { sed -n 's/^app=//p' "$RUNTIME_DIR/image-pins.ready" 2>/dev/null || true; }

pin_matches_checkout() {
  local tag="${1%@sha256:*}"
  local sha="${tag##*:gx10-}"
  [[ "$sha" =~ ^[0-9a-f]{7,40}$ && "$(revision HEAD)" == "$sha"* ]]
}

refuse_while_busy() {
  local unit
  for unit in aca-gx10-daily-pipeline aca-gx10-backup aca-gx10-backup-offsite aca-gx10-restore-drill; do
    case "$(unit_property "$unit" ActiveState)" in
      active|activating|deactivating|reloading) die "$unit is running; wait for it to finish" ;;
    esac
  done
}

find_uv() {
  local home
  if [[ -n "${UV:-}" ]]; then echo "$UV"; return; fi
  if command -v uv; then return; fi
  # sudo resets PATH, and uv usually lives in the operator's home directory.
  home="$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)"
  [[ -x "$home/.local/bin/uv" ]] || die "uv not found; run again with UV=/path/to/uv"
  echo "$home/.local/bin/uv"
}

record_rollback_point() {
  local running
  running="$(running_pin)"
  [[ -n "$running" ]] || die "cannot tell which image is running: $RUNTIME_DIR/image-pins.ready is missing"
  install -d -m 0700 "$ROLLBACK_DIR"
  if [[ "$(pin_in "$IMAGES_ENV")" == "$running" ]] && pin_matches_checkout "$running"; then
    say "Recording the rollback point: $(git -C "$ROOT_DIR" log --oneline -1)"
    rm -f -- "$ROLLBACK_DIR/backup-ok"
    podman exec "${PROJECT}_api_1" alembic current >"$ROLLBACK_DIR/alembic-current"
    revision HEAD >"$ROLLBACK_DIR/revision"
    install -m 0600 "$IMAGES_ENV" "$ROLLBACK_DIR/gx10-images.env"
  elif [[ "$(pin_in "$ROLLBACK_DIR/gx10-images.env")" == "$running" ]]; then
    # An earlier run already pulled or pinned. Recording now would replace the
    # way back with the version being installed.
    say "Resuming an earlier update; keeping the rollback point $(cat "$ROLLBACK_DIR/revision")"
  else
    die "the checkout, the pin and the running image disagree, and no rollback point matches; record one by hand (runbook step 1)"
  fi
}

back_up() {
  local before
  # After the pull a changed backup unit refuses to run until it is installed,
  # so a resumed update relies on the backup it already took.
  if [[ -n "$(find "$ROLLBACK_DIR/backup-ok" -mmin -720 2>/dev/null)" ]]; then
    say "Reusing the backup this update took less than 12 hours ago"
    return
  fi
  say "Backing up (this can take a while)"
  before="$(unit_property aca-gx10-backup-offsite InvocationID)"
  systemctl start aca-gx10-backup.service || die "the backup failed: journalctl -u aca-gx10-backup.service -n 50"
  wait_for_offsite_copy "$before"
  touch "$ROLLBACK_DIR/backup-ok"
}

# The backup's OnSuccess= starts the copy a moment after the backup returns, so
# "inactive" alone could describe yesterday's copy. A new invocation ID cannot.
wait_for_offsite_copy() {
  local before="$1" attempts=0
  say "Waiting for the off-site copy"
  while [[ "$(unit_property aca-gx10-backup-offsite InvocationID)" == "$before" ]]; do
    (( ++attempts <= 12 )) || die "the off-site copy did not start"
    sleep "$POLL_SECONDS"
  done
  while [[ "$(unit_property aca-gx10-backup-offsite ActiveState)" =~ ^(active|activating|deactivating)$ ]]; do
    sleep "$POLL_SECONDS"
  done
  [[ "$(unit_property aca-gx10-backup-offsite Result)" == success ]] \
    || die "the off-site copy failed: journalctl -u aca-gx10-backup-offsite.service -n 50"
}

prepare() {
  [[ "$(git -C "$ROOT_DIR" symbolic-ref --short -q HEAD)" == main ]] \
    || die "$ROOT_DIR is not on main; run: git -C $ROOT_DIR switch main"
  [[ -z "$(git -C "$ROOT_DIR" status --porcelain)" ]] || die "$ROOT_DIR has local changes"
  systemctl is-active --quiet aca-gx10.service || die "the stack is not running; fix it before updating"
  refuse_while_busy

  git -C "$ROOT_DIR" fetch --quiet origin
  git -C "$ROOT_DIR" merge-base --is-ancestor HEAD origin/main || die "$ROOT_DIR has commits that are not on origin/main"
  if [[ "$(revision HEAD)" == "$(revision origin/main)" ]] && pin_matches_checkout "$(running_pin)"; then
    say "Already running the newest commit: $(git -C "$ROOT_DIR" log --oneline -1)"
    return
  fi
  say "Updating to: $(git -C "$ROOT_DIR" log --oneline -1 origin/main)"

  record_rollback_point
  back_up
  # The commit announced above, not whatever main has become since.
  git -C "$ROOT_DIR" merge --ff-only --quiet origin/main
  # The merge may have replaced this file: finish with the new version.
  exec "$ROOT_DIR/scripts/gx10/update.sh" build
}

build() {
  local uv pin tmp
  uv="$(find_uv)"
  say "Syncing the host venv"
  (cd "$ROOT_DIR" && HOME="$(getent passwd "$(id -u)" | cut -d: -f6)" "$uv" sync --frozen)

  # `make start` does this too, but there it would lengthen the downtime.
  operator embedding-model

  if ! pin_matches_checkout "$(pin_in "$IMAGES_ENV")"; then
    say "Building and pushing the image"
    pin="$(operator image | tee /dev/stderr | grep -E "$PIN_LINE")" || die "make image did not print a valid pin; $IMAGES_ENV is unchanged"
    pin_matches_checkout "$pin" || die "the built image does not match the checkout; $IMAGES_ENV is unchanged"
    [[ "$(grep -c '^GX10_APP_IMAGE=' "$IMAGES_ENV")" == 1 ]] || die "$IMAGES_ENV must have exactly one GX10_APP_IMAGE line"
    tmp="$(mktemp "$IMAGES_ENV.XXXXXX")"
    sed "s|^GX10_APP_IMAGE=.*|$pin|" "$IMAGES_ENV" >"$tmp"
    chmod 0600 "$tmp"
    mv -f -- "$tmp" "$IMAGES_ENV"
  fi
  say "Prepared, NOT applied. The old version is still running."
  echo "Finish soon, because backups can refuse to run until you do:"
  echo "  sudo make -C $ROOT_DIR/deploy/gx10 apply-update"
}

apply() {
  local pin started
  pin="$(pin_in "$IMAGES_ENV")"
  pin_matches_checkout "$pin" || die "the pinned image does not match the checkout; run prepare-update first"
  if [[ "$(running_pin)" == "$pin" ]] && systemctl is-active --quiet aca-gx10.service; then
    say "Already applied; checking it"
    verify "1 hour ago"
    return
  fi
  refuse_while_busy

  started="@$(date +%s)"
  say "Stopping the stack; downtime starts"
  systemctl stop aca-gx10.service
  operator image-pins
  operator start
  verify "$started"
}

verify() {
  local since="$1" role failed=0
  say "Checking the update"
  for role in api worker scheduler maintenance; do
    check "$role is ready" podman exec "${PROJECT}_${role}_1" gx10-role-ready --role "$role" || failed=1
  done
  check "the schema is current" schema_is_current || failed=1
  check "the worker may run jobs" worker_owns_database || failed=1
  check "API telemetry is running" telemetry_survived || failed=1

  say "Errors logged by the gx10 units (normally none)"
  operator logs SINCE="$since"
  (( failed == 0 )) || die "the update is applied but a check failed; see 'Rollback' in docs/runbooks/gx10-update.md"
  say "Running $(git -C "$ROOT_DIR" log --oneline -1)"
}

check() {
  local name="$1" attempt
  shift
  for attempt in 1 2 3 4 5 6; do
    if "$@" >/dev/null 2>&1; then echo "ok      $name"; return 0; fi
    (( attempt == 6 )) || sleep "$POLL_SECONDS"
  done
  echo "FAILED  $name"
  return 1
}

schema_is_current() { [[ "$(podman exec "${PROJECT}_api_1" alembic current 2>/dev/null)" == *"(head)"* ]]; }
worker_owns_database() { [[ "$(podman exec "${PROJECT}_worker_1" aca manage activate-ownership 2>/dev/null)" == *": active"* ]]; }
# Starting the stack recreates the container, so its log holds this start only.
telemetry_survived() {
  local log
  log="$(podman logs "${PROJECT}_api_1" 2>&1)" && [[ "$log" != *"Telemetry shut down"* ]]
}

case "${1:-}" in
  prepare|build|apply) "$1" ;;
  *) echo "usage: update.sh prepare|apply" >&2; exit 64 ;;
esac
