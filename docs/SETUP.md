# Development Setup

## Prerequisites

- **Python**: 3.12 or higher
- **Docker**: For running local databases (PostgreSQL and Neo4j)
- **uv**: Python package manager (`pip install uv`)

## Local Development (Recommended)

### 1. Initialize Project

```bash
# Clone repository
git clone https://github.com/jankneumann/agentic-content-analyzer.git
cd agentic-content-analyzer

# Create virtual environment
uv venv
source .venv/bin/activate  # or .venv\Scripts\activate on Windows
```

### 2. Start Local Dependencies

```bash
# Start PostgreSQL and Neo4j
docker compose up -d

# Verify services are running
docker ps
```

**Services**:
- PostgreSQL: `localhost:5432` (newsletters database)
- Durable jobs use the PostgreSQL queue
- Neo4j: `localhost:7687` (knowledge graph)

### 3. Install Dependencies

```bash
uv sync --frozen --extra dev
```

### 4. Configure Environment

You have two options for configuration:

**Option A: Use Profiles (Recommended)**

Profiles provide organized, validated configuration with inheritance:

```bash
# List available profiles
aca profile list

# Validate the local profile
aca profile validate local

# Create secrets file for your API keys
cat > .secrets.yaml << 'EOF'
ANTHROPIC_API_KEY: sk-ant-your-key-here
OPENAI_API_KEY: sk-your-key-here  # Optional
EOF

# Activate the local profile
export PROFILE=local

# Verify configuration
aca profile inspect
```

See [Profiles Guide](PROFILES.md) for complete documentation.

**Option B: Traditional .env File**

```bash
# Copy example environment file
cp .env.example .env

# Edit .env with your configuration
# Required: ANTHROPIC_API_KEY (minimum for Claude SDK)
# Optional: OPENAI_API_KEY, GEMINI_API_KEY (for framework comparison)
```

