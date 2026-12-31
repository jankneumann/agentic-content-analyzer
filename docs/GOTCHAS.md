# Critical Gotchas

Things that will bite you if ignored. Organized by area.

## Database & Migrations

| Issue | Solution |
|-------|----------|
| SQLAlchemy duplicate indexes | Don't use `index=True` AND explicit `Index()` with same name |
| Test DB fails on second run | Fixtures must drop tables before creating (handles interrupted runs) |
| Alembic migrations not idempotent | Use `IF EXISTS` for drops; check `information_schema` before FK operations |
| Model-schema drift breaks migrations | Don't assume columns exist in DB; check before creating FK constraints |
| Alembic multiple heads block `upgrade head` | Run `alembic heads` to detect; fix with `alembic merge heads -m "..."` or use `alembic upgrade heads` (plural) |
| PG enum + Python StrEnum mismatch | Adding to Python `StrEnum` requires `ALTER TYPE ... ADD VALUE` migration; without it PG throws `InvalidTextRepresentation` |
| AI-generated migration revision IDs collide | Models pick patterned IDs like `a1b2c3d4e5f6` — small pattern space causes duplicates. Always use `alembic revision` (random hash) or `python -c "import secrets; print(secrets.token_hex(6))"` |
| Migrations create existing tables | Make idempotent: check `information_schema.tables` before `create_table` |
| Cloud DB has no tables | Supabase/Neon start empty; run `alembic upgrade head` against production |
| `db.rollback()` inside a per-item loop | In SQLAlchemy 2 it discards the whole transaction, not just the failed item or the open savepoint, while counters still include the lost rows. Wrap each item in `with db.begin_nested():` and let the exception leave the block |
| `autoflush=False` + dedup loop | `db.add()` without `db.flush()` leaves rows invisible to subsequent SELECTs; cross-feed duplicates pass dedup then collide on unique constraint at commit |
| pgvector not mapped in ORM | `DocumentChunk.embedding` and `search_vector` are NOT SQLAlchemy columns — access via raw SQL only. `embedding_provider`/`embedding_model` ARE mapped |
| asyncpg infers `$n` type from the column, not your Pydantic bound | Most `id` columns are `int4` (`contents`, `summaries`, `digests`, …); only `pgqueuer_jobs`, `audit_log`, `content_reconciliation_actions`, `obsidian_ingest_*`, `filter_feedback_events` are `bigint`. In `WHERE c.id > $1`, Postgres types `$1` as `int4`, so a contract declaring `maximum: 9223372036854775807` gets an `asyncpg.DataError` on the wire — laundered into an opaque 422 "Invalid parameter value" — instead of a field-level validation error. Declare `2147483647` for any `int4`-backed id or cursor. Check the column with `\d <table>` before picking a bound |

## Database Providers

| Issue | Solution |
|-------|----------|
| DATABASE_PROVIDER required for cloud | Must explicitly set `DATABASE_PROVIDER=supabase` or `neon` |
| `DATABASE_URL` doesn't override profile-resolved DB | When `DATABASE_PROVIDER` is set, the matching `<PROVIDER>_DATABASE_URL` is checked **first** and only falls through to `DATABASE_URL` if unset. To target a specific DB ad-hoc, set the prefixed form (e.g., `LOCAL_DATABASE_URL=…` for `DATABASE_PROVIDER=local`). See `Settings.get_effective_database_url()` and `docs/PROFILES.md` Database Provider Requirements. |
| Neon first connection slow | Scale-to-zero may take 2-5s to wake up; increase timeout |
| Supabase free tier IPv6 only | Direct connections use IPv6; use pooler if on IPv4-only network |
| Local Supabase needs SUPABASE_LOCAL | Set `SUPABASE_LOCAL=true` for auto-configured local endpoints |
| Local Supabase DB needs init scripts | `supabase/postgres` image requires roles (`supabase_admin`, `anon`, etc.) via `supabase/docker/init/` SQL scripts |
| Local Supabase storage IPv6 health check | Use `127.0.0.1` not `localhost` in wget health checks — Node.js binds IPv4 only but `wget` resolves to IPv6 `::1` |
| Local Supabase storage needs DB grants | `supabase_storage_admin` needs `GRANT CREATE ON DATABASE postgres` to run migrations |
| PostgREST container has no curl/wget | Use `bash -c 'echo -n > /dev/tcp/localhost/3000'` for health checks |
| Supabase Storage uses S3 API | Use `SUPABASE_ACCESS_KEY_ID`/`SUPABASE_SECRET_ACCESS_KEY`, NOT service role key |

