# GX-10 production setup with Podman

This is the operator runbook for running Agentic Content Analyzer on the GX-10
with **Podman**, not Docker. It covers the `PROFILE=gx10` local-production
stack: PostgreSQL, Redis, FalkorDB, OpenBao, Langfuse, ClickHouse, MinIO, Caddy,
Squid, the API, workers, schedulers, and maintenance services.

> **Status:** The checked-in GX-10 runtime uses rootful Podman through an
> explicit `podman-compose` wrapper, bounded health polling, and ARM64-aware
> `skopeo` provenance checks. The stack remains unaccepted until its real
> clean-stack, native-backup, and soak evidence gates are completed.

Railway was retired on 2026-11-15, so the GX-10 is the only production
deployment and there is no traffic left to cut over. This runbook covers a first
install; to update a running host, use
[runbooks/gx10-update.md](runbooks/gx10-update.md).

## 1. Operating model

Use **rootful Podman under systemd**. Rootless Podman is appropriate for local
development, but not for this production host: the stack needs root-owned
`0600` secrets, firewall changes, host ports, systemd credentials, and durable
paths under `/srv` and `/var/lib`.

Podman is daemonless. Do not depend on `docker.service`, and do not invent a
`podman.service` dependency. Order ACA units after `network-online.target` and
have systemd execute rootful Podman commands directly.

| Required before installation | Reason |
| --- | --- |
| Root or passwordless `sudo` | Runtime, firewall, credentials, and data paths are root-managed. |
| ARM64 immutable image digests | GX-10 is ARM64; mutable tags can change the executed image. |
| Approved published Squid image | `docker.io/ubuntu/squid:6.6-24.04_beta@sha256:6a097f68bae708cedbabd6188d68c7e2e7a38cedd05a176e1cc0ba29e3bbe029` is published for ARM64 and must remain digest-pinned. |
| OpenBao recovery material and first-install seed | Initialization and unseal are operator ceremonies, never normal startup. |
| External-provider credentials | Model, video, mail, and delivery APIs stay external by design. |
| `age` recipient and escrowed decrypt identities | Loss of all identities makes encrypted backups unrecoverable. |
| Maintenance window | Needed for cold-restart, dependency-loss, and native restore evidence. |

Never put secrets in Git, Compose files, shell history, unit command lines, or
chat transcripts.

## Operator targets

`deploy/gx10/Makefile` sequences the reviewed scripts and units so the
recurring host procedures are one command each. It never pulls; run
`sudo git -C /opt/aca pull --ff-only` first, deliberately.

```bash
sudo make -C /opt/aca/deploy/gx10 help
sudo make -C /opt/aca/deploy/gx10 ownership   # data-directory owners, then the preflight
sudo make -C /opt/aca/deploy/gx10 provision   # first-install OpenBao ceremony
sudo make -C /opt/aca/deploy/gx10 image       # build gx10-<sha>, push, print the pin line
sudo make -C /opt/aca/deploy/gx10 start       # install units, sweep containers, start
sudo make -C /opt/aca/deploy/gx10 status
sudo make -C /opt/aca/deploy/gx10 logs SINCE="1 hour ago"
```

The manual blocks below remain the reference for what each target does.

## 2. Host layout

| Path | Mode | Purpose |
| --- | --- | --- |
| `/opt/aca` | `root:root`, not writable by group/other | Reviewed code and deployment assets. |
| `/etc/aca/gx10` | `0700` root-owned | Image policy, OpenBao operator material, first-install seed, maintenance plans. |
| `/run/aca/gx10` | `0700` root-owned | Short-lived, rendered per-role `0600` secrets. |
| `/srv/aca` | `0700` root-owned | Persistent application and service volumes. |
| `/var/lib/aca/gx10` | `0700` systemd state | Controller, backup, and restore evidence. |
| `/srv/aca/validation` | `0700` root-owned | Checksum-protected clean-stack evidence. |