See [Environment Configuration](#environment-configuration) below for all variables.

### 5. Run Database Migrations

```bash
# Apply all migrations
alembic upgrade head

# Verify database schema
docker compose exec postgres psql -U newsletter_user -d newsletters -c "\dt"
```

### 6. Verify setup

```bash
aca --help
python -m pytest tests/config/test_config_registry.py --no-cov
```

### 7. Optional coding-agent setup

ACA uses `graphiti-core` with the configured graph driver. Knowledge graph
features require no separate Graphiti MCP installation. To expose ACA tools
to an assistant, follow [Coding agents and MCP](AGENT_SETUP.md). The default
development install provides `.venv/bin/aca-mcp` without registering a client.

## Local Supabase Development

For full Supabase dev/prod parity without cloud dependencies, you can run Supabase locally. This provides:

- **Offline development**: No internet connection required
- **Dev/prod parity**: Same APIs as production Supabase
- **CI/CD testing**: Run integration tests against real Supabase APIs
- **Cost savings**: No cloud usage during development

### Quick Start

```bash
# Start local Supabase services
make supabase-up

# Configure environment for local Supabase
export PROFILE=local-supabase

# Run your application (or use: make dev-supabase)
make api
```

### Using Supabase CLI (Recommended)

The Supabase CLI provides the most complete local development experience:

```bash
# Install Supabase CLI (macOS)
brew install supabase/tap/supabase

# Initialize Supabase in your project (one-time)
supabase init

# Start local Supabase
supabase start

# Get local credentials
supabase status
```

**Local Service Ports** (Supabase CLI defaults):
| Service | Port | Description |
|---------|------|-------------|
| API Gateway | 54321 | Main Supabase API endpoint |
| PostgreSQL | 54322 | Database (direct connection) |
| Studio | 54323 | Admin UI |
| Inbucket | 54324 | Email testing |

### Docker Compose (Alternative)

For simpler setups without the CLI:

```bash
# Start local Supabase via Docker Compose (separate compose file)
make supabase-up
# Or manually: docker compose -f docker-compose.supabase.yml -p supabase up -d

# Verify services are running
docker ps | grep supabase
```

### Environment Configuration

```bash
# .env for local Supabase development
SUPABASE_LOCAL=true                  # Enable local mode
DATABASE_PROVIDER=supabase           # Use Supabase as database provider
IMAGE_STORAGE_PROVIDER=supabase      # Use Supabase Storage (optional)

# These are auto-configured when SUPABASE_LOCAL=true:
# SUPABASE_URL=http://127.0.0.1:54321
# DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:54322/postgres
# SUPABASE_ANON_KEY=<local dev key>
# SUPABASE_SERVICE_ROLE_KEY=<local dev key>
```

### Schema Synchronization

Use the Supabase CLI to sync schema between local and cloud:

```bash
# Generate migration from local changes
supabase db diff -f my_migration

# Push local schema to cloud
supabase db push

# Pull cloud schema to local
supabase db pull

# Link to cloud project (one-time)
supabase link --project-ref your-project-ref
```

### Switching Between Local and Cloud

```bash
# Local development
export SUPABASE_LOCAL=true
supabase start
python -m src.main

# Cloud deployment
export SUPABASE_LOCAL=false
export SUPABASE_PROJECT_REF=your-project-ref
export SUPABASE_DB_PASSWORD=your-password
python -m src.main
```

### Local Supabase Requirements

- Docker Desktop or Docker Engine
- ~2GB RAM for full stack
- Supabase CLI (optional but recommended)
- Ports 54321-54324 available

### Troubleshooting Local Supabase

**Port already in use**:
```bash
# Check what's using the port
lsof -i :54322

# Stop existing containers
make supabase-down
# Or: docker compose -f docker-compose.supabase.yml -p supabase down
```

**Services not starting**:
```bash
# Check container logs
make supabase-logs
# Or check individual services:
docker compose -f docker-compose.supabase.yml -p supabase logs supabase-db
docker compose -f docker-compose.supabase.yml -p supabase logs supabase-storage
```

**Storage not working**:
```bash
# Ensure bucket exists (create via API or Studio)
# Local Supabase Storage uses the service role key for auth
```

**Database init scripts not running**:
Init scripts in `supabase/docker/init/` only run on first start (empty data volume). If you added init scripts after initial start:
```bash
# Remove the volume to force re-initialization
docker compose -f docker-compose.supabase.yml -p supabase down -v
docker compose -f docker-compose.supabase.yml -p supabase up -d
```

**Storage migration fails with "permission denied"**:
The `supabase_storage_admin` role needs `CREATE` permission on the database. This is granted by `supabase/docker/init/00-roles.sql`. If you see this error, the init scripts didn't run — see above.

---

## Supabase Cloud Database (Bring Your Own)

The newsletter aggregator supports **Supabase** as a cloud PostgreSQL option. This follows the "bring your own backend" pattern - each user connects their own Supabase instance and owns all their data.

### Why Supabase?

- **Free tier**: 500MB database, 50 concurrent connections
- **Zero infrastructure**: No Docker or local PostgreSQL needed
- **Production-ready**: Managed backups, automatic SSL, connection pooling
- **Quick start**: Get running in minutes

### Setup Guide

#### 1. Create Supabase Project

1. Go to [supabase.com](https://supabase.com) and sign up
2. Create a new project (note your **project reference ID**)
3. Wait for database provisioning (~2 minutes)

#### 2. Get Database Credentials

1. Go to **Project Settings > Database**
2. Note these values:
   - **Project Reference**: `your-project-ref` (in the URL: `supabase.com/dashboard/project/your-project-ref`)
   - **Database Password**: Set during project creation
   - **Region**: e.g., `us-east-1`

#### 3. Configure Environment

**Option A: Component-based config (Recommended)**

```bash
# .env
SUPABASE_PROJECT_REF=your-project-ref
SUPABASE_DB_PASSWORD=your-database-password
SUPABASE_REGION=us-east-1
SUPABASE_POOLER_MODE=transaction  # or "session" for prepared statements
SUPABASE_AZ=1                     # availability zone (see note below)
```

> **Finding your AZ**: Look at your Supabase connection string - it shows `aws-{AZ}-{region}.pooler.supabase.com`. The number after `aws-` is your AZ (usually 0 or 1).

**Option B: Direct connection string**

```bash
# .env - Get from Supabase Dashboard > Settings > Database > Connection string
DATABASE_URL=postgresql://postgres.[project-ref]:[password]@aws-1-[region].pooler.supabase.com:6543/postgres
```

#### 4. Run Migrations

Migrations work through the **pooler connection** (default):

```bash
# Just run - uses the pooler URL automatically
alembic upgrade head
```

> **Note on Direct Connections**: Supabase free tier direct connections (`db.{project}.supabase.co`) use **IPv6 only**. If your network is IPv4-only, you must use the pooler (which supports both). Most migrations work fine through the pooler.

#### 5. Verify Connection

```bash
# Test database connectivity
python -c "from src.storage.database import health_check, get_provider_name; print(f'Provider: {get_provider_name()}'); print(f'Health: {health_check()}')"

# Expected output:
# Provider: supabase
# Health: True
```

### Connection Pooling Modes

Supabase uses **Supavisor** for connection pooling with two modes:

| Mode | Port | Use Case |
|------|------|----------|
| **Transaction** (default) | 6543 | Most applications - efficient connection reuse |
| **Session** | 5432 | Apps using prepared statements or LISTEN/NOTIFY |

Configure via `SUPABASE_POOLER_MODE=transaction` or `session`.

### Supabase Free Tier Limits

| Resource | Limit |
|----------|-------|
| Database size | 500MB |
| Pooler connections | 50 (IPv4 + IPv6) |
| Direct connections | 10 (IPv6 only) |
| Bandwidth | 2GB/month |

> **IPv6 Note**: Direct connections on free tier resolve to IPv6 only. Use the pooler (default) if your network is IPv4-only.

For production workloads, consider upgrading to a paid plan.

### Troubleshooting Supabase

**Connection refused**:
```bash
# Verify your project is active (not paused)
# Free tier projects pause after 7 days of inactivity
```

**SSL required error**:
```bash
# Ensure sslmode=require (automatic with Supabase provider)
# If using direct URL, add: ?sslmode=require
```

**Direct connection refused (IPv6 issue)**:
```bash
# Supabase free tier direct connections use IPv6 only
# If your network is IPv4-only, use the pooler (default)
# Migrations work fine through the pooler for most DDL operations
alembic upgrade head  # Uses pooler automatically
```

**Connection limit exceeded**:
```bash
# Check current connections in Supabase Dashboard
# Reduce pool_size in code or use transaction pooling mode
```

### Supabase Test Architecture

The Supabase provider has integration tests that verify real cloud connections:

| Test File | Type | Tests | Requires Credentials |
|-----------|------|-------|---------------------|
| `tests/test_storage/test_providers.py` | Unit (local) | 44 | No |
| `tests/integration/test_supabase_provider.py` | Integration (real API) | 17 | Yes |

**Integration tests** verify:
- **Connection**: Pooled and direct connections, SSL enforcement
- **Health checks**: Provider health check passes
- **Pooling**: Sequential, concurrent, and pool exhaustion recovery
- **Transaction isolation**: Uncommitted data visibility
- **DDL operations**: CREATE/DROP TABLE for migrations
- **Configuration**: URLs, engine options, provider identification

```bash
# Run unit tests only (no credentials needed)
pytest tests/test_storage/test_providers.py -v

# Run integration tests (requires Supabase credentials in .env)
pytest tests/integration/test_supabase_provider.py -v
```

**Auto-skip behavior**: Tests are automatically skipped if `SUPABASE_PROJECT_REF` and `SUPABASE_DB_PASSWORD` are not configured, allowing the full test suite to run without Supabase access.

---

## Neon Serverless PostgreSQL (Bring Your Own)

The newsletter aggregator supports **Neon** as a serverless PostgreSQL option. Neon's architecture is particularly well-suited for AI coding agent workflows, offering instant copy-on-write database branching.

### Why Neon?

- **Instant branching**: Create isolated database copies in milliseconds (any size)
- **Agent-native testing**: Each agent session can use ephemeral branches with real data
- **Scale-to-zero**: Compute automatically suspends when idle, reducing costs
- **Time-travel**: Restore database state to any point within retention window
- **Free tier**: 100 CU-hours/month with 500MB storage

### Setup Guide

#### 1. Create Neon Project

1. Go to [console.neon.tech](https://console.neon.tech) and sign up
2. Create a new project (note your **project ID**)
3. Database is ready immediately (no provisioning wait)

#### 2. Get Connection String

1. Go to **Dashboard > Connection Details**
2. Copy the connection string (pooled recommended for applications)

**Connection string formats**:
- **Pooled** (recommended): `postgresql://user:pass@ep-cool-name-123456-pooler.region.aws.neon.tech/dbname`
- **Direct**: `postgresql://user:pass@ep-cool-name-123456.region.aws.neon.tech/dbname`

#### 3. Configure Environment

**Option A: Connection string only (Simple)**

```bash
# .env - For basic usage
DATABASE_URL=postgresql://user:pass@ep-cool-name-123456-pooler.us-east-2.aws.neon.tech/dbname?sslmode=require
```

**Option B: With branch management (For agent workflows)**

```bash
# .env - For programmatic branch management
DATABASE_URL=postgresql://user:pass@ep-cool-name-123456-pooler.us-east-2.aws.neon.tech/dbname?sslmode=require
NEON_API_KEY=neon_api_key_...           # From Account Settings > API Keys
NEON_PROJECT_ID=proud-paper-123456      # From Project Settings
NEON_DEFAULT_BRANCH=main                # Default parent for new branches
NEON_DIRECT_URL=...                     # Direct URL for migrations (optional)
```

#### 4. Run Migrations

```bash
# Using pooled connection (works for most migrations)
alembic upgrade head

# If you need direct connection (for complex DDL)
NEON_DIRECT_URL=postgresql://user:pass@ep-cool-name-123456.us-east-2.aws.neon.tech/dbname alembic upgrade head
```

#### 5. Verify Connection

```bash
python -c "from src.storage.database import health_check, get_provider_name; print(f'Provider: {get_provider_name()}'); print(f'Health: {health_check()}')"

# Expected output:
# Provider: neon
# Health: True
```

### Branching for Agent Workflows

Neon's killer feature is instant database branching. Each branch is a copy-on-write clone that shares storage with the parent.

#### Create Feature Branch (CLI)

```bash
# Create branch for feature development
neonctl branches create --name claude/feature-xyz --project-id $NEON_PROJECT_ID

# Get connection string for branch
DATABASE_URL=$(neonctl connection-string claude/feature-xyz --project-id $NEON_PROJECT_ID)

# Work with isolated database...

# Delete when done
neonctl branches delete claude/feature-xyz --project-id $NEON_PROJECT_ID
```

#### Programmatic Branch Management (Python)

```python
from src.storage.providers.neon_branch import NeonBranchManager

manager = NeonBranchManager()

# Create ephemeral branch for testing
async with manager.branch_context("test/my-feature") as conn_str:
    # conn_str is the connection string for the new branch
    # Run tests against isolated database
    pass  # Branch auto-deleted when context exits
```

#### Test Fixtures

```python
import pytest
from tests.integration.fixtures.neon import neon_test_branch

@pytest.mark.asyncio
async def test_with_isolated_database(neon_test_branch):
    """Test runs against ephemeral Neon branch."""
    # neon_test_branch is the connection string
    # Branch is created before test, deleted after
```

#### Test Architecture

The Neon provider has two test suites with different purposes:

| Test File | Type | Speed | Requires Credentials |
|-----------|------|-------|---------------------|
| `tests/test_storage/test_neon_branch.py` | Unit (mocked) | ~1 second | No |
| `tests/integration/test_neon_integration.py` | Integration (real API) | ~30-60 seconds | Yes |

**Unit tests** use `httpx.MockTransport` to simulate API responses:
- Test edge cases (rate limiting, error handling, retries)
- Work offline without Neon credentials
- Run as part of standard `pytest` suite

**Integration tests** create real ephemeral branches:
- Verify actual Neon API behavior
- Test SSL/connection handling with real database
- Auto-skip when `NEON_API_KEY`/`NEON_PROJECT_ID` not set

```bash
# Run unit tests only (no credentials needed)
pytest tests/test_storage/test_neon_branch.py -v

# Run integration tests (requires Neon credentials in .env)
pytest tests/integration/test_neon_integration.py -v
```

### Branch Naming Conventions

| Prefix | Purpose | Example |
|--------|---------|---------|
| `claude/` | Claude Code agent sessions | `claude/feature-auth` |
| `test/` | Automated test isolation | `test/abc123` |
| `preview/` | PR preview environments | `preview/pr-42` |

### Pooled vs Direct Connections

| Connection Type | Use Case | URL Pattern |
|-----------------|----------|-------------|
| **Pooled** (default) | Application queries | `...-pooler.region.aws.neon.tech` |
| **Direct** | Migrations, DDL operations | `...region.aws.neon.tech` (no `-pooler`) |

The provider automatically handles pooled connections. Use `NEON_DIRECT_URL` for migrations if needed.

### Neon Free Tier Limits

| Resource | Limit |
|----------|-------|
| Compute | 100 CU-hours/month |
| Storage | 500MB |
| Branches | 10 |
| Projects | 1 |

Branches share storage with parent, so they don't consume additional storage unless you write new data.

### Troubleshooting Neon

**Connection timeout**:
```bash
# Neon computes scale to zero after 5 minutes of inactivity
# First connection may take 2-5 seconds to "wake up"
# Increase connection timeout if needed
```

**Branch limit reached**:
```bash
# Free tier: 10 branches max
# Delete unused branches:
neonctl branches list --project-id $NEON_PROJECT_ID
neonctl branches delete <branch-name> --project-id $NEON_PROJECT_ID
```

**SSL required error**:
```bash
# Ensure ?sslmode=require in connection string
# Neon requires SSL for all connections
```

---

## Railway Deployment (Single-Platform)

> **Railway is retired.** It hosted production until the October 2026 security
> incident; both Railway projects were deleted on 2026-11-15. Production runs on
> the gx-10: see [GX-10 Handoff](GX10_HANDOFF.md) and the [update runbook](runbooks/gx10-update.md).
> The `railway` providers and profiles still exist in code, so this section is kept
> as reference for that configuration, not as a deployment guide.

Railway provides a unified platform for deploying your entire stack - application, PostgreSQL, and MinIO storage - with simple configuration. This is ideal for teams wanting a single-platform deployment without managing multiple cloud services.

### Why Railway?

- **Single platform**: App, database, and storage in one place
- **Simple pricing**: Usage-based, starting at $5/month (Hobby)
- **Custom images**: Deploy custom PostgreSQL with extensions via GHCR
- **Private networking**: Services communicate over internal network
- **Automatic SSL**: Built-in SSL for all connections

### Custom PostgreSQL Image

Railway's default PostgreSQL doesn't include extensions like pgvector. We provide a custom image with all required extensions:

**Included Extensions**:
- `pgvector` - Vector similarity search
- `pg_search` - Full-text search (ParadeDB BM25)
- `pgmq` - Lightweight message queue
- `pg_cron` - Job scheduling

#### Using Pre-built Image (Recommended)

```bash
# Pull from GitHub Container Registry
docker pull ghcr.io/YOUR_ORG/newsletter-postgres:17-railway

# In Railway Dashboard:
# 1. Create new service > Docker Image
# 2. Enter: ghcr.io/YOUR_ORG/newsletter-postgres:17-railway
# 3. Set environment variables (POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB)
```

#### Building the Image

```bash
# Build locally
cd railway/postgres
docker build -t newsletter-postgres:17-railway .

# Push to your registry
docker tag newsletter-postgres:17-railway ghcr.io/YOUR_ORG/newsletter-postgres:17-railway
docker push ghcr.io/YOUR_ORG/newsletter-postgres:17-railway
```

### Setup Guide

#### 1. Create Railway Project

1. Go to [railway.app](https://railway.app) and sign up
2. Create a new project
3. Note your project URL format: `your-app.railway.app`

#### 2. Deploy Custom PostgreSQL

1. Click **New Service > Docker Image**
2. Enter your GHCR image: `ghcr.io/YOUR_ORG/newsletter-postgres:17-railway`
3. Add environment variables:
   ```
   POSTGRES_USER=postgres
   POSTGRES_PASSWORD=your-secure-password
   POSTGRES_DB=newsletters
   ```
4. Deploy and wait for service to be ready

#### 3. Deploy MinIO for Storage

1. Click **New Service > Docker Image**
2. Enter: `minio/minio`
3. Add startup command: `server /data --console-address ":9001"`
4. Add environment variables:
   ```
   MINIO_ROOT_USER=minioadmin
   MINIO_ROOT_PASSWORD=your-secure-password
   ```
5. Expose ports 9000 (API) and 9001 (console)
6. Create bucket via MinIO console after deployment

#### 4. Configure Environment

```bash
# .env for Railway deployment
DATABASE_PROVIDER=railway
DATABASE_URL=postgresql://postgres:password@postgres.railway.internal:5432/newsletters
STORAGE_PROVIDER=railway
RAILWAY_MINIO_ENDPOINT=http://minio.railway.internal:9000
RAILWAY_MINIO_BUCKET=newsletter-files
MINIO_ROOT_USER=minioadmin
MINIO_ROOT_PASSWORD=your-secure-password

# Railway extension configuration (all enabled by default)
RAILWAY_PG_CRON_ENABLED=true
RAILWAY_PGVECTOR_ENABLED=true
RAILWAY_PG_SEARCH_ENABLED=true
RAILWAY_PGMQ_ENABLED=true

# Connection pooling (tuned for Hobby plan by default)
RAILWAY_POOL_SIZE=3        # Increase for Pro/Enterprise
RAILWAY_MAX_OVERFLOW=2     # Increase for Pro/Enterprise
```

#### 5. Run Migrations

```bash
# From your deployment service or locally with DATABASE_URL set
alembic upgrade head
```

#### 6. Verify Connection

```bash
python -c "from src.storage.database import health_check, get_provider_name; print(f'Provider: {get_provider_name()}'); print(f'Health: {health_check()}')"

# Expected output:
# Provider: railway
# Health: True
```

### Connection Pooling by Plan

Railway plan determines optimal pool settings:

| Plan | RAM | `RAILWAY_POOL_SIZE` | `RAILWAY_MAX_OVERFLOW` |
|------|-----|---------------------|------------------------|
| Hobby | 512MB | 3 (default) | 2 (default) |
| Pro | 8GB | 10 | 5 |
| Enterprise | 32GB+ | 20 | 10 |

### Internal vs External Connections

| Connection Type | URL Pattern | Use Case |
|-----------------|-------------|----------|
| **Internal** | `service.railway.internal:5432` | Services within Railway project |
| **External** | `proxy.railway.app:PORT` | Local development, CI/CD |

Railway automatically provides `DATABASE_URL` with internal connection for deployed services.

### GHCR Setup for Private Images

If your repository is private, configure GHCR access:

1. Create GitHub Personal Access Token (PAT) with `read:packages` scope
2. In Railway service settings, add Docker credentials:
   ```
   Registry: ghcr.io
   Username: YOUR_GITHUB_USERNAME
   Password: YOUR_PAT
   ```

For public repositories, no authentication is needed.

### Automated Backups

> **The pg_cron backup described in earlier revisions of this document never
> produced a backup.** It failed at three independent points, any one of which
> was fatal: `MINIO_ENDPOINT` was never supplied to the Postgres service, the job
> body self-skipped without it, and `mc` is not installed in the database image.
> A fourth blocker — `current_setting('app.*')` being restricted on Railway
> managed Postgres — is documented in
> [GOTCHAS.md](./GOTCHAS.md#the-pg_cron-backup-never-produced-a-backup).
>
> Backups are now produced by `aca backup run`, scheduled by a systemd timer on
> the host. See **[BACKUP_RESTORE.md](./BACKUP_RESTORE.md)** for setup, the
> restore runbook, and the age key-escrow procedure.

#### Configuration

The backup target is provider-neutral: the same settings address Cloudflare R2,
AWS S3 and MinIO, differing only in their values.

```bash
BACKUP_S3_ENDPOINT=https://<account>.r2.cloudflarestorage.com  # omit for AWS
BACKUP_S3_BUCKET=aca-backups
BACKUP_S3_REGION=auto                # "auto" for R2; a real region for AWS
BACKUP_S3_PREFIX=aca                 # key namespace (default: aca)
BACKUP_S3_ACCESS_KEY_ID=...          # SecretStr; masked in diagnostics
BACKUP_S3_SECRET_ACCESS_KEY=...      # SecretStr; masked in diagnostics

BACKUP_AGE_RECIPIENT=age1...         # PUBLIC key; encrypts. Safe on the host.
BACKUP_AGE_IDENTITY_PATH=/path/...   # PRIVATE key; decrypts. NEVER on the host.

BACKUP_MONITORING_ENABLED=true       # freshness check + durable alert
BACKUP_STALENESS_HOURS=48            # alert threshold (default: 48)
```

#### Legacy settings

| Legacy | Status |
|---|---|
| `RAILWAY_MINIO_ENDPOINT`, `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`, `RAILWAY_BACKUP_BUCKET` | Map forward onto `BACKUP_S3_*`. One deprecation warning names the replacements. |
| `RAILWAY_BACKUP_ENABLED`, `RAILWAY_BACKUP_STALENESS_HOURS` | Map forward onto `BACKUP_MONITORING_ENABLED` / `BACKUP_STALENESS_HOURS`. |
| `RAILWAY_BACKUP_SCHEDULE`, `RAILWAY_BACKUP_RETENTION_DAYS` | **Inert.** They have no Python consumer and never had one — the shell script used its own differently-named env vars. They read as live configuration and are not. The schedule now lives in `aca-backup.timer`; retention lives in the backup target's lifecycle rules. |

Explicitly-set new settings always win over legacy ones.

#### Running a backup

```bash
aca backup run       # capture every configured store; non-zero if any failed
aca backup verify    # check prerequisites and prove the canary still decrypts
aca backup list      # read-only listing of artifacts under the prefix
```

#### Restoring

> Full multi-store runbook: **[BACKUP_RESTORE.md](./BACKUP_RESTORE.md)**. For
> pulling one Postgres dump into a local scratch database, see
> [SYNC_DOWN.md](./SYNC_DOWN.md).

```bash
export BACKUP_AGE_IDENTITY_PATH=/path/to/escrowed-identity.txt
aca backup list
aca manage restore-from-cloud --backup-date 2026-08-21 --target-db postgresql://localhost/scratch
```

#### Verifying backups

```bash
# Does a restorable backup exist, and can we still decrypt it?
aca backup verify

# Freshness, from the bucket-side manifest (on the gx-10: from the recorded host runs)
curl https://your-app/ready | jq '.checks.backup'
# "ok" | "stale" | "partial" | "no_history" | "unknown" | "environment_mismatch"
```

`partial` is worth knowing about: it means the run was recent but a store failed
or was skipped. A fresh manifest is not by itself a healthy backup.

Backup staleness never affects overall readiness — pulling an instance out of the
load balancer over a stale backup would turn a backup problem into a serving
outage. The durable alert emitted by worker maintenance is the actionable signal.

#### Retention

```bash
python scripts/backup_retention.py            # dry run: prints, changes nothing
python scripts/backup_retention.py --apply    # set the lifecycle rules
```

7 daily / 4 weekly / 12 monthly, declared in `deploy/backup/retention.yaml` and
enforced by the target's own lifecycle rules. No scheduled process in this
repository deletes a backup object.

#### Disabling backup monitoring

`BACKUP_MONITORING_ENABLED=false` suppresses the readiness status and the durable
alert. It does **not** stop the timer — disable `aca-backup.timer` for that. The
two are separate on purpose: silencing the monitor is not the same decision as
stopping the backups, and conflating them is how a monitor gets muted and then
forgotten.

### Troubleshooting Railway

**Extension not found**:
```bash
# Verify you're using the custom image, not Railway's default postgres
# Check with: SELECT * FROM pg_extension;
```

**Connection refused (internal)**:
```bash
# Services must be in the same Railway project for internal networking
# Use the external URL for cross-project or local connections
```

**MinIO not accessible**:
```bash
# Ensure RAILWAY_PUBLIC_DOMAIN is set or use explicit RAILWAY_MINIO_ENDPOINT
# Internal: minio.railway.internal:9000
# External: Check Railway service's public domain
```

**Pool exhaustion on Hobby plan**:
```bash
# Reduce pool size or upgrade plan
# Hobby plan has limited connections
RAILWAY_POOL_SIZE=2
RAILWAY_MAX_OVERFLOW=1
```

---

## Cloud Production (When Ready)

### Deployment Platforms

- **Render / Fly.io**: Application hosting (Railway was used until its retirement on 2026-11-15)
- **Supabase**: Managed PostgreSQL with connection pooling (see above)
- **Managed PostgreSQL**: Alternative databases (AWS RDS, Google Cloud SQL, etc.)
- **Managed Redis**: Task queue (Redis Cloud, AWS ElastiCache)
- **Neo4j Aura**: Managed knowledge graph (or self-hosted Neo4j, or FalkorDB as alternative backend)
- **Self-hosted gx-10 over Tailscale** (current production): API and OpenBao on loopback behind `tailscale serve` — see [Tailnet Exposure](TAILNET.md) and the [update runbook](runbooks/gx10-update.md)

### Configuration Strategy

- **Same codebase** for local and production
- **Environment variables** control all configuration
- **No code changes** needed for deployment
- Set `ENVIRONMENT=production` in production `.env`

### Environment-Specific Behaviors

**Development** (`ENVIRONMENT=development`):
- Verbose logging
- Local database URLs
- Debug mode enabled
- Test data fixtures available

**Production** (`ENVIRONMENT=production`):
- Production logging levels
- Managed database URLs
- Security hardening
- Real API keys required

## Environment Configuration

### Required Variables

```bash
# Databases - DATABASE_URL is the primary connection URL
# Provider-specific URLs (LOCAL_DATABASE_URL, NEON_DATABASE_URL) override DATABASE_URL when set
DATABASE_URL=postgresql://newsletter_user:newsletter_password@localhost:5432/newsletters  # Local Compose only
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=newsletter_password

# Graph Database Provider (default: neo4j)
GRAPHDB_PROVIDER=neo4j               # neo4j or falkordb
GRAPHDB_MODE=local                    # local, cloud, or embedded

# Agent Framework APIs (minimum: ANTHROPIC_API_KEY)
ANTHROPIC_API_KEY=sk-ant-...  # Required for Claude SDK
OPENAI_API_KEY=sk-...         # Optional for framework comparison
GEMINI_API_KEY=...            # Optional for framework comparison

# Environment
ENVIRONMENT=development  # or production
```

### Supabase Variables (Optional Cloud Database)

```bash
# Supabase Cloud Database (alternative to local PostgreSQL)
DATABASE_PROVIDER=supabase               # Required: explicit provider selection
SUPABASE_PROJECT_REF=your-project-ref    # Project reference ID
SUPABASE_DB_PASSWORD=your-db-password    # Database password
SUPABASE_REGION=us-east-1                # AWS region (default: us-east-1)
SUPABASE_POOLER_MODE=transaction         # Connection pooling mode (default: transaction)
SUPABASE_AZ=1                            # AWS availability zone from connection string (default: 0)
SUPABASE_DIRECT_URL=...                  # Direct connection for migrations (optional)
```

See [Supabase Cloud Database](#supabase-cloud-database-bring-your-own) for setup instructions.

### Neon Variables (Optional Cloud Database)

```bash
# Neon Serverless PostgreSQL (alternative to local or Supabase)
DATABASE_PROVIDER=neon                   # Required: explicit provider selection
DATABASE_URL=postgresql://user:pass@ep-xxx-pooler.region.aws.neon.tech/dbname
# Or use explicit override:
# NEON_DATABASE_URL=postgresql://user:pass@ep-xxx-pooler.region.aws.neon.tech/dbname
NEON_API_KEY=neon_api_key_...            # API key for branch management (optional)
NEON_PROJECT_ID=proud-paper-123456       # Project ID for branch management (optional)
NEON_DEFAULT_BRANCH=main                 # Default parent branch (default: main)
NEON_REGION=us-east-2                    # Region (auto-detected from URL)
NEON_DIRECT_URL=...                      # Direct connection for migrations (optional)
```

See [Neon Serverless PostgreSQL](#neon-serverless-postgresql-bring-your-own) for setup instructions.

### Railway Variables (Optional Single-Platform Deployment)

> **Railway is retired.** It hosted production until the October 2026 security
> incident; both Railway projects were deleted on 2026-11-15. Production runs on
> the gx-10: see [GX-10 Handoff](GX10_HANDOFF.md) and the [update runbook](runbooks/gx10-update.md).
> The `railway` providers and profiles still exist in code, so this section is kept
> as reference for that configuration, not as a deployment guide.

```bash
# Railway PostgreSQL (custom image with extensions)
DATABASE_PROVIDER=railway                   # Required: explicit provider selection
DATABASE_URL=postgresql://user:pass@postgres.railway.internal:5432/newsletters

# Or use explicit override:
# RAILWAY_DATABASE_URL=postgresql://user:pass@postgres.railway.internal:5432/newsletters

# Extension configuration (all true by default when using custom image)
RAILWAY_PG_CRON_ENABLED=true                # pg_cron job scheduling
RAILWAY_PGVECTOR_ENABLED=true               # pgvector similarity search
RAILWAY_PG_SEARCH_ENABLED=true              # pg_search (ParadeDB) full-text search
RAILWAY_PGMQ_ENABLED=true                   # pgmq message queue

# Connection pooling (tuned for Railway Hobby plan by default)
RAILWAY_POOL_SIZE=3                         # Connections in pool (Hobby: 3, Pro: 10)
RAILWAY_MAX_OVERFLOW=2                      # Extra connections beyond pool (Hobby: 2, Pro: 5)
RAILWAY_POOL_RECYCLE=300                    # Connection recycle time in seconds
RAILWAY_POOL_TIMEOUT=30                     # Connection timeout in seconds

# Railway MinIO Storage
STORAGE_PROVIDER=railway                    # Use Railway MinIO
RAILWAY_MINIO_ENDPOINT=http://minio.railway.internal:9000  # Internal endpoint
RAILWAY_MINIO_BUCKET=newsletter-files       # MinIO bucket name
MINIO_ROOT_USER=minioadmin                  # MinIO access key
MINIO_ROOT_PASSWORD=your-secure-password    # MinIO secret key
```

See [Railway Deployment](#railway-deployment-single-platform) for setup instructions.

### File Storage Variables (Optional)

The newsletter aggregator supports unified file storage for images, podcasts, and audio digests. Three storage providers are supported with multiple bucket support:

**Buckets**:
- `images` - Newsletter images, YouTube keyframes (default path: `data/images`)
- `podcasts` - Generated podcast audio files (default path: `data/podcasts`)
- `audio-digests` - Audio versions of digests (default path: `data/audio-digests`)

```bash
# Unified Storage Provider: "local" (default), "s3", or "supabase"
STORAGE_PROVIDER=local

# Per-bucket provider overrides (JSON format, optional)
# Example: Store podcasts on S3 while keeping images local
STORAGE_BUCKET_PROVIDERS='{"podcasts": "s3"}'

# Local Storage (default - good for development)
# Default paths are data/{bucket} for each bucket

# S3 Storage (for AWS S3 or S3-compatible services like MinIO)
STORAGE_PROVIDER=s3
IMAGE_STORAGE_BUCKET=newsletter-images   # S3 bucket name for images
AWS_REGION=us-east-1                     # AWS region (default: us-east-1)
AWS_ACCESS_KEY_ID=...                    # Optional - uses boto3 defaults if not set
AWS_SECRET_ACCESS_KEY=...                # Optional - uses boto3 defaults if not set
S3_ENDPOINT_URL=...                      # Optional - for S3-compatible services (MinIO, etc.)

# Supabase Storage (uses Supabase's S3-compatible object storage)
STORAGE_PROVIDER=supabase
SUPABASE_STORAGE_BUCKET=images           # Supabase bucket name (default: images)
SUPABASE_ACCESS_KEY_ID=xxx               # S3 access key ID (from Supabase Dashboard)
SUPABASE_SECRET_ACCESS_KEY=xxx           # S3 secret access key (from Supabase Dashboard)
SUPABASE_STORAGE_PUBLIC=false            # Whether bucket is public (default: false)
# Note: Also requires SUPABASE_PROJECT_REF and SUPABASE_REGION from database config

# Legacy image storage config (still works for backward compatibility)
IMAGE_STORAGE_PROVIDER=local
IMAGE_STORAGE_PATH=data/images           # Local directory for images (default: data/images)

# Common Settings
IMAGE_MAX_SIZE_MB=10                     # Maximum image file size (default: 10MB)
ENABLE_IMAGE_EXTRACTION=true             # Enable extraction from HTML/PDF (default: true)
ENABLE_YOUTUBE_KEYFRAMES=false           # Enable YouTube keyframe extraction (default: false)
```

#### File Serving API

Files are served via a unified endpoint with range request support for audio streaming:

```
GET /api/v1/files/{bucket}/{path}
```

- **bucket**: One of `images`, `podcasts`, or `audio-digests`
- **path**: File path within the bucket (e.g., `2025/01/24/filename.mp3`)

Features:
- Content-Type detection via file extension
- Range request support for audio/video seeking
- Signed URL redirect for cloud storage (S3, Supabase)
- Cache headers for performance

#### Supabase Storage Setup

1. In Supabase Dashboard, go to **Storage** > **New bucket**
2. Create a bucket named `images` (or your preferred name)
3. Set bucket privacy (public for direct URLs, private for authenticated access)
4. Go to **Project Settings > API > S3 Access Keys**
5. Generate S3 access keys and add to your `.env`:
   - `SUPABASE_ACCESS_KEY_ID`
   - `SUPABASE_SECRET_ACCESS_KEY`

> **Note**: S3 access keys provide full storage access. Keep them secure and never expose them to clients.

### Crawl4AI Setup (Optional)

Crawl4AI provides JavaScript-heavy page extraction as a fallback when Trafilatura returns insufficient content.

#### Option A: Docker Server (Recommended)

```bash
make crawl4ai-up  # Start Crawl4AI Docker server on port 11235
```

Configure in `.env` or profile:
```bash
CRAWL4AI_ENABLED=true
CRAWL4AI_SERVER_URL=http://localhost:11235
CRAWL4AI_CACHE_MODE=bypass        # bypass/enabled/disabled/read_only/write_only
CRAWL4AI_PAGE_TIMEOUT=30000       # Page load timeout in ms
```

#### Option B: Local Install

```bash
uv pip install -e ".[crawl4ai]"   # Install crawl4ai optional dependency
crawl4ai-setup                     # Download browser (Chromium via Playwright)
crawl4ai-doctor                    # Verify installation
```

Configure in `.env`:
```bash
CRAWL4AI_ENABLED=true
# No CRAWL4AI_SERVER_URL → uses local AsyncWebCrawler in-process
```

#### Settings Reference

| Variable | Default | Description |
|----------|---------|-------------|
| `CRAWL4AI_ENABLED` | `false` | Feature flag — must explicitly enable |
| `CRAWL4AI_SERVER_URL` | _(none)_ | Remote server URL; if set, uses HTTP mode |
| `CRAWL4AI_CACHE_MODE` | `bypass` | Cache strategy for extracted content |
| `CRAWL4AI_PAGE_TIMEOUT` | `30000` | Page load timeout (ms) |

### Observability Variables (Optional)

The newsletter aggregator supports pluggable observability via a provider factory pattern. Two layers work together:

1. **LLM Observability**: Traces LLM calls (model, tokens, prompt/completion) via the selected provider
2. **Infrastructure Telemetry**: Auto-instruments FastAPI, SQLAlchemy, and httpx via OpenTelemetry

```bash
# Provider selection (default: langfuse)
OBSERVABILITY_PROVIDER=langfuse      # langfuse, noop, opik, braintrust, or otel

# OpenTelemetry infrastructure (auto-instrumentation)
OTEL_ENABLED=false                   # Enable OTel auto-instrumentation
OTEL_SERVICE_NAME=newsletter-aggregator
OTEL_EXPORTER_OTLP_ENDPOINT=        # OTLP HTTP endpoint
OTEL_EXPORTER_OTLP_HEADERS=         # Comma-separated key=value pairs
OTEL_LOG_PROMPTS=false               # Log prompt/completion text (PII risk)

# OTel Log Bridge (requires OTEL_ENABLED=true)
OTEL_LOGS_ENABLED=true               # Enable log bridge to OTLP export (default: true)
OTEL_LOGS_EXPORT_LEVEL=WARNING       # Min level for OTLP export (DEBUG/INFO/WARNING/ERROR)
LOG_FORMAT=json                      # Console output: "json" (default) or "text"

# Opik (Comet Cloud or self-hosted)
OPIK_API_KEY=                        # Comet Cloud API key
OPIK_WORKSPACE=                      # Comet Cloud workspace
OPIK_PROJECT_NAME=newsletter-aggregator

# Langfuse (default — native SDK v4, self-hosted or cloud)
LANGFUSE_PUBLIC_KEY=                 # From Langfuse Settings > API Keys
LANGFUSE_SECRET_KEY=                 # From Langfuse Settings > API Keys
LANGFUSE_BASE_URL=https://us.cloud.langfuse.com  # US region (or https://cloud.langfuse.com for EU, http://localhost:3100 for self-hosted)
LANGFUSE_SAMPLE_RATE=1.0            # Trace sampling rate (0.0-1.0, default: all)
LANGFUSE_DEBUG=false                 # Enable Langfuse SDK debug logging
LANGFUSE_ENVIRONMENT=                # Environment tag (production, staging, development)

# Braintrust (cloud — available via OBSERVABILITY_PROVIDER=braintrust override)
BRAINTRUST_API_KEY=                  # Required when using braintrust provider
BRAINTRUST_PROJECT_NAME=newsletter-aggregator
BRAINTRUST_API_URL=https://api.braintrust.dev

# Health checks
HEALTH_CHECK_TIMEOUT_SECONDS=5       # Timeout for readiness probe checks
```

**Provider quick-start examples**:

```bash
# Langfuse Cloud US (default for Railway/production)
# Uses native Langfuse SDK v4 — generation-typed observations,
# automatic cost tracking, @observe() decorators on pipeline functions
OBSERVABILITY_PROVIDER=langfuse
LANGFUSE_PUBLIC_KEY=pk-lf-xxx
LANGFUSE_SECRET_KEY=sk-lf-xxx
OTEL_ENABLED=true
# Optional: LANGFUSE_ENVIRONMENT=production

# Langfuse Cloud EU
LANGFUSE_BASE_URL=https://cloud.langfuse.com

# Langfuse self-hosted (for local dev without cloud)
OBSERVABILITY_PROVIDER=langfuse
LANGFUSE_PUBLIC_KEY=pk-lf-xxx        # From localhost:3100 Settings > API Keys
LANGFUSE_SECRET_KEY=sk-lf-xxx
LANGFUSE_BASE_URL=http://localhost:3100
OTEL_ENABLED=true

# Braintrust (cloud — available as override)
OBSERVABILITY_PROVIDER=braintrust
BRAINTRUST_API_KEY=sk-xxx
OTEL_ENABLED=true
OTEL_EXPORTER_OTLP_ENDPOINT=https://api.braintrust.dev/otel/v1/traces

# Opik (self-hosted via Docker)
OBSERVABILITY_PROVIDER=opik
OTEL_ENABLED=true
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:5173/api/v1/private/otel

# Generic OTel (any OTLP backend — Jaeger, Grafana Tempo, etc.)
OBSERVABILITY_PROVIDER=otel
OTEL_ENABLED=true
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
```

**Testing with local Opik (Docker)**:

A `docker-compose.opik.yml` is included to run Opik self-hosted alongside your normal dev stack. Make targets simplify management:

```bash
# Recommended: Use make targets
make opik-up          # Start Opik stack (waits for health check)
make dev-opik         # Start API with PROFILE=local-opik (verifies Opik first)

# View traces
open http://localhost:5174    # Opik UI

# Stop when done
make opik-down
```

**Manual Docker commands** (alternative):

```bash
# Start your normal stack (postgres, redis, neo4j)
docker compose up -d

# Start Opik (separate Docker project — no port conflicts)
docker compose -f docker-compose.opik.yml -p opik up -d

# Wait ~60s for Opik backend to run migrations, then open:
#   Opik UI:   http://localhost:5174
#   Opik API:  http://localhost:8080
```

**Configuration options**:

**Option A: Use the local-opik profile (Recommended)**:

```bash
export PROFILE=local-opik
make api
```

The `local-opik` profile automatically configures all Opik settings.

**Option B: Configure `.env` manually**:

```bash
OBSERVABILITY_PROVIDER=opik
OTEL_ENABLED=true
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:5174/api/v1/private/otel  # Required for infra tracing
OPIK_PROJECT_NAME=newsletter-aggregator
OTEL_LOG_PROMPTS=true                   # Optional: see prompt/completion text in Opik
```

> **Note**: `OTEL_EXPORTER_OTLP_ENDPOINT` is required for infrastructure tracing (FastAPI, SQLAlchemy, httpx auto-instrumentation). Without it, `setup_otel_infrastructure` returns early and only LLM-level spans from the Opik provider will appear. Set it to Opik's OTLP endpoint for full end-to-end visibility.

Run the app and trigger an LLM call (chat, summarizer, etc.) — traces appear in the Opik UI at `http://localhost:5174`.

**Port isolation**:
- Opik UI: port **5174** (not 5173, to avoid Vite conflict)
- Opik API: port 8080
- Opik's internal Redis and Python backend are **not** exposed to the host

This means you can run Vite dev server (5173), FastAPI (8000), and Opik (5174, 8080) simultaneously.

**Verification**:

```bash
# Verify Opik is healthy and receives traces
make verify-opik
```

**Tear down when done**:

```bash
make opik-down
# Or: docker compose -f docker-compose.opik.yml -p opik down
```

**Frontend OTel tracing** (browser → backend trace propagation):

```bash
# In web/.env (or passed at build time)
VITE_OTEL_ENABLED=true               # Enable browser trace propagation + Web Vitals
```

When enabled, the frontend:
- Auto-instruments all `fetch()` calls with W3C `traceparent` headers
- Measures Core Web Vitals (LCP, INP, CLS, FCP, TTFB) as OTel spans
- Captures React Error Boundary crashes with trace correlation
- Exports traces via backend proxy (`POST /api/v1/otel/v1/traces`)

**Requirements**: Backend OTel must also be enabled (`OTEL_ENABLED=true`) for the OTLP proxy to accept traces.

**Health endpoints**:
- `GET /health` — Liveness probe (always 200 if process alive)
- `GET /ready` — Readiness probe (200 if database OK, 503 otherwise)

### Durable Workflow Alerting (Optional)

Terminal workflow telemetry is always derived from durable terminal-event
evidence. External delivery is separately default-off:

```bash
WORKFLOW_ALERT_SINK=noop
```

Use `webhook` only after the additive alert migrations are applied and an
idempotent HTTPS receiver is ready. Endpoint, origin, and host values are
deployment configuration; the signing secret belongs only in an environment,
profile secret, OpenBao, or the deployment platform's secret store.

```bash
WORKFLOW_ALERT_SINK=webhook
WORKFLOW_ALERT_WEBHOOK_ENDPOINT=https://alerts.staging.example/webhook
WORKFLOW_ALERT_WEBHOOK_SECRET=<at-least-32-random-characters>
WORKFLOW_ALERT_DIAGNOSTIC_ORIGIN=https://api.staging.example
WORKFLOW_ALERT_ALLOWED_HOSTS=alerts.staging.example

WORKFLOW_ALERT_TIMEOUT_SECONDS=10
WORKFLOW_ALERT_LEASE_SECONDS=60
WORKFLOW_ALERT_MAX_ATTEMPTS=5
WORKFLOW_ALERT_BASE_BACKOFF_SECONDS=30
WORKFLOW_ALERT_MAX_BACKOFF_SECONDS=3600
WORKFLOW_ALERT_MAX_RETRY_AFTER_SECONDS=3600
WORKFLOW_ALERT_DELIVERY_MAX_AGE_SECONDS=604800
WORKFLOW_ALERT_RETENTION_DAYS=30
WORKFLOW_ALERT_EXHAUSTED_RETENTION_DAYS=90
WORKFLOW_ALERT_BATCH_SIZE=50
```

`WORKFLOW_ALERT_ALLOWED_HOSTS` is a comma-separated exact-host allowlist. Do
not use wildcards, URLs, paths, or CIDR values. Delivery resolves and validates
the configured hostname both before sending and at the socket connection
boundary. Production rejects redirects, credentials in URLs, non-HTTPS
destinations, and loopback, private, link-local, multicast, unspecified, or
metadata addresses. The diagnostic origin must be a bare HTTPS origin with no
userinfo, path, query, or fragment.

The lease must exceed the transport timeout by at least five seconds. Backoff,
attempt, delivery-age, batch, and retention values are validated at startup.
Delivered and permanent-failure evidence uses the normal retention horizon;
exhausted evidence uses the longer exhausted horizon. Pending or actively
leased evidence is never deleted by retention.

For profile-based deployments, keep public policy in the environment/profile
and resolve secrets from `.secrets.yaml` (local only), OpenBao, or Railway's
protected variables. For example, a gitignored local secret file may contain:

```yaml
WORKFLOW_ALERT_WEBHOOK_SECRET: replace-with-a-random-secret
```

Never add the webhook secret, receiver administration token, endpoint, or
diagnostic origin through the generic database-backed settings API. Alert
transport keys are explicitly denied by that API so plaintext values cannot be
stored or returned there.

The staging proof receiver is stricter than the general sink contract: it will
not report ready or accept a request unless both its administration token and a
signing secret of at least 32 characters are configured. The verifier also
requires the API deployment to use `ENVIRONMENT=staging` and expose a trusted
Railway commit SHA; a caller-provided staging label or revision is not accepted
as deployment proof. The API submission response and the worker-persisted alert
envelope carry closed release revision/provenance fields so the verifier can
reject a mixed-revision rollout instead of relying only on transient health
checks.

### Graph Database (Neo4j or FalkorDB)

The knowledge graph supports pluggable backends via the `GRAPHDB_PROVIDER` setting:

| Provider | Mode | Description |
|----------|------|-------------|
| `neo4j` | `local` | Docker Neo4j (default) |
| `neo4j` | `cloud` | Neo4j AuraDB |
| `falkordb` | `local` | Docker FalkorDB |
| `falkordb` | `cloud` | Hosted FalkorDB (Railway) |
| `falkordb` | `embedded` | FalkorDB Lite (testing only) |

Configuration:

```bash
# Switch to FalkorDB locally
export PROFILE=local-falkordb

# Or set environment variables directly
export GRAPHDB_PROVIDER=falkordb
export GRAPHDB_MODE=local
export FALKORDB_HOST=localhost
export FALKORDB_PORT=6379
```

**FalkorDB variables** (when `GRAPHDB_PROVIDER=falkordb`):

```bash
# Local Docker FalkorDB
FALKORDB_HOST=localhost                # FalkorDB host (default: localhost)
FALKORDB_PORT=6379                     # FalkorDB port (default: 6379)
FALKORDB_DATABASE=newsletter_graph     # Graph name (default: newsletter_graph)

# Cloud/Railway FalkorDB (GRAPHDB_MODE=cloud)
FALKORDB_CLOUD_HOST=falkordb.railway.internal  # Internal Railway hostname
FALKORDB_CLOUD_PORT=6379               # Cloud port (default: 6379)
FALKORDB_CLOUD_PASSWORD=              # Auth password (if enabled)
```

**Available profiles**:
- `local-falkordb` — Local development with Docker FalkorDB
- `railway-falkordb` — Railway deployment with FalkorDB instead of Neo4j AuraDB

> **Note**: The legacy `neo4j_provider` setting is deprecated. Use `graphdb_provider` + `graphdb_mode` instead. The old field is auto-mapped with a deprecation warning.

### Optional Variables

```bash
# Gmail Ingestion
GMAIL_CREDENTIALS_FILE=credentials.json
GMAIL_TOKEN_FILE=token.json

# Substack / X browser sessions: captured by `aca auth session substack|x`,
# never typed by hand (see "Browser-Session and X Bookmarks Variables" below)

# Email Delivery (production only)
SENDGRID_API_KEY=...

# Model Configuration (override defaults)
MODEL_SUMMARIZATION=claude-haiku-4-5
MODEL_THEME_ANALYSIS=claude-sonnet-5-6
MODEL_DIGEST_CREATION=claude-sonnet-5-6
MODEL_HISTORICAL_CONTEXT=claude-haiku-4-5

# Document Parsing (Docling)
ENABLE_DOCLING=true                    # Enable Docling parser (default: true)
DOCLING_ENABLE_OCR=false               # Enable OCR for scanned documents (default: false)
DOCLING_MAX_FILE_SIZE_MB=100           # Maximum file size for Docling (default: 100MB)
DOCLING_TIMEOUT_SECONDS=300            # Processing timeout (default: 300s)

# Podcast Ingestion (STT)
PODCAST_STT_PROVIDER=openai             # STT provider (default: openai)
PODCAST_MAX_DURATION_MINUTES=120        # Max audio length for transcription (default: 120)
PODCAST_TEMP_DIR=/tmp/podcast_audio     # Temp directory for audio downloads
```

See [Model Configuration](MODEL_CONFIGURATION.md) for detailed model selection options.

### Browser-Session and X Bookmarks Variables (Optional)

| Variable (setting) | Default | Purpose |
|--------------------|---------|---------|
| `SUBSTACK_SESSION_COOKIE` | unset | Substack `substack.sid` cookie. Written by `aca auth session substack`; required by `aca ingest substack` |
| `X_AUTH_TOKEN`, `X_CT0` | unset | X `auth_token` and `ct0` cookies. Written together by `aca auth session x`; both required by `aca ingest x-bookmarks` |
| `BROWSER_PROFILES_DIR` (`browser_profiles_dir`) | `~/.aca/browser-profiles` | Playwright profiles of `aca auth session`; excluded from backup and sync |
| `SUBSTACK_REQUEST_DELAY_S` (`substack_request_delay_s`) | `1.0` (0-30) | Pause between Substack post-detail requests |
| `X_BOOKMARKS_PAGE_DELAY_S` (`x_bookmarks_page_delay_s`) | `1.0` (0-60) | Pause between X Bookmarks GraphQL pages |
| `NEWS_ORIGINALS_PER_DAY` (`news_originals_per_day`) | `50` (0-500) | Most original articles the pipeline adds for a day of news from roundups; `0` adds none |
| `X_BOOKMARKS_MAX_EXPANDED_LINKS` (`x_bookmarks_max_expanded_links`) | `50` (0-1000) | Most linked-article `url` operations one X bookmarks run submits when `expand_links` is on |

The three cookie keys never belong in `.env` by hand: capture them (see
[Browser-Session Capture](#browser-session-capture)). Each sink also stores
`<KEY>_SAVED_AT`. The X bookmarks adapter keeps two pieces of state as
database setting overrides, not configuration: `x_bookmarks.graphql_query_id`
(the last working GraphQL query ID, rediscovered automatically when X rotates
it) and `x_bookmarks.backfill_cursor`.

On the self-hosted gx-10 host, three more variables in `/etc/aca/aca.env` keep
the API and OpenBao on loopback behind `tailscale serve`; details in
[Tailnet Exposure](TAILNET.md):

| Variable | gx-10 value | Default elsewhere | Purpose |
|----------|-------------|-------------------|---------|
| `ACA_API_HOST` | `127.0.0.1` | `0.0.0.0` | `uvicorn --host` in `docker-entrypoint.sh` |
| `ACA_FORWARDED_ALLOW_IPS` | `127.0.0.1` | `*` | `uvicorn --forwarded-allow-ips`; the login rate limiter keys on the forwarded client IP |
| `ACA_BAO_BIND_ADDR` | `127.0.0.1` | `127.0.0.1` | Host IP that `deploy/gx10/docker-compose.gx10.yml` publishes OpenBao's port 8200 on |

## Gmail API Setup

### 1. Create Google Cloud Project

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create new project: "Newsletter Aggregator"
3. Enable Gmail API

### 2. Create OAuth Credentials

1. Navigate to **APIs & Services > Credentials**
2. Create **OAuth 2.0 Client ID**
3. Application type: **Desktop app**
4. Download credentials as `credentials.json`
5. Place in project root

### 3. First-Time Authorization

```bash
# Paste the Desktop client JSON (no SCP). End with Ctrl-D:
aca auth gmail --credentials-json - --no-browser

# Log in locally (opens a browser, or prints a URL)
aca auth gmail

# SSH / no browser: print the URL and wait on localhost:8091
aca auth gmail --no-browser
# From your laptop: ssh -L 8091:127.0.0.1:8091 <this-host>

# Re-consent / replace an existing token
aca auth gmail --force

# Push the token to a secret sink after login (values are never printed)
aca auth gmail --to bao            # PATCH into OpenBao secret/newsletter (+ _SAVED_AT)
aca auth gmail --to railway        # Railway variable on the linked project
aca auth gmail --to secrets-file   # upsert into .secrets.yaml (mode 0600)
# --deploy still works for one release as a deprecated alias for --to railway

# Check local + Railway token state
aca auth status
```

`aca ingest gmail` will **not** open a browser. Workers are headless: they
use `token.json` or `GMAIL_OAUTH_TOKEN_JSON`. `aca manage setup-gmail` is an
alias for `aca auth gmail`.

## Browser-Session Capture

Substack paid posts and X bookmarks authenticate with browser session cookies.
Capture them with one command per site instead of copying them out of DevTools:

| Command | Cookies (domain) | Keys written |
|---------|------------------|--------------|
| `aca auth session substack` | `substack.sid` (`substack.com`) | `SUBSTACK_SESSION_COOKIE` |
| `aca auth session x` | `auth_token` + `ct0` (`x.com`) | `X_AUTH_TOKEN`, `X_CT0` |

Run it on a machine with a display (your workstation). Playwright must be
installed there (`pip install 'playwright==1.62.0' && playwright install chromium`;
it is also part of the `release-smoke` extra).

```bash
aca auth session substack                    # default sink: bao if BAO_ADDR is set, else secrets-file
aca auth session x --to bao                  # KV v2 PATCH into BAO_MOUNT_PATH/BAO_SECRET_PATH (default secret/newsletter)
aca auth session substack --to secrets-file  # upsert into .secrets.yaml (SECRETS_FILE, mode 0600)
aca auth session x --to railway              # set the variables on the linked Railway service
aca auth session x --timeout 600             # wait longer for the login (default 300 s)
aca auth session x --headless                # no window; only when the saved profile is still logged in
```

The command opens Chromium on a dedicated profile under
`~/.aca/browser-profiles/<site>` (mode 0700; `BROWSER_PROFILES_DIR` moves it;
never copied by `aca backup` or `aca sync`, see
[Backup & Restore](BACKUP_RESTORE.md)). It returns at once when the profile
already holds the cookies, otherwise it opens the login page and waits up to
`--timeout` seconds. It then proves the cookies with one authenticated request
(`https://substack.com/api/v1/subscriptions`, or X's `account/settings.json`)
and writes nothing if the site refuses them. All of a site's keys go out in one
write, each with a `<KEY>_SAVED_AT` timestamp, so the X pair never lands torn.
Output names cookies, domains, keys and the sink, never a value. Nothing is
scheduled: re-run the command when `aca auth status` or an alert reports
`session_expired` or `credentials_missing`.

- **`--to bao` on gx-10.** The workstation needs `BAO_ADDR`
  (`https://gx-10.<tailnet>.ts.net:8200`, see [TAILNET.md](TAILNET.md)) and the
  patch-only `newsletter-workstation` AppRole. Run
  `python scripts/bao_seed_newsletter.py --with-session-roles` once on gx-10 as
  the OpenBao admin; it also gives the worker's `newsletter-app` role the `patch`
  capability it needs to write a rotated X `ct0` back. See
  [OpenBao session roles](OPENBAO.md#session-credential-roles-workstation-and-worker).
  The sink PATCHes only its own keys and never creates the secret path.
- **`--to railway`** hands the value to `railway variables --set KEY=VALUE`,
  so it is briefly visible in the local process list. Prefer `bao`.
- **No argv cookies.** No command takes a cookie value as an argument (the old
  `aca ingest substack-sync --session-cookie` example put the cookie in shell
  history and `ps` output, and that command no longer exists). Do not export a
  cookie on a command line either.
- **No display at hand?** On a laptop with the Chrome extension, logged in to
  the site, use the popup's **Sync Substack session** / **Sync X session**
  button. It posts the cookies to `PUT /api/v1/browser-sessions/<site>` on the
  tailnet API, which validates them and PATCHes OpenBao (see
  [TAILNET.md](TAILNET.md#browser-session-sync-endpoint) and
  [extension/README.md](../extension/README.md#sync-sessions)).

Check the result with `aca auth status` (add `--json` for one JSON document):
one row per session with presence, source, `saved_at`, `last_verified_at` and
the refresh command, and never a value.

**Where the worker reads the cookies.** A long-running worker resolves these
three keys on every request through the live credential provider: the OpenBao
cache first (refreshed by the AppRole token manager, so a new capture takes
effect without a restart), then `Settings` (environment, profile, or
`.secrets.yaml` via `${SUBSTACK_SESSION_COOKIE:-}`, `${X_AUTH_TOKEN:-}`,
`${X_CT0:-}` in `profiles/base.yaml`). Railway reads them from its variables
(allowlisted in `settings/deploy/railway_secrets.yaml` for the interim; see
[Deploy Secrets](DEPLOY_SECRETS.md)).

## Substack API Setup

The `substack` source type holds **paid** subscriptions only; free
publications are ingested as `rss` sources at `<publication>/feed`, so a
publication is never ingested twice.

1. Capture the session: `aca auth session substack`
   ([Browser-Session Capture](#browser-session-capture)).
2. Sync your subscriptions into source overrides (see below), or list paid
   publications in `sources.d/substack.yaml` and free ones in
   `sources.d/rss.yaml` by hand.
3. Ingest: `aca ingest substack --wait`.

### Syncing Substack subscriptions

`aca sources sync substack` lists your subscriptions through the session and
shows what it would add; nothing is written without `--apply`:

```bash
aca sources sync substack                  # dry run: planned adds and conflicts
aca sources sync substack --apply          # write the new source overrides
aca sources sync substack --apply --prune  # also disable ones you unsubscribed from
```

- A paid publication becomes a `substack` override and a free one an `rss`
  override at `<publication>/feed`. Rows it writes are marked
  `managed_by = substack-sync`.
- A publication you already configured, in YAML or the database, enabled or
  disabled, is never changed. If you configured it under the other type (for
  example a paid publication as an RSS feed), the sync reports a **conflict**
  and leaves it to you.
- When a publication it added moves between free and paid, `--apply` disables
  its old row and adds the new type.
- `--prune` disables, never deletes, sync-managed rows for publications you no
  longer subscribe to. It never touches rows you added yourself, and it refuses
  to run when Substack returns no subscriptions.
- A missing or expired session fails with `credentials_missing` or
  `session_expired` and the refresh command, and writes nothing.

The same sync is `POST /api/v1/sources/sync/substack` with
`{"apply": false, "prune": false}` (admin key). The CLI uses it by default and
falls back to the local database with `--direct`.

Every archive and post request of `aca ingest substack` carries the session
cookie, so paid posts are stored in full. Without a cookie the run sends
nothing and fails with `credentials_missing` (zero rows); run
`aca auth session substack`. A paid post stored as a teaser (fetched without
access) is replaced by its full body, and summarized again, on the next run
that can read it. Post requests are paced by `SUBSTACK_REQUEST_DELAY_S`
(default `1.0` seconds). A 403 on a single post (for example a founding-only
post on a paid-tier subscription) keeps that post's teaser; the run fails with
`session_expired` only when the session probe also rejects the cookie.

## X Bookmarks Setup

Ingests your own X bookmarks (`aca ingest x-bookmarks`) with the `auth_token` +
`ct0` session. The source ships disabled in `sources.d/x_bookmarks.yaml`.

```bash
aca auth session x                        # capture X_AUTH_TOKEN + X_CT0
aca auth status                           # the x row must be present
aca sources enable x_bookmarks:account    # or set enabled: true in sources.d/x_bookmarks.yaml
aca ingest x-bookmarks --wait
```

| Field (`sources.d/x_bookmarks.yaml`) | Default | Meaning |
|--------------------------------------|---------|---------|
| `max_entries` | `100` in the shipped file | Rows written per run, newest first (1-10000) |
| `expand_links` | `false` | Also submit each bookmarked post's outbound article link as its own `url` ingestion |

Readiness fails closed: without both cookies the source reports
`credentials_missing`; a session X refused reports `session_expired`. Either way
the run writes nothing. When X rotates `ct0`, the worker writes the pair back
to OpenBao itself (this needs the `patch` capability from
`--with-session-roles`; a failed write-back never fails the run), so a
re-capture is normally needed only when `auth_token` expires. Command options,
incremental behaviour and the backfill cursor are in the
[User Guide](USER_GUIDE.md#x-bookmarks).

## Database source overrides

Source definitions normally live in `sources.d/` (falling back to `sources.yaml`,
then legacy source files). Database source overrides are a runtime management layer
over that baseline; they do not replace version-controlled configuration.

### Precedence and availability

A database override with the same natural source identity takes precedence over
YAML. A disabled override remains management-visible but is excluded from
ingestion selection, so it can shadow a YAML source. Removing its database row
restores a YAML definition when one exists; removing a database-only row removes
the source entirely.

The loader is deliberately **fail-open** if the database cannot be read: it
logs the lookup at debug level and continues with the YAML/legacy baseline. This
preserves ingestion continuity; it does not prove an intended override applied,
and management writes still require a reachable database.

### Management interfaces

Use the CLI for the ordinary lifecycle:

```bash
aca sources list
aca sources add blog --url https://www.normaltech.ai/ --name "Normal Tech"
aca sources disable 'blog:https://www.normaltech.ai/'
aca sources enable 'blog:https://www.normaltech.ai/'
aca sources remove 'blog:https://www.normaltech.ai/'
aca sources sync substack --apply   # add your Substack subscriptions (see Substack API Setup)
```

`aca sources list` shows the complete merged catalog, including `origin` and
enabled state. `GET /api/v1/sources` returns the same complete, unpaginated
operator catalog plus grouped content counts; it is not content history.

Outside credential-free local development, source routes accept an authenticated
owner `session` cookie or `X-Admin-Key`; write routes retain that check as
defense in depth. Prefer an environment variable for scripting:

```bash
export ACA_API_BASE=https://your-app.example
export ACA_ADMIN_KEY='replace-with-admin-key'

# GET: complete catalog
curl --fail-with-body -H "X-Admin-Key: $ACA_ADMIN_KEY" \
  "$ACA_API_BASE/api/v1/sources"

# POST: full-config upsert; the discriminator belongs inside config.
curl --fail-with-body -X POST -H "Content-Type: application/json" \
  -H "X-Admin-Key: $ACA_ADMIN_KEY" "$ACA_API_BASE/api/v1/sources" \
  --data '{"config":{"type":"rss","url":"https://example.com/feed.xml"}}'

# PATCH: only enabled state. Public keys must be URL-encoded in paths.
curl --fail-with-body -X PATCH -H "Content-Type: application/json" \
  -H "X-Admin-Key: $ACA_ADMIN_KEY" \
  "$ACA_API_BASE/api/v1/sources/blog%3Ahttps%3A%2F%2Fwww.normaltech.ai%2F" \
  --data '{"enabled":false}'

# DELETE: removes the database override; a YAML definition may reappear.
curl --fail-with-body -X DELETE -H "X-Admin-Key: $ACA_ADMIN_KEY" \
  "$ACA_API_BASE/api/v1/sources/blog%3Ahttps%3A%2F%2Fwww.normaltech.ai%2F"
```

The nested `config.type` is authoritative. Request models tolerate unknown top-level
siblings for compatibility, so a legacy top-level `type` is ignored and must
not be used as a second discriminator. POST/PATCH return `source_key`,
`version`, `origin`, and `enabled`; new rows begin at version 1. DELETE
returns `{ "source_key": "…", "deleted": true }`. GET omits mutation version
and does not distinguish a database-only row from a YAML shadow. Use the generic
deletion warning: **“Remove database override; a YAML definition may reappear.”**

Source routes retain legacy response families: semantic or missing-key failures
are `400`/`404` `{ "detail": "…" }`; malformed bodies are `422`
`{ "detail": [ValidationError, …] }`; and authentication failures are
`401`/`403` `{ "error", "detail", "trace_id"? }`. Missing credentials are
401; an explicitly invalid admin key is 403.

### Obsidian management boundary

Ordinary sources use public natural keys such as
`blog:https://www.normaltech.ai/`. Obsidian's internal natural identity is
worker-local, while its public management identity is an HMAC-derived opaque
`src_<20 hexadecimal characters>` key. Use only that opaque key returned by
list/write responses for PATCH and DELETE. Do not place `vault_id`,
`vault_path`, `ingest_folder`, private tags, or an
`obsidian_vault:<locator>` natural key in a public management URL.

Trusted CLI/API callers may submit full Obsidian configuration, but public
responses never echo it. Application source-management audit paths and failure
logs redact non-public locators; independently configured proxy access logs are
outside that guarantee. The browser has no Obsidian create/edit form because it
cannot inspect worker mounts or allowed roots. It shows existing rows only with
a generic label and opaque key, and may enable, disable, or remove an override.

Readwise is supported by the browser quick-add form, including its reviewed
`source_types` and `include_deleted` fields. Advanced options remain
available through YAML, CLI, or direct API use.

### Migration, backup, and recovery

Alembic revision `c3d4e5f6a7b8` creates `source_overrides`; use the normal
migration before relying on overrides:

```bash
alembic upgrade head
```

Before changing or recovering this table, take and verify a database backup.
Use `aca backup run`, `aca backup verify`, and
[BACKUP_RESTORE.md](BACKUP_RESTORE.md), or the provider-approved PostgreSQL
procedure. Overrides can hold operator intent not recoverable from YAML.

The historical migration only guards against an existing table name; it does
**not** validate or repair a manually created incompatible `source_overrides`
table. There is no schema doctor or automatic repair command. Place recovery
under change control, preserve a verified backup, and have a qualified operator
rename or remove the manual table before creating a migration-managed table when
the revision is not recorded. If migration history may already claim it,
restore/reconcile from backup with a DBA; do not blindly rerun Alembic or edit
the migration ledger.

## Obsidian Vault Setup

Ingests Obsidian Web Clipper notes from a worker-local vault folder. Read-only:
nothing is ever written back into the vault.

Set these on the worker that owns the mount — readiness fails closed without
them, and no path ever appears in a payload, response, log, or alert:

```bash
OBSIDIAN_ALLOWED_ROOTS=/srv/obsidian          # comma-separated absolute roots
OBSIDIAN_COMPATIBLE_WORKER=true               # this worker can see the mount
CONFIGURED_SOURCE_KEY_SECRET=<32+ byte secret>  # derives opaque source keys
```

Then copy `sources.d/obsidian-vault.yaml.example` to
`sources.d/obsidian-vault.yaml`, point `vault_path` inside an allowed root, and
run `aca ingest obsidian-vault --wait`.

The vault must be readable by the worker process itself. A vault on a laptop
cannot be reached from a Railway deployment — run a worker where the vault lives.

Full details, including the required clip frontmatter, the Web Clipper property
template, sync-provider settling, and the troubleshooting table, are in
[docs/OBSIDIAN_VAULT_INGEST.md](OBSIDIAN_VAULT_INGEST.md).

## Upgrading to PostgreSQL 17

If upgrading from PG15/16 to PG17, PostgreSQL major versions are not binary-compatible. Existing data volumes must be recreated.

### Local Development (docker-compose)

```bash
# Stop services and destroy existing volumes
docker compose down -v

# Pull updated images and start
docker compose up -d

# Re-run all migrations
alembic upgrade head
```

### Railway Production

> **Railway is retired.** It hosted production until the October 2026 security
> incident; both Railway projects were deleted on 2026-11-15. Production runs on
> the gx-10: see [GX-10 Handoff](GX10_HANDOFF.md) and the [update runbook](runbooks/gx10-update.md).
> Kept for reference only; for the gx-10, follow the update runbook.

1. Take and verify a backup with `aca backup run` and `aca backup verify`
2. Push the new GHCR image (`newsletter-postgres:17-railway`)
3. Update the Railway service to use the new image
4. Recreate the volume and restore from backup
5. Run `alembic upgrade head`

### CI

No migration needed — CI service containers are ephemeral.

## Troubleshooting

### Database Connection Issues

```bash
# Verify PostgreSQL is running
docker ps | grep postgres

# Test connection
psql $DATABASE_URL -c "SELECT 1"

# Reset database (WARNING: destroys all data)
docker compose down -v
docker compose up -d
alembic upgrade head
```

### Import Errors

```bash
# Ensure virtual environment is activated
source .venv/bin/activate

# Reinstall dependencies
uv sync --frozen --extra dev
```

### API Key Issues

```bash
# Verify API keys are set
echo $ANTHROPIC_API_KEY

# Test API connectivity
python -c "from anthropic import Anthropic; print(Anthropic(api_key='$ANTHROPIC_API_KEY').models.list())"
```

### Migration Conflicts

```bash
# Check current migration state
alembic current

# Rollback one migration
alembic downgrade -1

# Re-apply migrations
alembic upgrade head
```

## Tauri Desktop Development

To build the desktop app, you need the Rust toolchain in addition to the standard web development setup.

### Prerequisites

1. **Rust toolchain**: Install via [rustup](https://rustup.rs/):
   ```bash
   curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
   ```

2. **System dependencies** (Linux only):
   ```bash
   sudo apt-get install -y libwebkit2gtk-4.1-dev libappindicator3-dev librsvg2-dev patchelf libssl-dev
   ```

3. **Tauri CLI**: Included as a devDependency — no global install needed.

### Development

```bash
cd web
pnpm tauri:dev     # Start Tauri dev mode (Vite HMR + native window)
pnpm tauri:build   # Production build for current platform
```

### Build Targets

| Platform | Output |
|----------|--------|
| macOS | `.dmg` installer, `.app` bundle |
| Windows | `.msi` installer, `.exe` |
| Linux | `.deb`, `.AppImage`, `.rpm` |

### Troubleshooting

- **macOS**: If build fails with code signing errors, run `pnpm tauri build -- --no-bundle` for unsigned dev builds.
- **Linux**: Ensure `webkit2gtk-4.1` dev package is installed (not `webkit2gtk-4.0`).
- **Windows**: WebView2 runtime is pre-installed on Windows 10/11. For older systems, the installer includes it.

## Next Steps

- **[Configure your models](MODEL_CONFIGURATION.md)** - Select LLMs and providers
- **[Run development commands](DEVELOPMENT.md#development-commands)** - Start processing newsletters
- **[Review content guidelines](CONTENT_GUIDELINES.md)** - Understand digest quality standards