## Railway Deployment

> **Railway is retired.** It hosted production until the October 2026 security
> incident; both Railway projects were deleted on 2026-11-15. Production runs on
> the gx-10: see [GX-10 Handoff](GX10_HANDOFF.md) and the [update runbook](runbooks/gx10-update.md).
> These gotchas still apply to anyone running the `railway` configuration; nothing
> of ours is deployed there.

| Issue | Solution |
|-------|----------|
| Railway custom image build slow | Use GHCR pre-built image; Rust extensions take ~20 min to compile |
| Railway MinIO auto-discovery | Set `RAILWAY_PUBLIC_DOMAIN` or explicit `RAILWAY_MINIO_ENDPOINT` |
| Same gx-10 job succeeds, then fails with `oauth_unavailable` or a missing key | The worker, scheduler and maintenance containers all run `src.worker`, but only the worker gets provider keys and source credentials. Only `GX10_PROCESS_ROLE=worker` (or no role, off the gx-10) may claim jobs; the other two run maintenance ticks. An operation's `latest_attempt.service_name` shows which container ran it |
| A new setting works locally but not on the gx-10 | The containers get only what `deploy/gx10/openbao/render-secrets.sh` writes, not every line of `/etc/aca/gx10-public.env`. Add the setting there, to `worker.env` if only jobs read it (example: `NEWS_ORIGINALS_PER_DAY`), or give it a value in `profiles/gx10.yaml`. |
| A library ignores `HTTPS_PROXY` | gx-10 app containers reach the internet only through Squid, so a client that skips the proxy fails with `Network is unreachable`. `httpx`, `requests` and `feedparser` honour the variables. `httplib2` (Gmail, YouTube) needs `PySocks` installed and otherwise ignores them silently; `aiohttp` needs `trust_env=True`; gRPC (`xai-sdk`) reads only lowercase names, so `proxy.env` sets `grpc_proxy`; `trafilatura.fetch_url` can't use an HTTP proxy at all, so fetch with `httpx` and pass it the bytes. Don't set a lowercase `http_proxy`: trafilatura treats it as SOCKS |
| Railway PORT is dynamic | Use `${PORT:-8000}` in shell form CMD; never hardcode port in Dockerfile |
| Railway extension version pinning | Pin git tags in Dockerfile (e.g., `--branch v0.7.4`); unpinned builds break on pgrx mismatches |
| Railway volumes not persistent by default | Attach a volume in Railway dashboard; without it, data lost on redeploy |
| Railway Hobby plan connection limits | Use `pool_size=3`, `max_overflow=2`; exceeding causes connection errors |
| Braintrust extra in Dockerfile | Must add `--extra braintrust` to `uv sync` in Dockerfile; without it `import braintrust` fails silently |
| ParadeDB `listen_addresses` on Railway | Must include `listen_addresses = '*'` in custom `postgresql.conf`. The `POSTGRES_LISTEN_ADDRESSES` env var only works with the default Docker entrypoint-generated config; using `-c config_file=...` (CMD override) bypasses it entirely. Without this, PG listens only on localhost — private network traffic via `.railway.internal` is **refused**. |
| ParadeDB SSL on Railway private network | Append `?sslmode=disable` to `DATABASE_URL` when using `.railway.internal` hostnames. Railway's private network does not terminate TLS — the DB driver's default SSL handshake **hangs until timeout**. |
| ParadeDB volume mount path | Mount persistent volume at `/var/lib/postgresql/data` and set `PGDATA=/var/lib/postgresql/data/pgdata`. Railway creates `lost+found` at the mount root (ext4 filesystem) — PG refuses to init into a non-empty directory. The `PGDATA` subdirectory avoids this. |