Create the required paths. Do not delete a volume to reset a failed deployment.

```bash
sudo useradd --system --home /var/lib/aca --shell /usr/sbin/nologin aca 2>/dev/null || true
sudo install -d -o root -g root -m 0755 /opt/aca
sudo install -d -o root -g root -m 0700 /etc/aca/gx10 /run/aca/gx10 /srv/aca /srv/aca/validation /var/lib/aca/gx10
sudo install -d -o root -g root -m 0700 /srv/aca/application /srv/aca/caddy-data /srv/aca/caddy-config
sudo install -d -o 999 -g 999 -m 0700 /srv/aca/postgres /srv/aca/langfuse-postgres
sudo install -d -o 999 -g 1000 -m 0700 /srv/aca/redis
sudo install -d -o 999 -g 999 -m 0700 /srv/aca/falkordb
sudo install -d -o 101 -g 101 -m 0700 /srv/aca/clickhouse /srv/aca/clickhouse-logs
sudo install -d -o 60001 -g 60001 -m 0700 /srv/aca/minio
sudo install -d -o 100 -g 1000 -m 0700 /srv/aca/openbao
sudo install -d -o 13 -g 13 -m 0700 /srv/aca/squid-logs
```

Every stateful image in the stack starts as root and drops to its own service
account with `gosu`, `su-exec`, or `setpriv`. That drop needs `CAP_SETUID`,
`CAP_SETGID`, and usually `CAP_CHOWN`; the stack drops every capability, so
each Compose service starts directly as the image's own user and the bind
mount must already carry that ownership. The users below were read from the
pinned digests, not guessed; re-verify them whenever a digest changes.

| Service | Image user | Data paths |
| --- | --- | --- |
| `app-postgres`, `langfuse-postgres` | `999:999` (`postgres`) | `/srv/aca/postgres`, `/srv/aca/langfuse-postgres` |
| `redis` | `999:1000` (`redis`) | `/srv/aca/redis`, reads `/run/aca/gx10/redis/users.acl` |
| `falkordb` | `999:999` (`redis` in this image) | `/srv/aca/falkordb`, reads `/run/aca/gx10/falkordb/users.acl` |
| `clickhouse` | `101:101` (`clickhouse`) | `/srv/aca/clickhouse`, `/srv/aca/clickhouse-logs` |
| `minio` | `60001:60001` (any uid; unallocated on the host) | `/srv/aca/minio` |
| `openbao` | `100:1000` (`openbao`) | `/srv/aca/openbao` |
| `squid` | `13:13` (`proxy`) | `/srv/aca/squid-logs`, reads `/run/aca/gx10/proxy/squid.passwd` |
| `caddy` | root with only `NET_BIND_SERVICE` | `/srv/aca/caddy-data`, `/srv/aca/caddy-config` |

`scripts/gx10/check_persistence_ownership.py` enforces this table before the
runtime, the OpenBao container, and Squid start: it reads the overlay, compares
every `/srv/aca` and `/run/aca/gx10` bind mount with the service's `user:`,
and prints the exact `install -d` or `chown -R` command for each finding.

Rootful Podman shares the host uid space, so a host account with the same
numeric uid (for example `dnsmasq` at 999 or `proxy` at 13 on Ubuntu) can read
that service's data. `install -d` on an existing directory re-applies owner
and mode without recursing; if a directory already holds data written by
another uid, `chown -R` it once to the user in the table.

## 3. Install and verify host prerequisites

On Ubuntu, install the verified ARM64 packages appropriate for the release:

```bash
sudo apt update
sudo apt install -y podman podman-compose skopeo fuse-overlayfs \
  jq curl ca-certificates openssl age tar coreutils
# Ubuntu 24.04 (Noble) supplies PostgreSQL 16 by default. Add stable PGDG
# packages because the PostgreSQL 17 server needs a matching-major dump client.
. /etc/os-release
sudo install -d -m 0755 /usr/share/postgresql-common/pgdg
sudo curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
  https://www.postgresql.org/media/keys/ACCC4CF8.asc
printf 'deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt %s-pgdg main\n' \
  "$VERSION_CODENAME" | sudo tee /etc/apt/sources.list.d/pgdg.list >/dev/null
sudo apt update
sudo apt install -y postgresql-client-17

sudo podman info --format '{{.Host.Security.Rootless}}'  # must print false
sudo podman-compose --version
skopeo --version
age --version
pg_dump --version
pg_restore --version
```

Also install and version-record these native tools when their components are
enabled: `clickhouse-backup`, MinIO `mc`, and the OpenBao `bao` client. FalkorDB
needs no native tool: it is backed up as an offline tar of its RDB/AOF data
directory, and `redis-cli` inside the container is enough for inspection. Use verified ARM64 releases; do not use an unreviewed `curl | sh`
installer.

The rootful context is the only one that matters for the system units:

```bash
sudo podman info
sudo podman network ls
sudo ss -ltnp
```

Do not grant a normal application account access to the rootful Podman socket.

## 4. Deploy a reviewed release and image policy

Deploy a reviewed commit, release tag, or artifact to `/opt/aca`; record its SHA
as `GX10_RELEASE_REVISION`. Do not deploy an uncommitted working tree.

```bash
sudo git clone --branch openspec/gx10-full-operation-observability \
  https://github.com/jankneumann/agentic-content-analyzer.git /opt/aca
sudo git -C /opt/aca rev-parse HEAD
sudo chown -R root:root /opt/aca
sudo chmod -R go-w /opt/aca
cd /opt/aca && sudo -H "$(command -v uv)" sync --frozen   # sudo's PATH has no uv
```

Create `/etc/aca/gx10-images.env` as root-owned `0600`. It controls what may
execute, so treat it as protected even though it contains no credential.

```bash
sudo install -m 0600 -o root -g root /dev/null /etc/aca/gx10-images.env
sudoedit /etc/aca/gx10-images.env
```

At minimum it defines:

```text
GX10_APP_IMAGE=registry.example/aca:<approved-tag>@sha256:<64-hex-digest>
GX10_SQUID_DIGEST=<64-hex-digest>
GX10_LANGFUSE_WORKER_DIGEST=<64-hex-digest>
```

Every image reference, including this one, must name its registry host. The
rootful host defines no unqualified-search registries, and Podman does not apply
short-name aliases to digested references, so `ubuntu/squid@sha256:...` is
refused while `docker.io/ubuntu/squid:...@sha256:...` pulls. Tags must be exact
releases (`langfuse/langfuse-worker:3.225.5`, never `:3`): the image-pins gate
re-resolves each tag against the registry and refuses to start when the tag has
moved away from the recorded digest, which a major-version tag does on every
upstream patch release. Bump the tag and the digest together, after review.

The image validation implementation must identify an approved **published**
Squid tag and prove it resolves to the configured digest. Do not insert an
arbitrary Squid digest to bypass the current missing-tag failure. Verify that
each reference is a `linux/arm64` image before any maintenance window:

```bash
skopeo inspect --format '{{.Digest}} {{.Os}}/{{.Architecture}}' docker://registry.example/namespace/image:tag
sudo podman pull registry.example/namespace/image:tag@sha256:<64-hex-digest>
sudo podman image inspect registry.example/namespace/image:tag@sha256:<64-hex-digest> --format '{{.Digest}} {{.Os}}/{{.Architecture}}'
```

## 5. Use the checked-in Podman runtime

This is source-controlled, not a host-only substitution. The following Podman
contract is already checked in and must be preserved as the runtime evolves:

