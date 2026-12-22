# Profile Configuration Guide

This guide covers the profile-based configuration system that replaces or augments traditional `.env` file configuration.

## Table of Contents

- [Overview](#overview)
- [Quick Start](#quick-start)
- [Profile File Format](#profile-file-format)
- [Inheritance](#inheritance)
- [Variable Interpolation](#variable-interpolation)
- [Secrets Management](#secrets-management)
- [Provider Validation](#provider-validation)
- [CLI Commands](#cli-commands)
- [Migration from .env](#migration-from-env)
- [Available Profiles](#available-profiles)
- [Creating Custom Profiles](#creating-custom-profiles)
- [Best Practices](#best-practices)
- [Troubleshooting](#troubleshooting)

## Overview

Profiles provide named configuration bundles that replace scattered environment variables with structured YAML files. Benefits include:

- **Organized configuration**: Group related settings together
- **Inheritance**: Share common settings via `extends`
- **Validation**: Catch configuration errors before runtime
- **Secrets separation**: Keep sensitive values in a gitignored file
- **Environment portability**: Switch configurations with a single env var

### Configuration Precedence

When resolving settings, the system uses this priority order (highest first):

1. **Environment variables** — Always win, even over profile values
2. **Profile settings** — From `profiles/{name}.yaml`
3. **Secrets file** — From `.secrets.yaml`
4. **`.env` file** — Traditional dotenv (only when no profile active)
5. **Default values** — Hardcoded in Settings model

## Quick Start

### Using an Existing Profile

```bash
# List available profiles
aca profile list

# Validate a profile before using
aca profile validate local

# Activate a profile
export PROFILE=local

# Verify effective configuration
aca profile inspect
```

### Creating Your First Profile

```bash
# Migrate from existing .env (preview first)
aca profile migrate --dry-run

# Create the profile
aca profile migrate --output my-profile

# Review and activate
aca profile show my-profile
export PROFILE=my-profile
```

## Profile File Format

Profiles are YAML files in the `profiles/` directory. Here's the complete schema:

```yaml
# Required: Profile identifier (should match filename without .yaml)
name: my-profile

# Optional: Inherit settings from another profile
extends: base

# Optional: Human-readable description
description: My custom development profile

# Required: Provider choices for each subsystem
providers:
  database: local      # local | supabase | neon | railway
  neo4j: local         # local | auradb
  storage: local       # local | s3 | supabase | railway
  observability: langfuse  # langfuse | noop | opik | braintrust | otel

# Optional: All configuration settings
settings:
  # General settings
  environment: development
  log_level: INFO

  # Database settings
  database_url: postgresql://localhost:5432/newsletters
  redis_url: redis://localhost:6379

  # Neo4j settings
  neo4j_uri: bolt://localhost:7687
  neo4j_user: neo4j
  neo4j_password: ${NEO4J_PASSWORD}  # Reference from secrets

  # API keys (reference from secrets)
  anthropic_api_key: ${ANTHROPIC_API_KEY}
  openai_api_key: ${OPENAI_API_KEY:-}  # Optional with empty default
```

### Provider Options

| Provider Category | Values | Description |
|-------------------|--------|-------------|
| `database` | `local`, `supabase`, `neon`, `railway` | PostgreSQL provider |
| `neo4j` | `local`, `auradb` | Knowledge graph provider |
| `storage` | `local`, `s3`, `supabase`, `railway` | File storage provider |
| `observability` | `langfuse`, `noop`, `opik`, `braintrust`, `otel` | Telemetry provider (default: `langfuse`) |

## Inheritance

Profiles can inherit from other profiles using the `extends` field. This enables DRY configuration:

### Base Profile (profiles/base.yaml)

```yaml
name: base
description: Base development defaults

providers:
  database: local
  neo4j: local
  storage: local
  observability: noop

settings:
  environment: development
  log_level: INFO
  database_url: postgresql://localhost:5432/newsletters
```

### Child Profile (profiles/staging.yaml)

```yaml
name: staging
extends: base
description: Staging environment

providers:
  database: supabase    # Override database provider
  observability: opik   # Override observability

settings:
  environment: staging
  log_level: WARNING
  # database_url inherited from base, but Supabase URL from secrets
  database_url: ${SUPABASE_DATABASE_URL}
```

### Inheritance Rules

1. **Deep merge for settings**: Child keys override parent keys at any nesting level
2. **Provider replacement**: Child providers completely replace parent providers section
3. **Multi-level inheritance**: `child → parent → grandparent` chains work
4. **Cycle detection**: Circular inheritance is detected and raises an error

## Variable Interpolation

Profile values can reference environment variables or secrets using `${VAR}` syntax:

### Syntax Options

```yaml
settings:
  # Required variable (error if not set)
  api_key: ${ANTHROPIC_API_KEY}

  # Optional with default value
  log_level: ${LOG_LEVEL:-INFO}

  # Literal dollar sign (escaped)
  price: $${PRICE}  # Results in "${PRICE}" literally
```

### Resolution Order for Variables

1. Environment variables
2. `.secrets.yaml` file
3. Default value (if `:-default` syntax used)
4. Error (if required and not found)

## Secrets Management

Secrets are stored in `.secrets.yaml` (gitignored) and referenced via `${VAR}` in profiles.

### Creating .secrets.yaml

```yaml
# .secrets.yaml - DO NOT COMMIT
ANTHROPIC_API_KEY: sk-ant-xxxxx
OPENAI_API_KEY: sk-xxxxx
NEO4J_PASSWORD: your-password
SUPABASE_DATABASE_URL: postgresql://user:pass@host/db
```

### Security Notes

- `.secrets.yaml` is automatically added to `.gitignore`
- Never commit secrets to version control
- Use environment variables in CI/CD instead of secrets file
- The `profile migrate` command auto-detects secrets by key patterns

### Secret Detection Patterns

The migration tool recognizes these patterns as secrets:

- `*_KEY` (API keys)
- `*_SECRET` (secrets)
- `*_PASSWORD` (passwords)
- `*_TOKEN` (tokens)
- `*_CREDENTIAL` (credentials)

## Provider Validation

Each provider has required settings that are validated at profile load time.

### Database Provider Requirements

| Provider | Resolution Order (env var) |
|----------|----------------------------|
| `local` | `LOCAL_DATABASE_URL` → `DATABASE_URL` |
| `supabase` | constructed from `SUPABASE_*` components, else `SUPABASE_DATABASE_URL` / `DATABASE_URL` |
| `neon` | `NEON_DATABASE_URL` → `DATABASE_URL` |
| `railway` | `RAILWAY_DATABASE_URL` → `DATABASE_URL` |

> **Gotcha — provider-specific URL wins over `DATABASE_URL`.** When `DATABASE_PROVIDER` is set to a non-default provider, the matching `<PROVIDER>_DATABASE_URL` is checked **first** and only falls through to `DATABASE_URL` if unset. This means setting `DATABASE_URL=...` with intent to "override the local DB during a one-off script" silently has no effect when `LOCAL_DATABASE_URL` is already set in your `.env` or profile. To target a specific database from the command line, set the provider-prefixed variant: `LOCAL_DATABASE_URL=postgresql://… aca sync export …`. The same applies to validation tooling running against an isolated stack — set `LOCAL_DATABASE_URL` (or whichever provider matches `DATABASE_PROVIDER`), not `DATABASE_URL`. Resolution is implemented in `Settings.get_effective_database_url()` (`src/config/settings.py`).

### Neo4j Provider Requirements

| Provider | Required Settings |
|----------|-------------------|
| `local` | `neo4j_uri`, `neo4j_user`, `neo4j_password` |
| `auradb` | `neo4j_auradb_uri`, `neo4j_auradb_user`, `neo4j_auradb_password` |

### Storage Provider Requirements

| Provider | Required Settings |
|----------|-------------------|
| `local` | None (uses default paths) |
| `s3` | `aws_region`, bucket configuration |
| `supabase` | `supabase_access_key_id`, `supabase_secret_access_key` |
| `railway` | MinIO credentials (auto-discovered if Railway environment) |

### Observability Provider Requirements

| Provider | Required Settings |
|----------|-------------------|
| `langfuse` | `langfuse_public_key`, `langfuse_secret_key` (warns if missing, does not error) |
| `noop` | None |
| `opik` | `opik_api_key` or `opik_url_override` |
| `braintrust` | `braintrust_api_key` |
| `otel` | `otel_exporter_otlp_endpoint` |

### Coherence Rules

Some provider combinations have additional requirements:

- `storage: supabase` requires Supabase database configuration present
- `storage: railway` requires Railway database configuration present

## CLI Commands

### profile list

List all available profiles:

```bash
aca profile list
aca profile list --dir /path/to/profiles
```

Output shows profile name, description, extends relationship, and marks the active profile.

### profile show

Display a profile with resolved inheritance:

```bash
aca profile show local
aca profile show local --raw          # Show unresolved YAML
aca profile show local --show-secrets # Reveal secret values
```

### profile validate

Validate a profile for completeness and correctness:

```bash
aca profile validate local
aca profile validate local --strict  # Also check unresolved variables
```

Exit codes:
- `0`: Profile is valid
- `1`: Validation errors found

### profile inspect

Show effective Settings (profile + env + secrets merged):

```bash
aca profile inspect
aca profile inspect --show-secrets
```

### profile migrate

Convert `.env` file to profile format:

```bash
# Preview migration
aca profile migrate --dry-run

# Create profile
aca profile migrate --output production

# Custom source file
aca profile migrate --env-file .env.production --output production

# Additional secret patterns
aca profile migrate --secret-patterns "PRIVATE,INTERNAL"
```

## Migration from .env

### Step-by-Step Migration

1. **Preview the migration**:
   ```bash
   aca profile migrate --dry-run
   ```

2. **Review the output** for:
   - Correct provider detection
   - Proper secret separation
   - Setting categorization

3. **Run the migration**:
   ```bash
   aca profile migrate --output my-profile
   ```

4. **Review generated files**:
   - `profiles/my-profile.yaml` — Non-secret settings
   - `.secrets.yaml` — Detected secrets

5. **Validate the profile**:
   ```bash
   aca profile validate my-profile --strict
   ```

6. **Test with the profile**:
   ```bash
   export PROFILE=my-profile
   aca profile inspect
   ```

7. **Remove or keep .env**:
   - Keep `.env` as backup initially
   - Remove once profile is confirmed working

### What Gets Migrated

| Source | Destination |
|--------|-------------|
| `*_PROVIDER` variables | `providers:` section |
| Secret-pattern variables | `.secrets.yaml` |
| URL/connection settings | `settings:` section |
| Other variables | `settings:` section |

### Manual Adjustments

After migration, you may want to:

1. Add `extends: base` if using standard base profile
2. Remove redundant settings that match base
3. Organize settings into logical groups
4. Add comments for documentation

## Profile-Based Development Workflow

Make targets simplify profile-based development by automatically setting `PROFILE` and ensuring dependencies are running.

### Quick Start Commands

```bash
# Local development without observability (default)
make dev-local        # Sets PROFILE=local, starts API + frontend

# Local development with LLM tracing
make opik-up          # Start Opik observability stack
make dev-opik         # Sets PROFILE=local-opik, verifies Opik, starts API + frontend

# View LLM traces
open http://localhost:5174    # Opik UI
```

### Available Make Targets

| Target | Profile | Description |
|--------|---------|-------------|
| `make dev-local` | `local` | Start dev servers without observability |
| `make dev-opik` | `local-opik` | Start dev servers with Opik LLM tracing |
| `make opik-up` | — | Start Opik stack (waits for health check) |
| `make opik-down` | — | Stop Opik stack |
| `make opik-logs` | — | Tail Opik stack logs |
| `make full-up` | — | Start core services + Opik |
| `make full-down` | — | Stop all services |
| `make dev-staging` | `staging` | Start dev servers with remote backends + Braintrust |
| `make verify-profile` | (current) | Verify API health and profile |
| `make verify-opik` | — | Verify Opik receives traces |
| `make verify-staging` | `staging` | Verify staging profile connectivity |

### Opik Observability Stack

Opik is a self-hosted LLM observability platform that traces all LLM calls including model, tokens, and prompt/completion text.

**Port assignment**: Opik UI runs on port **5174** (not 5173) to avoid conflict with Vite dev server.

```bash
# Start Opik (first time may take ~60s for migrations)
make opik-up

# View Opik UI
open http://localhost:5174

# Stop when done
make opik-down
```

### local-opik Profile

The `local-opik` profile extends `local` with Opik observability enabled:

```yaml
# profiles/local-opik.yaml
name: local-opik
extends: local
description: Local development with Opik self-hosted LLM tracing

providers:
  observability: opik

settings:
  observability:
    otel_enabled: true
    otel_exporter_otlp_endpoint: "http://localhost:5174/api/v1/private/otel"
```

### E2E Verification

Verify your profile configuration works end-to-end:

```bash
# Start dev servers
make dev-opik

# In another terminal, verify profile
make verify-profile

# Verify Opik receives traces
make verify-opik
```

---

## Available Profiles

### base.yaml

The foundation profile with sensible development defaults:

- All providers set to `local`
- Standard connection URLs for Docker Compose
- Observability disabled (`noop`)

### local.yaml

Docker Compose local development:

```bash
export PROFILE=local
docker compose up -d
```

### local-opik.yaml

Local development with Opik LLM tracing:

```bash
make opik-up         # Start Opik stack
export PROFILE=local-opik
make api             # Or: make dev-opik
```

- Extends `local` profile
- Enables Opik observability provider
- Exports traces to `http://localhost:5174/api/v1/private/otel`

### staging.yaml

Staging configuration for CI/CD and pre-production validation:

```bash
export PROFILE=staging
```

- Uses Railway PostgreSQL + MinIO and AuraDB (Railway is retired, so these backends no longer exist; repoint before use)
- Sends observability to a **staging Braintrust project** (no production pollution)
- Supports staging-specific environment variable overrides (e.g., `STAGING_RAILWAY_DATABASE_URL`)
- Set `STAGING_BRAINTRUST_API_KEY` to keep traces isolated from production

**Data seeding guidance (for true E2E):**

- Seed staging with a **sanitized, curated subset** of dev data (no secrets/PII)
- Use **separate staging buckets and databases** to avoid prod/data contamination
- Prefer **repeatable snapshots** (e.g., scheduled dump/restore) so tests are deterministic

### Staging Deployment Workflow

The staging profile connects your local API to remote backends (Railway PostgreSQL + MinIO, AuraDB, Braintrust) for production-like validation without a full cloud deploy.

**Required secrets** (in `.secrets.yaml` or environment):

| Secret | Source |
|--------|--------|
| `BRAINTRUST_API_KEY` | [braintrust.dev/app/settings](https://www.braintrust.dev/app/settings) |
| `NEO4J_AURADB_PASSWORD` | Neo4j AuraDB console |
| `ANTHROPIC_API_KEY` | Anthropic dashboard |

**Staging-specific env var overrides** — prefix any setting with `STAGING_` to isolate from production:

```bash
export STAGING_RAILWAY_DATABASE_URL=postgresql://...   # Staging Railway DB
export STAGING_NEO4J_AURADB_URI=neo4j+s://...          # Staging AuraDB instance
export STAGING_BRAINTRUST_API_KEY=sk-...               # Optional separate key
```

**Quick start**:

```bash
# 1. Ensure .secrets.yaml has your keys (especially BRAINTRUST_API_KEY)
# 2. Set staging-specific backends (if different from production)
export STAGING_RAILWAY_DATABASE_URL=postgresql://...

# 3. Start local API against remote backends
make dev-staging

# 4. Verify connectivity
make verify-staging
```

**Notes**:
- Docker Compose is **not** started — staging uses remote services
- Braintrust traces go to the `AI Content Analyzer Staging` project (isolated from production)
- The `STAGING_*` prefix pattern is optional; without it, values fall back to the non-prefixed versions

### railway.yaml

> **Railway is retired.** It hosted production until the October 2026 security
> incident; both Railway projects were deleted on 2026-11-15. Production runs on
> the gx-10: see [GX-10 Handoff](GX10_HANDOFF.md) and the [update runbook](runbooks/gx10-update.md).
> The `railway` providers and profiles still exist in code, so this section is kept
> as reference for that configuration, not as a deployment guide.

Railway platform deployment:

- Database and storage use Railway providers
- Neo4j uses AuraDB (cloud)
- Observability enabled (Braintrust)

### supabase-cloud.yaml

Supabase cloud deployment:

- Database and storage use Supabase
- Neo4j uses AuraDB
- Full cloud configuration

### gx10-cli.yaml

Points the local CLI at the gx-10 API. The API sits behind Caddy, which does
two things before any request reaches it:
- **Basic auth.** Caddy demands its own login.
- **Its own certificate.** Caddy signs it with a private internal CA
  (`tls internal`), which no system trust store contains.

The CLI sends three credentials:

| Credential | Checked by | Comes from |
|---|---|---|
| `API_BASIC_AUTH_USERNAME` / `API_BASIC_AUTH_PASSWORD` | Caddy | The UI login, stored at `secret/newsletter/gx10/cli` (the runtime secret holds only its hash) |
| `ADMIN_API_KEY` | The API (`X-Admin-Key`) | Copied into `secret/newsletter/gx10/cli` from `secret/newsletter/gx10/runtime` |
| `API_CA_BUNDLE` | The CLI, against Caddy's certificate | Caddy's root CA; defaults to `/etc/aca/gx10-caddy-root.crt` |

One-time setup on the gx-10:

```bash
sudo install -m 0644 -o root -g root \
  /srv/aca/caddy-data/caddy/pki/authorities/local/root.crt /etc/aca/gx10-caddy-root.crt
```

The root CA is a public certificate, so copying it exposes no secret. What
matters is **integrity**: the bundle is the CLI's only trust anchor, so whoever
can replace the file decides which server the CLI trusts. Hence it is root-owned
and outside your home directory, where any process running as you could swap it.

Never add it to the system trust store. Caddy's local CA signs certificates for
any hostname, and its private key lives on a service data volume
(`/srv/aca/caddy-data`). Trusting it system-wide would let a compromise of that
volume intercept every TLS connection on the host.

**Credentials from OpenBao (recommended).** The CLI reads them from its own
KV path, `secret/newsletter/gx10/cli`, through the `aca-gx10-cli` AppRole. That
role can read those three values and nothing else, in particular not the runtime
secret they are copied from. One-time operator steps:

```bash
sudo /opt/aca/deploy/gx10/openbao/seed-cli-secret.sh     # prompts for the Caddy login
sudo /opt/aca/deploy/gx10/openbao/issue-cli-secret-id.sh # prints the login environment once
```

`seed-cli-secret.sh` refuses to store anything until the live Caddy accepts
the login you typed, because the host holds only its hash. Re-run it after
rotating the admin key or the Caddy password.

Put the four `BAO_*` lines from `issue-cli-secret-id.sh` in a password manager.
`BAO_SECRET_ID` is the one credential the CLI holds, and it lives 90 days.
Install the OpenBao client once (it is an optional extra), then export the
lines per shell:

```bash
uv sync --frozen --inexact --extra vault      # --inexact keeps other extras installed
source .venv/bin/activate
export BAO_ADDR=http://10.89.0.250:8200 BAO_SECRET_PATH=newsletter/gx10/cli
export BAO_ROLE_ID=... BAO_SECRET_ID=...      # from the password manager
PROFILE=gx10-cli aca operations list
```

Each OpenBao token lives 15 minutes, renewable to 1 hour, and every read lands
in OpenBao's audit log. Revoke a leaked secret ID by the accessor printed at issue:
`sudo .../issue-cli-secret-id.sh --revoke <accessor>`.

**Fallback: exported values.** `API_BASIC_AUTH_USERNAME`,
`API_BASIC_AUTH_PASSWORD` and `ADMIN_API_KEY` in the environment override
OpenBao. Do not keep these production values in `.secrets.yaml`: it is
plaintext and sits in the repository directory, where every coding-agent
session can read it.

When `API_CA_BUNDLE` is set, it is the **only** trust anchor for API calls.
A certificate from any other CA is rejected, including one in the system
store. The CLI also refuses to send the basic-auth pair over plain `http://`
to a non-loopback host.

| Symptom | Cause |
|---|---|
| `CERTIFICATE_VERIFY_FAILED` | Wrong or stale root CA in the bundle. Caddy's CA changes if `/srv/aca/caddy-data` is wiped |
| `api_ca_bundle ... is not a file` | The root CA was not copied (setup above) |
| HTTP 401 | The basic-auth pair is wrong or was never sent: `BAO_*` not exported in this shell, or `hvac` missing (install the `vault` extra; without it `BAO_*` is ignored, with a `bao.connection_error` warning) |
| HTTP 403 | `ADMIN_API_KEY` is wrong |
| Connection refused or no route | You are off the host: see below |

**Telemetry is off in this profile.** The gx-10 API and worker do the work and
trace it to the gx-10's own Langfuse. The CLI cannot export there through
Caddy, because basic auth and Langfuse's API keys both use the `Authorization`
header.

**Reachability.** `gx10.home.arpa` resolves only on the gx-10, through
`/etc/hosts`, to Caddy's address on an internal podman bridge. No path from
another machine exists yet: `tailscale serve` is not configured (see
[TAILNET.md](TAILNET.md)). Override `API_BASE_URL` once one does.

## Creating Custom Profiles

### Template

```yaml
name: custom-profile
extends: base  # Start from base to inherit defaults
description: My custom configuration

providers:
  # Only override what differs from base
  database: neon

settings:
  # Only include settings that differ from base
  neon_database_url: ${NEON_DATABASE_URL}
```

### Naming Conventions

- Use lowercase with hyphens: `my-profile.yaml`
- Name should match the `name:` field
- Descriptive names: `staging`, `production`, `local-supabase`

## Best Practices

### 1. Use Inheritance

Start from `base` and only override what differs:

```yaml
# Good
extends: base
providers:
  database: neon  # Only override database

# Avoid
providers:  # Repeating all providers
  database: neon
  neo4j: local
  storage: local
  observability: noop
```

### 2. Keep Secrets Separate

Never hardcode secrets in profiles:

```yaml
# Good
api_key: ${ANTHROPIC_API_KEY}

# Never do this
api_key: sk-ant-actual-secret
```

### 3. Validate Before Use

Always validate after changes:

```bash
aca profile validate my-profile --strict
```

### 4. Document Custom Profiles

Add descriptions to explain purpose:

```yaml
name: integration-tests
description: Configuration for CI integration test suite
```

### 5. Use Environment Variables for CI/CD

In CI/CD, set variables directly rather than using secrets file:

```bash
export PROFILE=staging
export ANTHROPIC_API_KEY=${{ secrets.ANTHROPIC_API_KEY }}
```

## Troubleshooting

### Profile Not Loading

```bash
# Check PROFILE is set
echo $PROFILE

# Verify profile exists
ls profiles/

# Check for syntax errors
aca profile validate $PROFILE
```

### Validation Errors

```bash
# See all errors at once
aca profile validate my-profile

# Check with strict mode for unresolved variables
aca profile validate my-profile --strict
```

### Secrets Not Resolving

```bash
# Check secrets file exists
ls -la .secrets.yaml

# Verify variable name matches
grep "ANTHROPIC_API_KEY" .secrets.yaml
grep "ANTHROPIC_API_KEY" profiles/my-profile.yaml

# Check env var override
echo $ANTHROPIC_API_KEY
```

### Inheritance Issues

```bash
# Show raw profile to see extends
aca profile show my-profile --raw

# Verify parent exists
ls profiles/base.yaml
```

### Provider Validation Failures

Check the [Provider Validation](#provider-validation) section for required settings per provider. Common issues:

- Using `database: neon` without `neon_database_url`
- Using `observability: braintrust` without `braintrust_api_key`
- Using `storage: supabase` without Supabase storage credentials