### The pg_cron backup never produced a backup

`railway/postgres/init-backup-job.sql` schedules a pg_cron job that pipes
`pg_dump -Fc` into `mc pipe`. It has **never produced a backup**, and could not
have. Four independent blockers, any one of which is fatal:

1. **`MINIO_ENDPOINT` is never set for the Postgres service.** It appears in no
   `railway.toml`, `docker-compose*.yml`, or `railway/` file outside the backup
   scripts themselves, so `railway/postgres/00-set-backup-gucs.sh:11-14` takes its
   early exit and writes no GUCs.
2. **The job body then self-skips.** `init-backup-job.sql:55-58` —
   `IF minio_ep IS NULL THEN RAISE NOTICE ... RETURN`.
3. **`mc` is not installed in the image.** `railway/postgres/Dockerfile` has zero
   `RUN` lines; it only `COPY`s config onto `paradedb/paradedb`. A Postgres image
   does not ship the MinIO client, so `COPY TO PROGRAM 'mc alias set ...'` could
   only ever fail.
4. **The GUC mechanism is unsupported on the target platform** — see
   "pg_cron + Railway managed PG" below. The chosen mechanism was already
   documented in-repo as restricted.

The watchdog could not have caught it either: the check was gated on
`database_provider == "railway"`, inspected `cron.job_run_details` for a job that
never succeeded, and a stale result was non-gating with no alert emission on that
path at all.

**What this cost:** the project believed it had backups for as long as this
existed. The lesson generalises past this one job — *a scheduled job that is
never observed to have produced its artifact is not a backup*. Freshness is now
derived from a manifest written by the process that takes the backup, and an
alert fires when it goes stale.

**Status:** `railway/postgres/**` is deliberately NOT touched by
`add-gx10-backup-scheme` (design D1) — `verify-production-paradedb-langfuse` edits
those files and treats the current arrangement as a precondition for its DB image
cutover. Retiring the dead job is a follow-up for that change, on its own
schedule. The working backup is `aca backup run` on the host; see
[BACKUP_RESTORE.md](./BACKUP_RESTORE.md).

### `railway_backup_schedule` and `railway_backup_retention_days` are inert

Both settings exist on `Settings`, are documented, and have **no Python consumer
whatsoever**. They were shadowed by the shell script's own, differently-named env
vars (`BACKUP_BUCKET`, `BACKUP_RETENTION_DAYS`), so changing them changed nothing.

They read as live configuration and are not, which is how a dead backup stayed
invisible for as long as it did. Their real replacements:

| Inert setting | What actually controls it now |
|---|---|
| `railway_backup_schedule` | `OnCalendar=` in `deploy/backup/aca-backup.timer` |
| `railway_backup_retention_days` | Backup-target lifecycle rules, from `deploy/backup/retention.yaml` |

`railway_backup_enabled` and `railway_backup_staleness_hours` are different: they
map forward onto `backup_monitoring_enabled` and `backup_staleness_hours` and
still work.

## Python & Pydantic

| Issue | Solution |
|-------|----------|
| datetime.utcnow() is deprecated | Use `datetime.now(UTC)` instead (Python 3.12+) |
| feedparser dates are naive | Always add `tzinfo=UTC` when converting `published_parsed` |
| mypy + SQLAlchemy stubs | Don't install `sqlalchemy-stubs` - conflicts with 2.0 |
| Settings tests pick up .env | Pass `_env_file=None` to `Settings()` to isolate tests |
| Pydantic property vs field conflict | Don't make a property with same name as a field in Pydantic models |

## Profiles & Secrets