| Surface | Required Podman change |
| --- | --- |
| `deploy/gx10/systemd/aca-gx10.service` | Rootful Podman start/stop and bounded explicit readiness polling; do not rely on a Compose `--wait` extension. |
| secret, proxy-policy, and OpenBao units | Remove `docker.service` dependencies and use the same Podman execution path. |
| `scripts/gx10/*.sh` | Replace `docker compose`, `docker run`, and `docker buildx` with a single wrapper, `podman run`, and `skopeo inspect`. |
| clean-stack/recovery gates | Preserve real restart, health, and persistence evidence under Podman. |

Do **not** use `podman-docker` as the production answer. It hides incompatible
Buildx and Compose semantics, which can make a validation appear successful
without proving the intended behavior.

### 5.1 One wrapper, no implicit provider

The checked-in `/opt/aca/scripts/gx10/podman-compose.sh` is the only Compose
entry point:

```bash
#!/usr/bin/env bash
set -euo pipefail
exec /usr/bin/podman-compose -p aca-gx10 -f /opt/aca/docker-compose.gx10.yml "$@"
```

Every GX-10 unit and script uses this wrapper. It must not read secrets or open
a shell. After image policy and rendered secrets exist, prove the selected `podman-compose` version can render the current
networks, bind mounts, health checks, and environment files:

```bash
cd /opt/aca
sudo scripts/gx10/podman-compose.sh config >/run/aca/gx10/rendered-compose.yml
sudo chmod 0600 /run/aca/gx10/rendered-compose.yml
```

The runtime calls `podman-runtime.sh up`, which recreates every container
except OpenBao (Podman stores `depends_on` by container ID, so a stack that was partially
recreated cannot be started incrementally; all state lives under `/srv/aca`),
starts the infrastructure services and waits for their health, runs
`alembic upgrade head` from a throwaway `api` container, then creates the
application roles and polls every required container's health with a bounded
timeout. Never replace that readiness proof with sleeps.

### 5.2 Convert units and verify them

Copy the reviewed units; do not hand-edit substitutes outside version control:

```bash
sudo install -m 0644 /opt/aca/deploy/gx10/systemd/aca-gx10*.service /etc/systemd/system/
sudo install -m 0644 /opt/aca/deploy/gx10/systemd/aca-gx10*.timer /etc/systemd/system/
sudo systemd-analyze verify /etc/systemd/system/aca-gx10*.service
sudo rg -n '\bdocker\b' /etc/systemd/system/aca-gx10*.service /etc/systemd/system/aca-gx10*.timer && exit 1 || true
sudo systemctl daemon-reload
```

Preserve `LoadCredential=`, `UMask=0077`, `ProtectSystem=`,
`ReadWritePaths=`, and `NoNewPrivileges=`. Quadlet is acceptable only as a full
reviewed replacement: every network, volume, health dependency, secret, and
restart behavior must be carried over. Do not mix a partial Quadlet conversion
with a Compose-managed production stack.

Rootful Podman runs in the credential-free
`aca-gx10-openbao-container.service`. The provisioning and secret-rendering
units depend on it but never invoke Podman themselves, so they retain
`ProtectSystem=strict` without exposing Podman's graph, Libpod, Netavark, or
runtime namespace paths inside credential-bearing processes. The credential-free container unit uses the same minimal systemd boundary as
the main rootful Podman runtime. `ProtectHome` and `ProtectSystem` are not
compatible with image extraction because container layers legitimately contain
`/home`, `/usr`, and other root-level paths. A fail-closed post-start check
requires the OpenBao container to exist and be running before provisioning.

The proxy carries no destination allow-list. This host ingests articles,
feeds, and videos from wherever a newsletter or a user link points, so the set
of reachable hosts cannot be enumerated in advance. What it does enforce is
the part that holds regardless: only an authenticated container may leave at
all, only over TLS on 443, and never toward this machine, the container
networks, the LAN, or a cloud metadata address. A link out of a feed is
attacker-influenced input, so that last rule is the one doing the security
work, and it is checked after name resolution. Plain `http://` sources stay
blocked, since the policy permits `CONNECT` only.

