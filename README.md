# Agentic Newsletter Aggregator

Use an agentic AI solution to summarize AI newsletters into daily and weekly digests.

## Quick Start

### Prerequisites

- Python 3.12 or higher
- Docker and Docker Compose
- [uv](https://github.com/astral-sh/uv) package manager
- API keys (Anthropic, optionally OpenAI/Google)

### Installation

1. **Install uv** (if not already installed):
```bash
# macOS/Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Windows
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"

# Or with pip
pip install uv
```

2. **Clone and setup**:
```bash
cd agentic-content-analyzer

# Create virtual environment with uv
uv venv

# Activate virtual environment
source .venv/bin/activate  # macOS/Linux
# or
.venv\Scripts\activate  # Windows
```

3. **Install dependencies**:
```bash
# Install the locked project and dev tools (pytest, ruff, mypy, pre-commit)
uv sync --frozen --extra dev
```

4. **Set up environment**:
```bash
cp .env.example .env
# Edit .env and add your API keys
```

5. **Start local services** (PostgreSQL and Neo4j):
```bash
docker compose up -d
```

6. **Initialize database**:
```bash
# Apply the existing migrations
alembic upgrade head
```

7. **Verify setup**:
```bash
# Check that all services are running
docker compose ps

# Should show postgres and neo4j as healthy
```

### Using the CLI

The `aca` CLI is installed as a Python entry point when you install the package (step 3). After activating your virtual environment, it's available as a command:

```bash
# Show all available commands
aca --help

# Verify services are connected
aca manage verify-setup

# Discover the available commands and sources
aca capabilities --json
```

See [Workflow](#workflow) for the API and worker requirements, or
[coding agents and MCP](docs/AGENT_SETUP.md) to connect an assistant.

## Project Structure

```
src/
  agents/           # Agent framework implementations
    base.py         # Abstract base classes
    claude/         # Claude SDK agents (primary)
    openai/         # OpenAI SDK agents
    google/         # Google ADK agents
    microsoft/      # MS Agent Framework agents
  ingestion/        # Content fetching
    gmail.py        # Gmail API integration
    substack.py     # RSS feed parser
  models/           # Data models (Pydantic + SQLAlchemy)
    content.py      # Content model
    summary.py      # Summary model
    digest.py       # Digest model
    revision.py     # Revision context models
  storage/          # Data persistence
    database.py     # PostgreSQL connection
    graphiti_client.py  # graphiti-core integration
  processors/       # Core processing
    summarizer.py
    theme_analyzer.py
    digest_creator.py
    digest_reviser.py  # AI-powered digest revision
  services/         # Business logic layer
    review_service.py  # Digest review operations
  delivery/         # Output channels
    email.py
    web.py
  queue/            # PostgreSQL workers
  mcp_server.py     # ACA tool server
  api/              # FastAPI app

scripts/
  review_digest.py  # Interactive digest review CLI
  generate_daily_digest.py
  generate_weekly_digest.py
```

## Workflow

Start the API and a worker as described in the [development guide](docs/DEVELOPMENT.md).
Use configured sources and wait for ingestion jobs to finish before summarizing.

```bash
aca ingest gmail
aca ingest rss
aca summarize run --wait
aca operations list
aca review list
```

See the [pipeline guide](docs/USER_GUIDE.md#the-pipeline) and
[review system](docs/REVIEW_SYSTEM.md) for digest creation and delivery.

## Development

### Database Migrations

```bash
# Create a new migration after modifying models
alembic revision --autogenerate -m "description of changes"

# Apply migrations
alembic upgrade head

# Rollback one migration
alembic downgrade -1

# View migration history
alembic history
```

### Running Tests

**Unit Tests:**
```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=src --cov-report=html

# Run specific test file
pytest tests/processors/test_processor_workflow_provenance.py

# Run specific test
pytest -k "test_newsletter_parsing"
```

**Integration Tests:**
Integration tests require dedicated test infrastructure to avoid affecting dev/prod data.

```bash
# Setup test infrastructure (one-time)
make test-setup
# Creates: PostgreSQL test DB + Neo4j test instance (port 7688)

# Run integration tests
make test-integration
# Or: pytest tests/integration/ -v

# Teardown test infrastructure (optional)
make test-teardown  # Stop but keep data
make test-clean     # Stop and delete all test data
```

**Test Infrastructure Details:**
- **PostgreSQL**: Separate `newsletters_test` database with transaction rollback
- **Neo4j**: Dedicated test instance on port 7688 (dev/prod uses 7687)
  - HTTP: http://localhost:7475
  - Bolt: bolt://localhost:7688
  - Automatic cleanup after each test (safe, isolated from dev data)

**Why separate Neo4j instance?**
Neo4j Community Edition doesn't support multiple databases. Using a separate Docker container on a different port ensures test cleanup never affects your production knowledge graph data.

### Code Quality

```bash
# Lint code
ruff check src/

# Auto-fix linting issues
ruff check --fix src/

# Type checking
mypy src/
```

### Local Services

```bash
# Start all services
docker compose up -d

# Stop all services
docker compose down

# View logs
docker compose logs -f

# View logs for specific service
docker compose logs -f postgres

# Restart a service
docker compose restart postgres

# Clean up volumes (WARNING: deletes all data)
docker compose down -v
```

### Database Access

```bash
# PostgreSQL
docker compose exec postgres psql -U newsletter_user -d newsletters

# Neo4j Browser
# Open http://localhost:7474
# Username: neo4j
# Password: newsletter_password
```

## Gmail Setup

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project or select existing
3. Enable Gmail API
4. Create OAuth 2.0 credentials (Desktop app)
5. Download credentials and save as `credentials.json` in project root
6. Run the initial authentication:
```bash
aca auth gmail
```

## Environment Variables

See `.env.example` for all configuration options. Key variables:

```bash
# Required
ANTHROPIC_API_KEY=sk-ant-xxx

# Database (defaults work with docker-compose)
DATABASE_URL=postgresql://newsletter_user:newsletter_password@localhost:5432/newsletters
NEO4J_URI=bolt://localhost:7687

# Optional (for framework comparison)
OPENAI_API_KEY=sk-xxx
GEMINI_API_KEY=xxx
```

## Documentation

- [AGENTS.md](AGENTS.md) - Shared repository instructions
- [Coding agents and MCP](docs/AGENT_SETUP.md) - Skills, tool registration and verification
- [CLAUDE.md](CLAUDE.md) - Command reference and project documentation
- [Setup](docs/SETUP.md) - Development environment and providers
- [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) - Development guide and commands
- [docs/REVIEW_SYSTEM.md](docs/REVIEW_SYSTEM.md) - Human review system documentation
- [docs/MODEL_CONFIGURATION.md](docs/MODEL_CONFIGURATION.md) - Model selection and configuration
- [docs/CONTENT_GUIDELINES.md](docs/CONTENT_GUIDELINES.md) - Content quality guidelines

## License

See [LICENSE](LICENSE) file for details.