| Issue | Solution |
|-------|----------|
| Profile not loading | Ensure `PROFILE` env var is set; profiles live in `profiles/` directory |
| Profile validation errors | Run `aca profile validate <name>` to see all errors |
| Secrets not interpolating | Check `.secrets.yaml` exists and key names match `${VAR}` references |
| Profile inheritance cycles | Profiles cannot extend themselves or form circular `extends` chains |
| Profile provider vs settings collision | `providers.*` must be authoritative; don't add `*_provider` keys in `settings.*` sections of child profiles |
| `.secrets.yaml` uses YAML syntax | Must use `:` not `=`; `KEY=value` silently parses as a string instead of a key-value pair |
| `.secrets.yaml` needs profile active | Without `PROFILE` env var, `.secrets.yaml` is never read; secrets only flow via `${VAR}` in profiles |
| New secrets need `base.yaml` wiring | Add `${VAR:-}` reference in `profiles/base.yaml` under the appropriate settings section |
| Rotating secret read from `settings` never rotates | `get_settings()` is built once behind `lru_cache`, so `settings.substack_session_cookie` (or `x_auth_token`/`x_ct0`) keeps the boot-time value for the life of the worker. Read browser-session cookies through `get_credential_provider().get(name)` (`src/config/credentials.py`), which checks the live OpenBao cache first on every call; after writing a new value, call `provider.apply_local_write(values, saved_at=...)` with the sink's exact `saved_at` |
| KV v2 writes clobber sibling keys | `hvac` `kv.v2.create_or_update_secret` replaces the WHOLE secret at `secret/newsletter`, deleting the LLM keys stored beside a cookie. `kv.v2.patch()` is no fix: hvac implements it as `read_secret_version` + `create_or_update_secret`, which needs `read` (the workstation AppRole lacks it) and is still a full-document write. Write through `BaoSink` (`src/cli/secret_sinks.py`), which sends a server-side `PATCH` with `application/merge-patch+json` and never creates the path. `create_or_update` is allowed only in `scripts/bao_seed_newsletter.py` |

## Auth & Security