Langfuse's project data retention is an enterprise feature. This deployment
runs the open-source edition, so nothing upstream deletes traces,
observations, or their object-storage blobs on a schedule, and setting
`LANGFUSE_INIT_PROJECT_RETENTION` does nothing here. Left alone, ClickHouse
and MinIO grow for as long as the stack runs.

The worker therefore prunes the trace store itself. Every role runs the
maintenance loop and a Postgres advisory lock elects one of them, which then
walks Langfuse's public API once a day and deletes everything past
`langfuse_trace_retention_days` (30 on this host). Going through the API is
the point: one trace is rows in ClickHouse plus raw event blobs in object
storage, and a ClickHouse `TTL` would expire the rows while orphaning the
blobs forever, so the bucket would keep growing while the UI showed nothing.
The delete endpoint enqueues a job that clears both.

The pruner walks the expired window oldest-first with a timestamp cursor and
never asks for a page number. That is not a style choice: the API turns
`page=N` into a ClickHouse `OFFSET`, so each successive page reads and
discards everything before it, and a walk across a large trace store
eventually exceeds the server's query budget. Langfuse answers that with
HTTP 422 and the message "Request timed out", which reads like a bad request
and is not one -- the first live run of this pruner died that way at a depth
no test reached. A cursor keeps every request the same cost however deep the
run goes.

A cursor alone was still not enough. With the upper bound left at the cutoff
each query spanned weeks, and the endpoint aborted again with the same 422 --
this time saying what it wanted: "narrow your request by adding more specific
filters (e.g., a shorter date range)". So the expired period is swept as a
series of narrow slices, one day wide on this host, and a slice that still
trips the limit is halved and retried down to five minutes. The run tunes
itself to what the server will serve rather than to a width guessed in
advance. Because there is no cheap way to ask where history begins,
`langfuse_trace_retention_lookback_days` bounds how far back a sweep starts;
a trace older than that is left alone.

Two details follow from the cursor. `fromTimestamp` is inclusive, so the
boundary trace is re-read on the next batch and filtered out by the per-run
set: one duplicated row per batch buys never skipping one. And when a batch
comes back full with nothing new in it, a cluster of identical timestamps is
straddling the edge, so the window widens (up to the API's limit of 100)
before the cursor steps past -- stepping first would silently drop the rest
of the cluster. Deletion is asynchronous and a deleted trace stays listed
until the Langfuse worker drains its queue, which the same set absorbs.

Each run stops at `langfuse_trace_retention_max_deletes_per_run`, so a first
prune against a large backlog is bounded and the next run continues. A 422
mid-run is treated as load rather than failure: the run stops, keeps what it
already deleted, and reports why.

Run it by hand with `aca telemetry prune-traces`, which counts without
deleting unless given `--apply`, and takes `--older-than-days` for a one-off
aggressive prune. That command is the same code the timer runs -- the only
way to exercise a daily tick without waiting a day. A prune only reaches
traces past the window; reclaiming space from traces newer than that means
rebuilding Langfuse's three data directories, which headless initialisation
repopulates from the seeded project identity.

Backup freshness is evaluated every fifteen minutes, not on the five-second
alert pulse. Each evaluation is a traced operation, and at the pulse rate it
produced 251,438 spans named `operation.alert.backup_freshness` against single
digits for every other span on the host: that is what filled 39GB of
ClickHouse and 4.9GB of object storage on a stack that had run one ingest. The
question covers the last 48 hours, so fifteen minutes still notices a stale
backup long before the window closes.

A component is produced, encrypted, and stored in memory, so a store costs
about twice its size in RAM while it is copied. The 39GB ClickHouse component
was killed by the OOM killer and took the five artifacts beside it down with
it. A component larger than `MAX_COMPONENT_BYTES` now fails on its own and
lets the rest of the run finish. Streaming the pipeline is the real fix and is
not done.

The backup keeps a bounded number of generations, stated on the unit's
command line as `--keep-generations`. Nothing pruned before it, and the output
directory reached 112GB in five days on a 916GB disk. Pruning runs only after
a successful backup, removes whole generations, never the newest, and touches
only artifacts the backup itself wrote. Only complete generations count: a
failed run's leftovers never push out a backup that restores, and they go once
they are older than the oldest generation kept. The host keeps three; the
off-site bucket holds the longer history. The quota is the backstop beneath it:
it now counts what is already stored, so a directory that outgrows its limit
fails the backup loudly instead of filling the disk.

The role readiness probe checks local dependencies and configuration only.
It used to finish by fetching `https://api.github.com` through the proxy, once
per role every ten seconds against a five-second timeout, and all four roles
flapped between healthy and unhealthy roughly half the time while nothing was
wrong with them. Squid's own healthcheck already performs that handshake, and
`squid:3128` is among the probe's dependencies, so an egress outage still
marks the roles unready. The probe also spends a budget smaller than the
healthcheck timeout: a probe that cannot answer in time is a failing probe,
whatever the reason.

The backup freezes a filesystem-copied store rather than stopping it.
Stopping was the original design and could not work: those services carry
`restart: on-failure:5`, so Podman brought ClickHouse back up 0.45 seconds
after the stop and `tar` exited with "file changed as we read it". `podman
pause` emits no "died" event, so no restart policy fires and nothing races the
copy. The artifact is crash-consistent rather than clean-shutdown consistent,
the same guarantee a filesystem snapshot gives, and both ClickHouse and MinIO
recover from it. The store is thawed even when the copy fails or is
interrupted, because a store left frozen is an outage. The unit's
`ExecStopPost=` runs `component.sh thaw` as the last resort, for a run that was
killed before it could clean up.

`git pull` updates `/opt/aca` and never `/etc/systemd/system`, so a changed
unit takes effect only after `sudo make -C /opt/aca/deploy/gx10 install`,
which reinstalls, verifies, and reloads. Timers fire the storage, backup, and
restore-drill units directly, so nothing else would reinstall them: each now
refuses to run when its installed copy differs from the reviewed one, naming
that command. Three backup runs failed in a row against fixes already sitting
on disk before this check existed.

Those units run with `ProtectSystem=full`, not `strict`. Each drives rootful
Podman, which writes container state under `/var/lib/containers` and `/run`,
and `strict` mounts the whole hierarchy read-only: every backup component that
touches a container failed while the one that only tars a directory succeeded.
They also use `KillMode=process`, because a store stopped for a consistent
copy is restarted by the same script, and the restarted container's `conmon`
lands in the unit's cgroup where a oneshot's default kill would take it down
again. When a component does fail, the reason is logged: the manifest carries
only a diagnostic code, so the command's exit status and a bounded, masked
tail of its stderr go to the journal.

The same three units reach the application database at its fixed stateful
address, `10.89.0.251`, through `EnvironmentFile=/run/aca/gx10/host-maintenance.env`.
Each reserves its operation in that database before doing any work, and the
host resolves no container names, so the container-side URL naming
`app-postgres` is useless there and nothing is published to the host. The
secret renderer writes that file by rewriting the host of the credentials it
already holds, and refuses outright if the stored URL does not name
`app-postgres`, rather than guess a route the unit cannot reach.

Host-side units that run `/opt/aca/.venv/bin/python` use
`ProtectHome=read-only` rather than `yes`. That interpreter is a symlink into
uv's install under `/root`, and `ProtectHome=yes` empties `/root` for the
unit, so the exec fails with `203/EXEC` before any code runs. The unit then
reports a failure with nothing in its journal to explain it, which is how the
storage monitor, the backup, and the restore drill all sat failing once a
minute. `read-only` keeps `/home` and `/root` unwritable and the interpreter
reachable.

Several containers bind-mount single files from `/opt/aca` (`openbao.hcl`,
`squid.conf`, the Caddyfile, and the two readiness scripts). `git pull` writes a changed file as a new inode, but a running
container keeps the inode it mounted, so it continues to execute the old
content. After pulling a change to any bind-mounted file, remove the affected
container and let its unit recreate it, for example
`sudo podman rm -f aca-gx10_squid_1` before restarting
`aca-gx10-proxy-policy.service`.

Both Langfuse processes bind whatever `HOSTNAME` holds, and Podman sets that
variable to the container id. Left alone, each one serves other containers
normally while refusing its own healthcheck on `127.0.0.1`, so the runtime
waits the full timeout and fails against a service whose log says it is
ready. The overlay sets `HOSTNAME=0.0.0.0` on both. When a wait does fail, the
runtime prints the last probe attempts with their exit code and output: the
health log lives in the container and the next start's sweep destroys it.

A failed start leaves its containers in place. systemd skips `ExecStop` for a
`oneshot` whose `ExecStart` failed, so the unit runs with `KillMode=process`
rather than let the default cgroup kill SIGTERM every `conmon` and wait out
`TimeoutStopSec` for the ones that ignore it. Inspect the wreckage with
`podman ps -a` and `podman logs`; the next `make start` sweeps it away.

The application database runs the ParadeDB image, which is the same PostgreSQL
17.11 server with pgvector and pg_search compiled in. The schema's first
migration creates the `vector` extension, and the stock image has no such
extension to create. Both libraries need preloading and the image writes that
line only when `initdb` runs, so the overlay passes
`shared_preload_libraries=pg_search,pg_cron,pg_stat_statements` on the command
line; that covers a cluster the stock image initialised as well as a fresh
one. Keep `pg_cron` in the list: the image bootstraps that extension on a
first-time init and fails without it. Langfuse keeps the stock image, since it
owns its own schema and needs no extension.

`aca-gx10-openbao-container.service` stays `active (exited)` after success on
purpose: the container's `conmon` lives in the unit's cgroup, and systemd
terminates that cgroup the moment a `oneshot` goes inactive, which stops
OpenBao. The runtime's sweep can remove the container while the unit stays
active, and a latched unit is not re-run by its dependents, so `make secrets`,
`make provision`, and `make start` restart it explicitly first. The runtime
never removes or recreates OpenBao: its healthcheck reports sealed as
unhealthy and nothing after the secrets chain holds the unseal key, so the
runtime refuses to start if OpenBao is missing, stopped, or was created from
an older overlay, naming `make secrets` as the fix. That unit recreates a
stale OpenBao itself, before any dependent exists. Its start is idempotent, so
that restart is a no-op when OpenBao already runs inside the runtime.

That staleness check compares podman-compose's config hash, which covers the
whole merged document, so editing `docker-compose.gx10.yml` at all marks every
container stale. The check runs whatever state the container is in, and that
detail is the whole point: `systemctl restart` kills the unit's cgroup and
with it the container, so `ExecStart` nearly always meets an *exited* OpenBao.
A check that only looked at a running container would never fire, OpenBao
would keep its old hash forever, and the runtime's refusal could not be
cleared by `make secrets`, `make start`, or anything else. If the hash probe
itself returns nothing, both the unit and the runtime say so in those words
and leave the container alone rather than treating silence as staleness.

## 6. OpenBao, secrets, and network policy

The public origin has no default. Create `/etc/aca/gx10-public.env` (root,
`0600`) with the https origin operators will browse, for example:

```text
GX10_PUBLIC_ORIGIN=https://gx10.home.arpa
```

The application refuses a Langfuse public URL whose host is `localhost`,
`.local`, or `.internal`, and the secrets renderer enforces the same rule, so
pick a name outside those suffixes (`home.arpa` is reserved for exactly this).
Re-run `make secrets` after changing it.

No service publishes a host port. Caddy holds the fixed address `10.89.1.250`
on the declared `10.89.1.0/24` application subnet and listens on 443 there.
Map the host of `GX10_PUBLIC_ORIGIN` to that address in `/etc/hosts` on the
GX-10 host (for example `10.89.1.250 gx10.home.arpa`) and open
`https://gx10.home.arpa/`; from another machine, tunnel with
`ssh -L 8443:10.89.1.250:443 gx10` and map the name to `127.0.0.1` locally.

### Web app on your own devices

The application image contains the web app, and the API serves it. To open it
from any device on the tailnet, run this once on the GX-10 host:

```bash
sudo tailscale serve --bg http://10.89.1.250:8080
tailscale serve status        # prints the https://<host>.<tailnet>.ts.net address
```

Tailscale needs **HTTPS certificates** enabled once per tailnet (admin console,
DNS page). The setting survives reboots and updates; undo it with
`sudo tailscale serve --https=443 off`. Never use `tailscale funnel`: it
publishes the address to the internet.

Port 8080 is a second Caddy listener on the same fixed bridge address. It is
plain HTTP because Tailscale already ended TLS and the last hop stays on this
host. Two things guard it:

1. **Tailscale.** Caddy only answers requests that `tailscale serve` marked with
   a signed-in user (`Tailscale-User-Login`), so there is no Caddy password
   here. Tagged devices have no user and get a 403. Anyone you add to the
   tailnet, or share this machine with, can reach the app's login page unless
   your Tailscale access rules say otherwise. So can programs on the GX-10
   host itself.
2. **The app's own login:** the `app_secret_key` value of
   `secret/newsletter/gx10/runtime`. It also signs the session cookies, so
   changing it signs every device out. Keep it in a password manager.

A session lasts seven days and renews with use. Langfuse is not served on this
address, because its login only works on `GX10_PUBLIC_ORIGIN`.

OpenBao publishes no host port. The stateful network is `internal: true`, and
netavark installs no port-forwarding rules for internal networks; Podman still
binds the published host port as a reservation and hands that socket to
`conmon`, so a loopback publish accepts TCP and then hangs with no reply. The
service instead holds the fixed address `10.89.0.250` on the declared
`10.89.0.0/24` stateful subnet, and the provisioning, secrets, and backup
units dial `http://10.89.0.250:8200/v1` directly over the bridge. Host-local
processes can reach it because the host owns the bridge gateway; nothing else
can, because the network has no forwarding rules. Containers keep resolving
the `openbao` alias.

Create `/etc/aca/gx10/bao-seed.json` from an offline secret-generation process
and install it mode `0600`. It contains `runtime`, `operator`, `proxy`, and
`backup` objects. The checked-in ceremony validates distinct database passwords,
safe 32+ character Redis/proxy credentials, a real bcrypt Caddy hash, release
and authority values, and an active plus retained `age` recipient/identity set.

`runtime.authority_fingerprint` is not random. It is the SHA-256 of the
application database's `host:port/name`, and the worker refuses every job if it
differs:

```bash
printf '%s' 'app-postgres:5432/newsletters' | sha256sum   # use your database_url's values
```

After the first start, record the gx-10 as the database's owner. Until then the
worker refuses every job:

```bash
sudo podman exec aca-gx10_worker_1 aca manage activate-ownership           # check only
sudo podman exec aca-gx10_worker_1 aca manage activate-ownership --apply
```

For self-hosted Langfuse, the `runtime` object must also contain stable
`langfuse_init_org_id`, `langfuse_init_org_name`, `langfuse_init_project_id`,
`langfuse_init_project_name`, `langfuse_init_user_email`,
`langfuse_init_user_name`, and a 32+ character
`langfuse_init_user_password`. The renderer supplies these along with the
seeded public/secret API keys to Langfuse headless initialization, so the
application keys always belong to a real local Langfuse project. Treat the
initial user password as a password-manager record; never print it or add it
to a command line.

```bash