| Issue | Solution |
|-------|----------|
| Prompt/settings API returns 500 | Must set `ADMIN_API_KEY` env var (or in `.secrets.yaml` with profile); fail-secure design blocks access when unconfigured |
| Prompt API auth header is `X-Admin-Key` | NOT `X-Admin-API-Key` or `Authorization` — defined in `src/api/dependencies.py:9` as `APIKeyHeader(name="X-Admin-Key")` |
| `APP_SECRET_KEY` is the login password | Used directly for `secrets.compare_digest()` against user input AND as HMAC input for JWT signing key derivation |
| Auth: middleware + route dependency double-check | `AuthMiddleware` and `verify_admin_key` both verify session cookies AND X-Admin-Key — defense-in-depth, not conflicting |
| Auth: Invalid X-Admin-Key returns 403 (not 401) | Middleware distinguishes invalid keys (403 Forbidden) from missing auth (401 Unauthorized). Spec requires this for all environments |
| `ENDPOINT_AUTH_MAP` in `dependencies.py` | Documentation-only constant — lists all routes and their auth requirements. Auth enforced by `AuthMiddleware` + `verify_admin_key` dependency |
| Production CORS returns empty list | When `ENVIRONMENT=production` and `ALLOWED_ORIGINS` is dev defaults (localhost), `get_allowed_origins_list()` returns `[]` — must set explicit origins |
| `OPTIONS /api/v1/... → 400` in logs | Starlette's CORSMiddleware rejects preflight with 400 (not 401) when origin isn't in `ALLOWED_ORIGINS` — see [MOBILE_DEPLOYMENT.md § Diagnosing cross-origin failures](MOBILE_DEPLOYMENT.md#diagnosing-cross-origin-failures-from-backend-logs) |
| Cross-origin login drops cookie | Cookie set on `POST /auth/login` but next request is 401 — must set `AUTH_COOKIE_CROSS_ORIGIN=true` on backend so cookie gets `SameSite=None; Secure` (`src/api/auth_routes.py:113-123`) |
| Production startup warns (doesn't fail) | Missing `ADMIN_API_KEY` or dev CORS in production logs warnings but does NOT prevent startup — intentional per design |
| Upload magic bytes validation | File uploads are validated against `FILE_SIGNATURES` mapping in `upload_routes.py` — mismatched extensions return 415 |
| Upload MIME cross-check | Client `Content-Type` is validated against `EXTENSION_MIME_MAP` — `application/octet-stream` and `None` bypass the check |
| gitleaks pre-commit blocks commit | Check `.gitleaks.toml` allowlist; add path or regex exception for intentional test fixtures |
| X web bearer token looks like a leaked secret | `X_WEB_BEARER_TOKEN` in `src/ingestion/x_web.py` is the PUBLIC client identifier from x.com's JavaScript bundle, identical for every user and useless without the session cookies. Both halves of the wrapped literal are allowlisted in `.gitleaks.toml` with that explanation; do not split or obfuscate it to dodge the scanner, and never allowlist a real cookie |
| Security headers break iframe embedding | `X-Frame-Options: DENY` prevents embedding; if embedding needed, switch to CSP `frame-ancestors` directive |

## API Routes

| Issue | Solution |
|-------|----------|
| FastAPI route ordering: `/{id}` shadows static paths | Define static routes (`/pricing/status`) BEFORE dynamic routes (`/{model_id}`) — FastAPI matches in definition order and `{model_id}` captures any string including "pricing" |
| String-level YAML editing offset drift | When applying multiple replacements to file content, collect `(start, end, new_text)` tuples and apply in **reverse offset order** — forward-order replacements shift subsequent offsets |
| NUL bytes are rejected at the boundary, not per-driver | `NulByteGuardMiddleware` 422s any NUL in the path, query, **or JSON body**. Do not add per-driver handlers: psycopg2 raises a bare `ValueError` (unmapped → 500) while asyncpg raises `UntranslatableCharacterError` (a `DataError` → 422), so handler-side fixes need one per quirk. Body inspection is JSON-only — multipart file bytes may legitimately contain NUL. See `src/api/middleware/nul_byte_guard.py` |
| A 5xx is a claim about *your* health | Two halves of one rule. **Don't invent a cause you haven't established**: never map a blanket `except Exception` to 502/503/504: use them only for exceptions that prove it (scope the `try` to the provider call, or raise a dedicated type like `KBQAProviderError`), and let everything else reach the global handlers — `DataError` → 422, unknown → 500. **Don't call a settled condition transient**: see the `503`-for-a-disabled-feature row below. Both mislabels point triage at the wrong subsystem and tell clients to retry something that is fine |
| `503` for a disabled feature fails the fuzz contract | `tests/contract/test_fuzz.py` asserts schema-valid input never yields `>= 500`. A feature switched off by server config, or a resource that only exists in one deployment class, is not a transient outage. Use `409` when only the requested *mode* conflicts with server policy (`reconcile-content` with `apply=true`), and `404` when the resource does not exist in this deployment at all (`workflow-alert-verification-context` outside verified staging, `otel_proxy_routes` with OTel off) |

## Testing

| Issue | Solution |
|-------|----------|
| Auth: Secure cookies + TestClient | TestClient defaults to `http://testserver` — secure cookies are not sent back. Use `base_url="https://testserver"` in production fixtures |
| Auth: Cookie header dropped on redirect | httpx regenerates `Cookie` headers from its cookie jar on redirect — manually set `Cookie` headers are lost. Use trailing-slash URLs in tests to avoid 307 redirects |
| Worktree test DB naming | Each worktree auto-creates `newsletters_test_<worktree>` (sanitized, max 63 chars). `TEST_DATABASE_URL` env var overrides. Use `make test-clean` to drop all worktree test DBs |
| Test DB auto-created by conftest | Session-scoped fixtures auto-create via admin connection to `postgres` DB. No `make test-setup` needed for PG (still needed for Neo4j) |
| Contract tests excluded by default | `contract` marker excluded in `addopts` — run explicitly with `pytest tests/contract/ -m contract --no-cov` |
| Schemathesis NUL bytes are now a real 422 | Schemathesis draws NUL for free text in query params *and* JSON bodies; `NulByteGuardMiddleware` rejects both with 422, so contract tests no longer need to skip them. The draw is random and the corpus has no `derandomize`, so consecutive full runs explore disjoint input — one green run is not proof a NUL defect is gone |
| Contract test savepoints | `tests/contract/conftest.py` uses `begin_nested()` (SAVEPOINTs) so failed API calls don't abort the entire test transaction |
| Integration fixture env vars must use Settings | Use `get_settings()` not `os.getenv()` — fixtures must honor profile/secrets precedence chain |
| Hoverfly webserver mode has no capture | Default `docker-compose.yml` runs `-webserver` flag — no upstream to record. Must restart in proxy mode for capture (see `tests/integration/README.md`) |
| Hoverfly simulation reset between tests | `hoverfly` fixture auto-resets; tests that load simulations should not depend on prior test state |

## E2E Testing (Playwright)

| Issue | Solution |
|-------|----------|
| E2E tests need `--ignore-snapshots` | Default `test:e2e` script adds this flag; snapshot tests not used |
| E2E mock data must use snake_case | API responses use snake_case; mock factories in `fixtures/mock-data.ts` |
| E2E smoke tests need real backend | `pnpm test:e2e:smoke` requires backend running; excluded via `grepInvert: /@smoke/` |
| Import `test` from `../fixtures` | E2E tests must import custom `test` (not `@playwright/test`) for page objects and mocks |
| Playwright strict mode violations | Use `.first()`, `{ exact: true }`, or scope to parent (`.locator("main")`) when locators match multiple elements |
| Playwright route needs trailing `*` | Route patterns like `**/api/v1/items/*/nav` won't match query params; add trailing `*` |
| Mock data must include all array fields | Components accessing `obj.field.length` crash if `field` is undefined; include empty `[]` arrays |
| `getByText` matches substrings | `getByText("Content")` matches "Ingest Content" too; use `{ exact: true }` or `getByRole` |
| Sidebar text duplicates main content | Scope to `page.locator("main")` or `page.locator("aside")` to avoid matching both |
| VitePWA manifest not in dev mode | `/manifest.webmanifest` returns HTML in dev; manifest only generated in production builds |
| Route registration order is LIFO | Playwright matches last-registered route first; register specific routes after general ones |

## Frontend

| Issue | Solution |
|-------|----------|
| VITE_API_URL trailing slash | Causes double-slash (`//api/v1/`); strip with `.replace(/\/$/, "")` |
| CORS blocks cross-origin frontend | Set `ALLOWED_ORIGINS` env var on backend with frontend URL |
| Dialog `min-w-[600px]` breaks mobile | Use `md:min-w-[600px]` — CSS `min-width` overrides `max-width`, causing overflow |
| iOS status bar hides header | Apply `pt-[var(--safe-area-top)]` to AppShell root and fixed overlays |
| Fixed grid-cols-N in dialogs | Use responsive breakpoints: `grid-cols-2 md:grid-cols-4` |
| Tailwind v4 typography plugin overrides | Plugin styles are unlayered; custom `.prose` overrides must be OUTSIDE `@layer` blocks to win cascade |
| Vite "Cannot find module" after dep upgrade | pnpm upgraded Vite (e.g., 7.3.0 → 7.3.2) but stale hard links or `.vite` cache reference old paths; fix with `pnpm install --force` + restart dev server (`make dev-stop && make dev-bg`) |

## Observability & Telemetry

| Issue | Solution |
|-------|----------|
| Telemetry mock patch target | Patch `src.telemetry.get_provider` (source module), NOT `src.services.llm_router.get_provider` — local imports aren't module attrs |
| Telemetry tests need anthropic_api_key | Pass `anthropic_api_key="test-key"` to `Settings(_env_file=None)` in observability tests |
| `logging.basicConfig()` only works once | OTel log bridge uses `addHandler()` directly — never call `basicConfig()` after `setup_logging()` |
| Log bridge needs both flags | Requires `OTEL_ENABLED=true` AND `OTEL_LOGS_ENABLED=true` — logs gate on the parent OTel flag |
| Export level != console level | `OTEL_LOGS_EXPORT_LEVEL` controls OTLP export only; `LOG_LEVEL` still controls console output |
| Frontend OTel needs backend OTel | `VITE_OTEL_ENABLED=true` requires `OTEL_ENABLED=true` on backend for OTLP proxy to accept traces |
| Frontend OTel is no-op by default | Zero overhead when disabled; OTel SDK dynamically imported only when `VITE_OTEL_ENABLED=true` |
| initTelemetry must run before React | Called at module scope in `__root.tsx` so fetch instrumentation is active before TanStack Query fires |
| Langfuse keys are auto-generated | First start Langfuse, create account, get keys from Settings -> API Keys |
| Langfuse self-hosted is resource-heavy | 6 services (PG, ClickHouse, Redis, MinIO, web, worker); use `make langfuse-up` only when needed |
| Langfuse uses Basic Auth for OTLP | `Authorization: Basic base64(public_key:secret_key)` — different from Opik/Braintrust auth |
| Langfuse port 3100 | Avoids conflict with web frontend (3000), Vite (5173), Opik (5174) |
| New failure code never reaches the alert | Widening `WorkflowAlertDiagnosticCode` (and the envelope schema enum) alone changes nothing: a failed operation's alert carries `operation_failed` plus the codes `_failed_ingestion_codes()` in `src/services/workflow_terminal_event_service.py` reads from the persisted ingestion result, and only codes the result sanitizer admits (`src/ingestion/result_sanitizer.py`) survive into that result. Add the code in all three places and prove it with an end-to-end emission test. `remediation_command` is set only for `credentials_missing`/`session_expired` via `SESSION_REFRESH_COMMANDS` in `src/ingestion/credential_failures.py` |
| Open-source Langfuse never deletes anything | Automated retention is enterprise-only ([discussion 7460](https://github.com/orgs/langfuse/discussions/7460)); `LANGFUSE_INIT_PROJECT_RETENTION` is parsed and discarded. A self-hosted stack grows forever unless something prunes it over the public API — `langfuse_trace_retention_enabled` plus the worker tick, or `aca telemetry prune-traces`. |
| Never expire Langfuse rows with a ClickHouse TTL | One trace is ClickHouse rows PLUS raw event blobs in object storage. A `TTL` expires the rows and orphans the blobs permanently: the UI goes quiet while the bucket keeps growing. Only `DELETE /api/public/traces` clears both. |
| The legacy Langfuse traces endpoint needs BOTH date bounds | A `fromTimestamp` cursor with no `toTimestamp` still spans weeks and 422s; the body literally asks for "a shorter date range". Sweep in narrow slices and halve on 422. The endpoint also self-describes as slow and points at `/api/public/v2/observations` — Cloud-only until OSS v4. |
| Langfuse 422 means ClickHouse, not a bad request | `withMiddlewares.ts` returns 422 with "Request timed out" when a query exceeds ClickHouse's resource budget. It reads like validation and is not: the same call succeeds against a smaller window. Never page the public API by `page=N` over a large store — that becomes an `OFFSET` and 422s at depth. Use a `fromTimestamp` cursor with `orderBy=timestamp.asc`. |
| Langfuse trace deletion is asynchronous | A deleted trace keeps coming back from `GET /api/public/traces` until the worker drains its queue. A loop that re-reads page 1 expecting it to shrink re-deletes the same IDs forever — page forward and track what you already asked to delete. |

## Ingestion Sources

| Issue | Solution |
|-------|----------|
| Podcast transcription needs STT key | Set `OPENAI_API_KEY` for Whisper; `transcribe: false` in source to skip |
| X search needs xAI API key | Set `XAI_API_KEY`; search prompt configurable via `aca prompts set pipeline.xsearch.search_prompt` |
| Perplexity search needs API key | Set `PERPLEXITY_API_KEY`; model defaults to `sonar`; search prompt configurable via `aca prompts set perplexity_search.search_prompt` |
| Scholar ingestion API key optional | Set `SEMANTIC_SCHOLAR_API_KEY` for higher rate limits (1-10 RPS vs ~20 req/min unauthenticated); free API, no key required for basic use |
| Perplexity uses OpenAI SDK | Zero new dependencies — `openai.OpenAI(base_url="https://api.perplexity.ai")` with `extra_body` for vendor params |
| WebSearchProvider lazy imports | Adapters use lazy imports in `__init__` and `search()` — mock at SOURCE module, not `src.services.web_search` |
| Crawl4AI Docker needs `--shm-size=1g` | Chromium crashes without shared memory; docker-compose sets `shm_size: '1g'` |
| `crawl4ai_enabled` defaults to `False` | Must explicitly enable via env var or profile; prevents accidental browser launches |
| Remote mode needs Docker running | `make crawl4ai-up` first; connection refused errors are fail-safe (returns Trafilatura result) |
| CacheMode string must match enum names | Valid values: `bypass`, `enabled`, `disabled`, `read_only`, `write_only` |
| Crawl4AI lazy import in converter | `get_settings()` imported inside `__init__` — patch at `src.config.settings.get_settings`, not the converter module |
| Ingestion service results differ from transport results | Ingestion services may use `IngestionResponse` internally, but external CLI, HTTP, and MCP workflow mutations return a durable `OperationHandle`. Observe completion and results through the operations surface; do not treat command acceptance as completed ingestion |
| `URLIngestResult` and legacy MCP URL shapes are removed | Use `IngestionResponse.details["content_id"]` + `details["duplicate"]` inside ingestion services. External consumers should call the typed tools in `src/mcp_tools/ingestion.py` and follow the returned `OperationHandle`; there is no supported flat `{content_id, status, duplicate, source}` compatibility envelope |
| `derive_status` helper for single-shot services | Services that don't aggregate `SourceFetchResult` lists (perplexity, xsearch, scholar-paper, arxiv-paper, files) call `derive_status(items_ingested, items_failed, errors)` from `src/ingestion/result.py`. `build_response_from_source_results` calls it internally — never duplicate the `if not has_failure: status="ok"; ...` block |

## Search & Embeddings

| Issue | Solution |
|-------|----------|
| Changing embedding provider | Use `aca manage switch-embeddings` — handles clearing, index rebuild, and backfill safely |
| Embedding provider asymmetry | Voyage/Cohere/local have different query vs document encoding — always pass `is_query=True` when embedding search queries |
| `embedding_trust_remote_code` | Defaults to `false` — must explicitly enable for instruction-tuned models like `gte-Qwen2-1.5B-instruct` |
| Embedding config mismatch | Startup warns if DB embeddings are from a different provider than configured — run `switch-embeddings` to fix |
| `index_content()` is fail-safe | Never raises exceptions — failures are logged. Content ingestion always succeeds even if search indexing fails |

## CI & Pre-commit

| Issue | Solution |
|-------|----------|
| pip-audit fails in CI | Check `pip-audit --desc on` locally; known advisories may need `--ignore-vuln` flag |
| CI fails at `uv export --locked` | CI installs exactly the versions in `uv.lock` (the Docker image runs the same lock), exporting them as constraints for `uv pip install --system`. `--locked` fails the job when `uv.lock` no longer matches `pyproject.toml`, so every dependency edit needs `uv lock` in the same commit. New upstream releases reach CI only through a lock bump (Dependabot's `uv` ecosystem opens those weekly), never overnight. `tests/test_ci_locked_installs.py` rejects any project install that skips the constraints |
| `ruff: ignore[...]` fails CI with RUF102 | CI and pre-commit pin ruff 0.15.15, which rejects the `# ruff: ignore[...]` comments newer ruff (the venv's 0.16.x) writes. Suppress with `# noqa: CODE` on the violating line only, and lint with the pinned version: `uvx ruff@0.15.15 check <files>` or `make lint-ci` |
