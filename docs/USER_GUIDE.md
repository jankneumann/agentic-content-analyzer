# User Guide

A complete guide to using the Agentic Newsletter Aggregator — from first install to daily operation.

This system helps technical leaders and developers stay informed on AI, data, and technology trends by aggregating content from newsletters, RSS feeds, YouTube, podcasts, social media, and web searches into structured daily and weekly digests.

**Deployment model**: Single-user, bring-your-own compute and storage. You own your data, run your own infrastructure, and choose your cloud providers.

---

## Table of Contents

- [Interfaces](#interfaces)
- [Getting Started](#getting-started)
  - [Prerequisites](#prerequisites)
  - [Installation](#installation)
  - [First Run](#first-run)
- [Configuration](#configuration)
  - [API Keys](#api-keys)
  - [Profiles](#profiles)
  - [Content Sources](#content-sources)
  - [Browser Sessions (Substack and X)](#browser-sessions-substack-and-x)
  - [X Bookmarks](#x-bookmarks)
  - [LLM Models](#llm-models)
- [The Pipeline](#the-pipeline)
- [Web Interface](#web-interface)
  - [Dashboard](#dashboard)
  - [Content Management](#content-management)
  - [Summaries](#summaries)
  - [Theme Analysis](#theme-analysis)
  - [Digests](#digests)
  - [Review Workflow](#review-workflow)
  - [Podcast Scripts](#podcast-scripts)
  - [Podcasts & Audio](#podcasts--audio)
  - [Audio Digests](#audio-digests)
  - [Task History](#task-history)
  - [Settings](#settings)
- [Command-Line Interface](#command-line-interface)
  - [Ingesting Content](#ingesting-content)
  - [Summarizing Content](#summarizing-content)
  - [Creating Digests](#creating-digests)
  - [Running the Full Pipeline](#running-the-full-pipeline)
  - [Reviewing Digests](#reviewing-digests)
  - [Analyzing Themes](#analyzing-themes)
  - [Generating Podcasts](#generating-podcasts)
  - [Managing Prompts](#managing-prompts)
  - [Managing Settings](#managing-settings)
  - [Job Queue Management](#job-queue-management)
- [Mobile App (Capacitor)](#mobile-app-capacitor)
- [Desktop App (Tauri)](#desktop-app-tauri)
- [Deployment](#deployment)
  - [Local Development](#local-development)
  - [Cloud Deployment (Railway)](#cloud-deployment-railway)
  - [Database Providers](#database-providers)
  - [Storage Providers](#storage-providers)
  - [Neo4j Providers](#neo4j-providers)
  - [Observability](#observability)
- [Common Recipes](#common-recipes)
- [Troubleshooting](#troubleshooting)

---

## Interfaces

The aggregator can be accessed through multiple interfaces, each suited to different use cases:

| Interface | Status | Best For |
|-----------|--------|----------|
| **Web UI** | Available | Daily operation, reviewing digests, listening to podcasts, managing settings |
| **CLI** (`aca`) | Available | Automation, scripting, pipeline orchestration, power users |
| **Mobile App** (Capacitor) | Planned | On-the-go reading, push notifications, commute listening |
| **Desktop App** (Tauri) | Planned | Native OS integration, system tray, offline access |

The web UI and CLI share the same backend API, so anything done in one is immediately reflected in the other. The mobile and desktop apps will also connect to the same API, providing a consistent experience across all platforms.

---

## Getting Started

### Prerequisites

| Requirement | Purpose |
|-------------|---------|
| **Python 3.12+** | Backend runtime |
| **Docker + Docker Compose** | PostgreSQL, Neo4j, and supporting services |
| **[uv](https://github.com/astral-sh/uv)** | Python package manager |
| **Node.js 20+ & pnpm** | Frontend build tools |
| **Anthropic API key** | Core LLM for summarization and digest creation |

Optional API keys unlock additional sources:

| Key | Unlocks |
|-----|---------|
| Google API key + OAuth | Gmail ingestion, YouTube playlists |
| Gemini API key | Native video content extraction from YouTube |
| OpenAI API key | Audio transcription (Whisper), TTS for podcasts |
| xAI (Grok) API key | X/Twitter search ingestion |
| Perplexity API key | Web search ingestion via Sonar API |
| ElevenLabs API key | High-quality voice synthesis for podcasts |

### Installation

1. **Install uv** (if not already installed):

```bash
# macOS/Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Windows
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
```

2. **Clone and set up the Python environment**:

```bash
cd agentic-content-analyzer
uv venv
source .venv/bin/activate    # macOS/Linux
uv sync --all-extras         # Install all dependencies
```

3. **Configure your environment**:

```bash
cp .env.example .env
# Edit .env and add at minimum: ANTHROPIC_API_KEY
```

Or use profile-based configuration (recommended):

```bash
# Create your secrets file
cat > .secrets.yaml << 'EOF'
ANTHROPIC_API_KEY: sk-ant-your-key-here
# Add other keys as needed
EOF

export PROFILE=local
```

4. **Start infrastructure services**:

```bash
docker compose up -d         # PostgreSQL + Neo4j
alembic upgrade head         # Initialize the database schema
```

5. **Install the frontend**:

```bash
cd web
pnpm install
cd ..
```

6. **Verify everything is working**:

```bash
aca manage verify-setup      # Check service connectivity
```

You should see green checkmarks for Database, Neo4j, and LLM API.

### First Run

Start both backend and frontend:

```bash
make dev-bg                  # Starts API (port 8000) + frontend (port 5173)
```

Open **http://localhost:5173** in your browser. You'll see the dashboard — empty for now.

Run your first pipeline to populate it:

```bash
# Ingest from pre-configured RSS feeds
aca ingest rss --max-items 5

# Summarize the ingested content
aca summarize run --wait

# Create your first daily digest
aca digest create --type daily \
  --period-start 2026-07-15T00:00:00Z \
  --period-end 2026-07-16T00:00:00Z --wait
```

Go back to the web UI. Your dashboard now shows content, summaries, and a digest ready for review.

---

## Configuration

### API Keys

API keys can be stored in three places (highest to lowest priority):

1. **Environment variables** — always win
2. **Profile settings** — in `profiles/*.yaml` referencing secrets
3. **Secrets file** — `.secrets.yaml` (gitignored)
4. **`.env` file** — traditional fallback

Example `.secrets.yaml`:

```yaml
ANTHROPIC_API_KEY: sk-ant-...
OPENAI_API_KEY: sk-...
GEMINI_API_KEY: AIza...
XAI_API_KEY: xai-...
PERPLEXITY_API_KEY: pplx-...
ADMIN_API_KEY: your-admin-key    # Protects settings endpoints
APP_SECRET_KEY: your-secret-key  # Login password + JWT signing
```

Generate secure keys with:

```bash
aca manage generate-secret   # Outputs a 64-char random key
```

### Profiles

Profiles bundle configuration into named YAML files, replacing scattered `.env` variables. They support inheritance, secrets interpolation, and validation.

```bash
# See available profiles
aca profile list

# Activate a profile
export PROFILE=local

# Validate configuration
aca profile validate local

# Inspect fully resolved settings
aca profile inspect
```

Available profiles:

| Profile | Use Case |
|---------|----------|
| `local` | Docker Compose development, no observability |
| `local-opik` | Local with Opik tracing stack |
| `local-supabase` | Local with Supabase instead of raw PostgreSQL |
| `staging` | Remote backends (cloud DB + Braintrust) |
| `railway` | Railway deployment (retired 2026-11-15; production is `gx10`) |

Migrate from an existing `.env`:

```bash
aca profile migrate --env-file .env --output my-profile --dry-run
```

### Content Sources

Sources are configured in YAML files under `sources.d/`:

```
sources.d/
  _defaults.yaml           # Global defaults (max_entries, days_back)
  rss.yaml                 # RSS feed URLs
  gmail.yaml               # Gmail search queries
  substack.yaml            # Substack paid subscriptions
  youtube_playlist.yaml    # YouTube playlists (OAuth + Gemini)
  youtube_rss.yaml         # YouTube RSS feeds (public, no OAuth)
  podcasts.yaml            # Podcast feeds with transcript settings
  websearch.yaml           # Web search (Perplexity + Grok)
  x_bookmarks.yaml         # Your own X bookmarks (ships disabled)
```

**Adding an RSS feed** — edit `sources.d/rss.yaml`:

```yaml
sources:
  - name: My Favorite Newsletter
    url: https://example.com/feed.xml
    tags: [ai, research]
    enabled: true
```

**Adding a Gmail label** — edit `sources.d/gmail.yaml`. Every enabled label is imported:

```yaml
sources:
  - name: Finance
    query: "label:newsletters-finance"   # Gmail label "Newsletters/finance"
    max_results: 20                      # Per import
    areas: []                            # Theme areas that are always considered
    only_fitting: true                   # Keep only articles that fit your themes
    # article_type: aggregator           # Every email is a collection of articles
```

You can change import, areas and `only_fitting` in the web app under **Publications → Mail labels**.

**Adding a YouTube playlist** — edit `sources.d/youtube_playlist.yaml`:

```yaml
sources:
  - name: AI Explained
    id: PLxxxxxxxxxxxxxxx
    tags: [ai, explainers]
    visibility: public
    gemini_summary: true
    gemini_resolution: default
```

**Adding a web search** — edit `sources.d/websearch.yaml`:

```yaml
sources:
  - name: AI Research Updates
    provider: perplexity
    prompt: "Latest AI research breakthroughs and papers this week"
    tags: [ai, research]
    max_results: 15
    recency_filter: week
```

**Substack**: the `substack` type lists **paid** subscriptions only; free
publications are `rss` sources at `<publication>/feed`. Paid posts are fetched
with your Substack session cookie, see
[Browser Sessions](#browser-sessions-substack-and-x). To follow your
subscriptions without editing YAML, run `aca sources sync substack` (a dry run)
and then `aca sources sync substack --apply`; it adds missing publications as
source overrides and never changes sources you configured. See
[Syncing Substack subscriptions](SETUP.md#syncing-substack-subscriptions).

The system ships with 150+ pre-configured AI/tech RSS feeds ready to use.

### Browser Sessions (Substack and X)

Two sources sign in as you with browser cookies instead of an API key:

| Session | Cookies | Stored as | Used by |
|---------|---------|-----------|---------|
| `substack` | `substack.sid` | `SUBSTACK_SESSION_COOKIE` | `aca ingest substack` (paid posts) |
| `x` | `auth_token` + `ct0` | `X_AUTH_TOKEN`, `X_CT0` | `aca ingest x-bookmarks` |

**Capture** once per site, on a machine with a display (your workstation):

```bash
aca auth session substack          # log in to Substack in the window that opens
aca auth session x                 # log in to X
aca auth session x --to bao        # pick the secret sink explicitly
```

The command opens Chromium (Playwright) on a per-site profile under
`~/.aca/browser-profiles/`, waits up to `--timeout` seconds (default 300) for the
cookies, proves them with one authenticated request, and writes them in one call
to the sink, with a `<KEY>_SAVED_AT` timestamp beside each value:

| `--to` | Writes to | Default when |
|--------|-----------|--------------|
| `bao` | OpenBao KV v2 PATCH on `BAO_MOUNT_PATH/BAO_SECRET_PATH` (default `secret/newsletter`); sibling keys untouched | `BAO_ADDR` is set |
| `secrets-file` | `.secrets.yaml` (mode 0600) | `BAO_ADDR` is not set |
| `railway` | The linked Railway service's variables | never (explicit only) |

No cookie value is printed or logged. The profile persists, so a later run needs
no login while the session lives (`--headless` then skips the window). Nothing
is scheduled: re-run the command only when a session dies. Setup details are in
[SETUP.md](SETUP.md#browser-session-capture).

**Check** the sessions at any time:

```bash
aca auth status          # one row per session: present, source, saved_at, last_verified_at, refresh command
aca auth status --json   # the same as one JSON document on stdout; never a credential value
```

`last_verified_at` is when the latest successful (or zero-item) ingestion of the
source the session gates completed.

**Refresh** when a session dies. A running worker reads the credentials live
from OpenBao, so a fresh capture takes effect without a restart. X rotates `ct0`
routinely; the worker writes the new value back to OpenBao itself, so the X
session normally needs a human only when `auth_token` expires. A dead or missing
session fails the run closed with zero rows and one of these codes, and the
workflow alert for that failed ingestion carries a `remediation_command`
naming the fix:

| Code | Meaning | Fix |
|------|---------|-----|
| `credentials_missing` | The cookie is not configured anywhere (X needs both cookies) | Capture the session |
| `session_expired` | The site refused the session, even after one re-read from OpenBao | Capture it again |

Two ways to refresh:

- **Workstation**: re-run `aca auth session substack` or `aca auth session x`.
- **Any laptop with the Chrome extension**, logged in to the site: open the
  popup and click **Sync Substack session** or **Sync X session**. The extension
  sends the cookies over the tailnet to the API, which validates them and PATCHes
  OpenBao. It needs the extension's API key and an API with OpenBao configured;
  see [extension/README.md](../extension/README.md#sync-sessions) and
  [TAILNET.md](TAILNET.md#browser-session-sync-endpoint).

Never put a cookie value on a command line (it lands in shell history and the
process list) or in a `sources.d/` file. The browser profiles are credentials:
`aca backup` and `aca sync` never copy `~/.aca/browser-profiles/`.

**Paid Substack posts.** Every archive and post request of `aca ingest substack`
carries the session cookie, so paid posts are stored in full. Without a cookie
the run fails closed with `credentials_missing`. A paid post stored earlier as a
teaser is replaced by its full body, and summarized again, on the next run that
can read it. Post requests are paced by `SUBSTACK_REQUEST_DELAY_S` (default 1
second). A 403 on a single post (for example a founding-only post) keeps that
post's teaser and the run continues; the run fails with `session_expired` only
when the session check also rejects the cookie.

### X Bookmarks

Ingests the bookmarks of your own X account through X's web API, using the `x`
browser session. Bookmarking a post on X, from any device, is the capture
gesture: the next run pulls it in, and the device never holds a credential.

The source ships **disabled** (`enabled: false` in `sources.d/x_bookmarks.yaml`)
so a fresh install's scheduled pipeline stays green. To turn it on:

```bash
aca auth session x                        # 1. capture X_AUTH_TOKEN + X_CT0
aca auth status                           # 2. the x row must be present
aca sources enable x_bookmarks:account    # 3. or set enabled: true in the YAML
```

There is one account, so the source key is always `x_bookmarks:account`.

```bash
aca ingest x-bookmarks --wait                   # incremental run
aca ingest x-bookmarks --max-items 500          # cap rows written this run (1-10000)
aca ingest x-bookmarks --full                   # walk every page, ignoring the backfill cursor
aca ingest x-bookmarks --expand-links           # also ingest linked articles (--no-expand-links to skip)
aca ingest x-bookmarks --retry-links            # only retry pending linked articles; no X session needed
aca ingest x-bookmarks --force-reprocess        # re-render stored bookmark rows (summarized again)
```

- **Incremental**: pages are read newest first and the walk stops after the
  first page whose posts are all stored, so a run against unchanged bookmarks
  reads one page. `--max-items` defaults to the source's `max_entries` (100 in
  the shipped YAML).
- **Backfill cursor**: a run cut short (rate limit, page cap, `--max-items`)
  keeps what it read, records a warning (`rate_limited`, `page_cap_reached`,
  `item_cap_reached`), and saves where it stopped as the setting
  `x_bookmarks.backfill_cursor`. Later runs first catch up on new bookmarks,
  then resume the backfill with the budget left, until the oldest bookmark
  clears the cursor. `--full` ignores and resets it.
- **All or nothing on the session**: every page is read before the first row is
  written, so `credentials_missing` or `session_expired` on any page means zero
  rows and an untouched cursor.
- **One row per post, across X sources**: each bookmark is stored as
  `xpost:<post id>` in the same thread markdown as `aca ingest x-search`. A post
  Grok search already stored is flagged as bookmarked instead of duplicated, and
  Grok search never duplicates a bookmark.
- **Linked articles**: every stored post records a content reference to each
  outbound article link. With `expand_links: true` (or `--expand-links`), each
  link not yet stored is also submitted as its own `url` ingestion, at most
  `X_BOOKMARKS_MAX_EXPANDED_LINKS` (default 50) per run; the rest keep their
  reference only and the run warns `link_expansion_capped`. X's own links, X
  media, non-http(s) links, and feed or playlist URLs are never submitted.
- **Link retry**: each bookmark reference records what expansion did with its
  link: `pending`, `submitted`, `skipped` (already stored as content, or a feed
  or playlist), or `failed`. A link shared by several bookmarks is submitted
  once and every one of its references records the outcome. After expanding
  the new posts, every expand-links run spends the budget it has left on older
  `pending` or `failed` links, oldest first, so a link that was capped, failed
  to submit, or was found while the worker was down is picked up by a later
  run, even one that finds no new bookmarks. A link is not tried again after
  three failed submissions (a run outside the durable worker does not count as
  an attempt). The run details report `links_retried` (backlog links submitted)
  and `links_pending` (links left to retry); `links_submitted` counts only the
  links of the posts written in that run.
- **Retry only**: `--retry-links` (MCP `retry_links: true`) skips the bookmarks
  walk entirely: no X request, no X session needed (it cannot fail with
  `credentials_missing`), and the backfill cursor is left alone. The whole
  `X_BOOKMARKS_MAX_EXPANDED_LINKS` budget goes to the backlog, whatever the
  source's `expand_links`. Scheduled runs never use this mode; they retry from
  the leftover budget whenever `expand_links` is on.

Once enabled, the source runs with every scheduled pipeline (one page when
nothing is new). Its requests share your account and IP with your own browser,
and `X_BOOKMARKS_PAGE_DELAY_S` (default 1 second) paces its pages. To run it at
a quiet hour instead, schedule `aca ingest x-bookmarks` on its own and give the
pipeline an explicit `--source` list without `x_bookmarks`.

### LLM Models

Different pipeline stages can use different models to balance cost and quality:

```bash
# .env or profile settings
MODEL_SUMMARIZATION=claude-haiku-4-5          # Fast, cost-effective
MODEL_THEME_ANALYSIS=claude-sonnet-5-6        # Quality reasoning
MODEL_DIGEST_CREATION=claude-sonnet-5-6       # Customer-facing output
MODEL_YOUTUBE_PROCESSING=gemini-2.5-flash     # Video extraction
MODEL_CAPTION_PROOFREADING=gemini-2.5-flash-lite  # Caption cleanup
```

Models can also be changed at runtime via the web UI Settings page or CLI:

```bash
aca settings set model.summarization claude-sonnet-5-6
```

---

## The Pipeline

The core workflow follows a three-stage pipeline:

```
┌─────────────┐     ┌──────────────┐     ┌───────────────┐
│   INGEST    │ ──▸ │  SUMMARIZE   │ ──▸ │ CREATE DIGEST │
│             │     │              │     │               │
│ Gmail       │     │ AI extracts: │     │ Aggregates    │
│ RSS feeds   │     │ • Key themes │     │ summaries     │
│ YouTube     │     │ • Insights   │     │ into daily or │
│ Podcasts    │     │ • Actions    │     │ weekly report │
│ X/Twitter   │     │ • Technical  │     │               │
│ Perplexity  │     │   details    │     │ Structured:   │
│ Files/URLs  │     │              │     │ • Insights    │
└─────────────┘     └──────────────┘     │ • Trends      │
                                         │ • Actions     │
                                         └───────────────┘
                                                │
                                    ┌───────────┼───────────┐
                                    ▼           ▼           ▼
                              ┌──────────┐ ┌────────┐ ┌─────────┐
                              │  REVIEW  │ │PODCAST │ │  AUDIO  │
                              │ approve/ │ │ script │ │ DIGEST  │
                              │ revise   │ │ + TTS  │ │ (TTS)   │
                              └──────────┘ └────────┘ └─────────┘
```

**Run it all in one command:**

```bash
aca pipeline run --period daily \
  --period-start 2026-07-15T00:00:00Z \
  --period-end 2026-07-16T00:00:00Z --wait
```

Or step by step for more control — see the [CLI section](#command-line-interface).

---

## Web Interface

Access the web UI at **http://localhost:5173** (development) or your deployed URL. The interface features a collapsible sidebar, dark/light theme toggle, and responsive design for tablet and desktop.

### Dashboard

The home page provides a bird's-eye view of your entire system:

- **Pipeline status cards** — content count, summaries, themes, digests, scripts, podcasts
- **Metrics** — pending summarizations, pending reviews, generation counts
- **Quick actions** — one-click buttons to Ingest Content, Generate Summaries, Create Digest, or Review Scripts
- **Recent activity** — latest pipeline execution results and suggested next steps

### Content Management

**Path**: `/contents`

Browse all ingested content from every source. The content table shows:

- Title, source type (Gmail, RSS, YouTube, etc.), publication, status, and date
- **Status tracking**: Pending → Parsing → Parsed → Processing → Completed → or Failed
- **Filters**: By status and source type
- **Sortable columns**: Click any column header

**Viewing content**: Click the eye icon on any row to open a detail dialog showing:

- Full article content rendered as markdown
- Toggle to raw markdown source view
- Metadata (author, publication, parser used)
- Link to the original source

**Ingesting new content**: Click "Ingest New" to fetch from Gmail, RSS, YouTube, or upload local files.

### Summaries

**Path**: `/summaries`

View AI-generated summaries with real-time progress tracking:

- **Live progress bar** when summarization is running (with SSE updates)
- **Stats**: Total summaries, average processing time, tokens used, models used
- Each summary includes: executive summary, key themes, strategic insights, technical details, and actionable items

A summary follows how the article is built:

| Article | What the summary keeps |
|---|---|
| One argument or report | A short summary |
| Several points on one subject | Every point, in the order of the article |
| Separate ideas or predictions, often by several people | Every idea, with who said it and the reason given |
| News roundup | Every item, with why it matters and a link to its source |
| Newsletter with its own article and news | A summary of its own article, then every news item |

A decision model recognizes news roundups before the summary is written. If it is wrong, correct the type under **Article Types** and summarize the article again.

Advertising and job offers are left out, and a summary holds at most 40 entries. Older summaries don't have these entries. To get them, summarize the article again with `--force-reprocess` (see [Summarizing Content](#summarizing-content)).

Click "Generate Summaries" to process all pending content.

### Theme Map

**Path**: `/themes`

Shows how the themes on your [theme list](#theme-list) connect and when they come up, for up to the last 52 weeks by publication date:

- **Map**: a larger circle has more articles. Lines connect themes that are often in the same articles; only the strongest are drawn. **Show publications** adds the 15 most frequent ones.
- **Select** a theme or publication to see its articles, which roundups mention them, and what else they are about. The address of the page then leads back to it.
- **Articles by week**: how often each theme came up.

It counts the themes you accepted and those the model assigned. Until you have chosen a matching model, the model only suggests themes, so the map also includes suggestions with a probability of at least 50%. You can switch them off. Articles with open theme questions are left out until you have answered them.

Roundups aren't counted themselves, because their news belongs to different themes. The originals behind them are.

### Theme Analysis

**Path**: `/themes?view=analyses`

The most important themes of a period, as digests use them:

- **Theme cards** showing name, area, trend (emerging/growing/stable), description, and relevance score
- **Configurable analysis**: Set date range, max themes, minimum newsletter count, and relevance threshold
- Knowledge graph integration surfaces historical context

Once you have approved a [theme list](#theme-list), analyses and digests use its names:

- Different names for the same theme count as one, and each theme shows its area.
- Your decisions on the page **Theme Matches** count: when a theme is part of an analysis, an article you accepted for it is included, one you rejected is not.
- A subject your list doesn't have keeps the name the model gave it, under "Not on your list". If it comes up often, you may want to add it.
- Analyses and digests from before don't change.

If the latest analysis has no themes, the page says why, for example that no model answered, and shows the last one that found some. A digest whose theme analysis failed is still written, but without analyzed themes.

### Theme List

**Theme List** holds the themes your articles are filed under: areas contain groups, groups contain themes. Each theme has a definition, which decides what belongs to it, and other names that mean the same.

To get a starting list, have one proposed from existing summaries on the server:

```bash
aca kb propose-themes --after 2026-12-10 --before 2026-12-26
```

Edit the proposed list on the page, then choose **Approve list**. Nothing else uses the themes before that. `--replace` proposes a new list and discards the old one with your edits; an approved list is never replaced.

To add the areas Data & Knowledge, Tech Industry, and Media & Telecom to your list, run `aca kb propose-areas`. Their themes arrive as proposals to edit and approve; names already in use are skipped.

- **Rename**: the old name keeps leading to the theme.
- **Merge**: use it when two themes mean the same. The old address and all names lead to the remaining theme. This can't be undone.
- **Remove**: takes the theme off the list and frees its names.

### Theme Questions

**Theme Questions** asks you which themes fit about 50 recent articles: about 100 yes/no questions, and 40 on which theme a name means. Several models then answer the same questions, and the one closest to your answers files articles from then on. Approve the theme list first, because the questions are about its themes.

Some questions are about unlikely themes on purpose: your "no" shows which model attaches too much. What a theme covers is its definition on the **Theme List**. You can change it there.

Every answer is saved at once, so you can stop and continue later, also on your phone. Once you have answered a question, the set stays as it is.

Below the questions you can go further, if you like:

- **Other suggested themes**: judge every theme the search suggests for the article. Say yes to those that fit, then use "No to the remaining themes". They count in the comparison once all of them are judged. For questions drawn before this existed, click "Show all suggested themes" once; your answers stay.
- **Themes that fit, most important first**: move themes up or down, remove one, or add one the search missed. To find a theme, type any part of its name, its other names or its definition. The comparison reports how often the search found your themes and how often a model agrees with your order.

The models read the summary, so write new summaries for these articles first if theirs have no list of points or ideas yet. Your answers stay.

When all questions are answered, run the comparison on the server. It sends the summaries of those articles to every model it compares:

```bash
aca kb compare-models           # Report only
aca kb compare-models --apply   # Also use the model it picks
```

### Link Questions

**Path**: `/link-questions`

Tests whether a model can find links between articles: **same news**, **the newer builds on the older**, and **they contradict each other**. Nothing is linked yet; your answers show whether it is worth building.

"Prepare pairs" draws up to 60 pairs of single articles from the last 30 days. Half of them are among the most similar pairs, where most links are. Choose the links you see, or "No link". Being about the same subject is not a link. Every answer is saved at once.

When all pairs are answered, compare the models. Weave-8B runs apart from the app, on a computer with a GPU with at least 24 GB or a Mac with at least 32 GB, and needs `uv`. Its first run downloads 14 GB. Its license allows only non-commercial use. On the gx-10:

```bash
sudo podman exec aca-gx10_worker_1 aca kb export-links > pairs.json
uv run /opt/aca/scripts/weave_links.py < pairs.json > weave.json
sudo podman exec -i aca-gx10_worker_1 aca kb compare-link-models --weave - < weave.json
```

The last command sends the summaries of the pairs to the connected models and prints a report for each kind of link. Without `--weave` it compares only the connected models. Weave sends nothing anywhere. A kind with fewer than 10 links gets no comparison, because single answers would decide it.

### Matching Articles to Themes

After every summary run, each new article is compared with your approved theme list, including the originals behind the news of roundups. Roundups themselves get no themes, because their news belongs to different ones. Digests don't wait for this.

The page **Theme Matches** shows the result. Under "To check" you decide where the model isn't sure:

- **Fits** or **Doesn't fit** for each theme. "The remaining … don't fit" answers all open ones at once.
- **Add a missing theme** for one the model didn't suggest. Type to find it, as on Theme Questions.
- Themes the model assigned can be changed too, with "Change themes".

An article's own page shows its themes above the text, however old the article is. There you can check and change them in the same way. Roundups and articles without a summary show none.

Good to know:

- Your decision always counts, even when the article is summarized and matched again. Your answers in Theme Questions count as decisions as well.
- An article can have up to 10 themes, each with a probability. Those you chose come first.
- Until `aca kb compare-models --apply` has set the thresholds, the model assigns nothing: every theme that might fit is listed under "To check".
- Until then, articles with open Theme Questions stay hidden, so that the result doesn't influence your answers. This includes the voluntary questions.
- An article that couldn't be matched is tried again for three days.

This command shows the result in the terminal. It also matches earlier articles of the period, which sends their summaries to the matching model:

```bash
aca kb match-themes --after 2026-12-10 --before 2026-12-26
```

The period counts by the day of the summary, on the page too. Both list per website how many originals could be read.

### News from Roundups

Before the pipeline writes a digest, it reads the most important news from the roundups in the original, up to 50 articles for each day:

- Each original is stored as an article of its own, with its own type and summary. In the digest it replaces the roundup's short text about that news, and shows which publications mention it.
- The digest waits up to 20 minutes for the originals. For news whose original isn't ready by then, can't be read (such as behind a paywall) or is a collection of links itself, the digest uses the roundup's text.
- An article you already have isn't fetched again.
- Running a day again doesn't add more than 50 articles for it.
- `NEWS_ORIGINALS_PER_DAY` changes the limit; `0` switches this off. On the gx-10, see [Limit the originals per day](runbooks/gx10-update.md#limit-the-originals-per-day).

This report shows which news would be read, without adding anything:

```bash
aca kb news-report --after 2026-12-10 --before 2026-12-26 > news-report.md
```

- News that more publications mention comes first, then what is closest to your theme list. News that misses the cut can still be chosen for two more days.
- Items are joined when they link to the same article or say nearly the same. The report lists the least certain pairs, so you can check this. Change the cutoff with `--same-news 0.9`.
- It also lists websites that several publications link to and that you haven't added as a source.
- Newsletters often hide the real address behind a tracking link. The report opens up to 300 of these a day to see where they lead, but not the article itself. The newsletter sees that as a click. Links to unsubscribe, share or log in are never opened.

### Digests

**Path**: `/digests`

Your aggregated intelligence reports:

- **Daily digests** — summarize a single day's content
- **Weekly digests** — higher-level synthesis across the week
- Structured sections: Executive Overview, Strategic Insights, Technical Developments, Emerging Trends, Actionable Recommendations
- Each digest tracks its source content for traceability
- **Status workflow**: Generating → Pending Review → Approved → Delivered (or Rejected for revision)

Click "Generate Digest" and choose daily or weekly.

### Review Workflow

**Path**: `/review`

The review hub is where you approve or revise AI-generated content:

**Review queue** (`/review`):
- Lists all digests and scripts pending your review
- Shows count of pending items

**Digest review** (`/review/digest/:id`):
- **Split-pane layout**: Source summaries on the left, digest content on the right
- **Revision chat**: Select text and discuss changes with the AI
- **Navigation**: Previous/Next buttons to cycle through the queue
- **Actions**: Approve or Reject (request revision)

**Script review** (`/review/script/:id`):
- Same split-pane layout with script dialogue on the right
- Review speaker assignments, emphasis notes, and section flow

**Summary review** (`/review/summary/:id`):
- Original content on the left, generated summary on the right
- Verify accuracy and completeness

### Podcast Scripts

**Path**: `/scripts`

Two-host dialogue scripts generated from approved digests:

- **Script structure**: Opening, segments (by theme), closing — with speaker assignments (ALEX/SAM)
- **Length options**: Short, medium, or long
- **Review workflow**: Generate → Review → Approve → Generate Audio
- View full dialogue with speaker badges, emphasis notes, and theme tags

### Podcasts & Audio

**Path**: `/podcasts`

Generated podcast audio from approved scripts:

- **Built-in audio player** with play/pause, skip forward/back 10s, progress bar, volume control
- **Playback speed**: 0.5x to 2x
- **Download** completed audio files
- Metadata: duration, file size, voice provider, audio format

### Audio Digests

**Path**: `/audio-digests`

Single-voice TTS readings of digests (simpler than full podcast production):

- Generate from any completed digest
- Configure voice, speed, and TTS provider
- Same audio player controls as podcasts
- Delete to free up storage

### Task History

**Path**: `/task-history`

Audit log of all pipeline executions:

- **Filters**: Time range (24h/7d/30d/all), task type (summarize, ingest, extract, etc.), status
- Track what ran, when, and whether it succeeded
- Useful for debugging failed jobs

### Settings

**Path**: `/settings`

Configure the system without touching config files:

**LLM Prompts**:
- View and edit every prompt template used in the pipeline
- Test prompts with sample variables
- Reset individual prompts to defaults

**Model Configuration**:
- Select which LLM model handles each pipeline step
- See cost per million tokens for each option
- Changes take effect immediately

**Notifications**:
- Enable or disable notifications per event type

**Voice Configuration**:
- Select TTS provider and voice for podcasts and audio digests
- Configure speech speed

**API Connections**:
- Health dashboard showing database, Neo4j, LLM providers, storage, and audio services
- Auto-refreshes every 60 seconds

---

## Command-Line Interface

The `aca` CLI is available after activating your virtual environment. Workflow
commands use the configured HTTP API and return durable operation handles.
Every command supports `--help`; `aca capabilities --json` exposes the current
registry-derived command fields.

### Ingesting Content

```bash
# From configured sources
aca ingest gmail                          # Gmail newsletters
aca ingest rss                            # RSS feeds
aca ingest substack                       # Substack paid subscriptions
aca ingest youtube-playlist               # YouTube playlists only (requires OAuth)
aca ingest youtube-rss                    # YouTube RSS feeds only
aca ingest podcast                        # Podcast feeds
aca ingest x-search                       # X/Twitter via Grok API
aca ingest x-bookmarks                    # Your own X bookmarks (browser session)
aca ingest perplexity-search              # Perplexity Sonar web search

# From specific content
aca ingest files report.pdf slides.pptx   # Local files
aca ingest url https://example.com/post   # Direct URL

# Common options (available on most ingest commands)
  --max-items INT         Maximum items to fetch
  --days-back INT         Only fetch from the last N days
  --force-reprocess       Reprocess content already ingested
```

Examples:

```bash
# Ingest the last 3 days of RSS, max 20 per feed
aca ingest rss --days-back 3 --max-items 20

# Gmail for past days, by arrival time; --max-items applies to each day
aca ingest gmail --after-date 2026-12-10T00:00:00Z --before-date 2026-12-12T00:00:00Z --max-items 50

# Search X/Twitter with a custom prompt
aca ingest x-search --prompt "AI agent frameworks launched this week"

# Search Perplexity for recent AI news
aca ingest perplexity-search --prompt "AI regulation updates" --recency week
```

### Summarizing Content

```bash
# Summarize all pending eligible content
aca summarize run --wait

# Summarize selected content IDs
aca summarize run --content-id 42 --content-id 43 --wait

# Force reprocessing through the durable queue
aca summarize run --force-reprocess --wait

# Write new summaries for selected articles
aca summarize run --content-id 42 --content-id 43 --force-reprocess --wait
```

With `--force-reprocess`, the old summary stays until the new one is stored. If the model fails, you keep the old one.

### Creating Digests

```bash
# Daily digest for an explicit half-open period
aca digest create --type daily \
  --period-start 2026-07-15T00:00:00Z \
  --period-end 2026-07-16T00:00:00Z --wait

# Weekly digest
aca digest create --type weekly \
  --period-start 2026-07-09T00:00:00Z \
  --period-end 2026-07-16T00:00:00Z --wait
```

### Running the Full Pipeline

```bash
# Complete daily pipeline: ingest enabled sources, summarize, create digest
aca pipeline run --period daily \
  --period-start 2026-07-15T00:00:00Z \
  --period-end 2026-07-16T00:00:00Z --wait

# Restrict scheduled source descriptors
aca pipeline run --period weekly \
  --period-start 2026-07-09T00:00:00Z \
  --period-end 2026-07-16T00:00:00Z \
  --source gmail --source rss --wait
```

The pipeline runs all ingestion sources in parallel, then summarizes, then creates the digest.

### Reviewing Digests

```bash
# List pending reviews
aca review list

# View a digest's content
aca review view 15

# Start interactive revision session
aca review revise 15

# Finalization happens automatically when you exit the revision session
# Type "done" or press Ctrl-D to finalize
```

### Analyzing Themes

```bash
# Analyze themes using the shared content-query contract
aca theme create --query-json \
  '{"start_date":"2026-07-09T00:00:00Z","end_date":"2026-07-16T00:00:00Z"}' \
  --max-themes 20 --wait
```

### Generating Podcasts

```bash
# Generate a podcast script from an approved digest
aca podcast-script create --digest-id 15 --wait

# Choose script length
aca podcast-script create --digest-id 15 --length extended --wait
```

### Managing Prompts

Every AI prompt in the system is customizable:

```bash
# List all prompts, grouped by category
aca prompts list

# Filter by category
aca prompts list --category pipeline

# View a specific prompt
aca prompts show pipeline.summarization.system

# Override a prompt
aca prompts set pipeline.summarization.system --value "You are a technical analyst..."

# Or load from a file
aca prompts set pipeline.summarization.system --file my-prompt.txt

# Test a prompt with variables
aca prompts test digest.daily_prompt --var date=2026-02-28 --var count=15

# Reset to default
aca prompts reset pipeline.summarization.system

# Export/import for backup
aca prompts export --output my-prompts.yaml
aca prompts import --file my-prompts.yaml
```

### Managing Settings

```bash
# List all setting overrides
aca settings list

# Get a specific setting
aca settings get model.summarization

# Change a setting
aca settings set model.summarization claude-sonnet-5-6

# Reset to default
aca settings reset model.summarization
```

### Operation Management

Background jobs are processed by an embedded worker that runs with the API server:

```bash
aca operations list
aca operations get 123
aca operations wait 123 --timeout 300
aca operations retry 123
aca operations cancel 123
```

To run a standalone worker (for higher throughput):

```bash
aca worker start                    # Default: 5 concurrent tasks
aca worker start --concurrency 10   # Up to 20 concurrent tasks
```

---

## Mobile App (Capacitor)

> **Status**: Planned

The mobile app will wrap the existing web UI using [Capacitor](https://capacitorjs.com/), providing native mobile features on iOS and Android.

### Planned Features

- **Native app experience** — home screen icon, splash screen, smooth navigation
- **Push notifications** — alerts when new digests are ready for review
- **Offline reading** — cache digests and summaries for reading without connectivity
- **Audio playback** — background podcast/audio digest playback with lock screen controls
- **Share integration** — share articles or digest excerpts to other apps
- **Biometric auth** — Face ID / fingerprint for secure access

### Architecture

Capacitor wraps the React web app in a native WebView and provides JavaScript bridges to native APIs (push notifications, filesystem, biometrics). The same API backend serves both the web and mobile interfaces.

```
┌──────────────────────────────┐
│        Mobile Device         │
│  ┌────────────────────────┐  │
│  │   Capacitor Shell      │  │
│  │  ┌──────────────────┐  │  │
│  │  │  React Web App   │  │  │
│  │  │  (same codebase) │  │  │
│  │  └────────┬─────────┘  │  │
│  │           │             │  │
│  │  Native Plugins:       │  │
│  │  • Push Notifications  │  │
│  │  • Filesystem Cache    │  │
│  │  • Biometric Auth      │  │
│  │  • Background Audio    │  │
│  └────────────┬───────────┘  │
│               │              │
└───────────────┼──────────────┘
                │ HTTPS
                ▼
        ┌───────────────┐
        │  Backend API  │
        └───────────────┘
```

### Getting Started (When Available)

```bash
cd web
pnpm cap:init           # Initialize Capacitor project
pnpm cap:build          # Build web assets + sync to native
pnpm cap:run:ios        # Run on iOS simulator
pnpm cap:run:android    # Run on Android emulator
```

---

## Desktop App (Tauri)

> **Status**: Planned

The desktop app will use [Tauri](https://tauri.app/) to provide a lightweight native application for macOS, Windows, and Linux.

### Planned Features

- **System tray** — minimize to tray with badge count for pending reviews
- **Native notifications** — OS-level alerts for new digests and completed pipelines
- **Keyboard shortcuts** — global hotkeys for quick actions
- **Offline mode** — local database sync for reading without internet
- **Auto-start** — optional launch at login
- **Menu bar integration** (macOS) — quick status view and actions from the menu bar
- **Small binary size** — Tauri uses the OS WebView, keeping the app under 10 MB

### Architecture

Tauri embeds the React frontend in the OS-native WebView (WebKit on macOS, WebView2 on Windows, WebKitGTK on Linux) with a Rust backend for native API access. Unlike Electron, it does not bundle Chromium, resulting in a much smaller application.

```
┌────────────────────────────────────┐
│          Desktop App (Tauri)       │
│  ┌──────────────────────────────┐  │
│  │     OS Native WebView       │  │
│  │  ┌────────────────────────┐  │  │
│  │  │    React Web App       │  │  │
│  │  │    (same codebase)     │  │  │
│  │  └───────────┬────────────┘  │  │
│  │              │               │  │
│  │  Rust Backend:               │  │
│  │  • System tray / menu bar    │  │
│  │  • Native notifications      │  │
│  │  • File system access        │  │
│  │  • Auto-updater              │  │
│  │  • Global shortcuts          │  │
│  └──────────────┬───────────────┘  │
│                 │                  │
└─────────────────┼──────────────────┘
                  │ HTTPS
                  ▼
          ┌───────────────┐
          │  Backend API  │
          └───────────────┘
```

### Getting Started (When Available)

```bash
cd web
pnpm tauri:dev          # Development with hot reload
pnpm tauri:build        # Create distributable binary
```

---

## Deployment

### Local Development

The quickest way to get running:

```bash
# Start infrastructure
docker compose up -d                # PostgreSQL + Neo4j
alembic upgrade head                # Initialize database

# Start the application
make dev-bg                         # API (port 8000) + frontend (port 5173)

# Verify
make verify-profile                 # Health check
```

**Alternative stacks:**

```bash
# With Opik observability
make opik-up && make dev-opik       # Adds tracing UI at port 5174

# With local Supabase
make supabase-up && make dev-supabase  # Supabase DB + storage

# Full stack (core + Opik)
make full-up
```

**Stop everything:**

```bash
make dev-stop                       # Stop API + frontend
make full-down                      # Stop all Docker services
```

### Cloud Deployment (Railway)

> **Railway is retired.** It hosted production until the October 2026 security
> incident; both Railway projects were deleted on 2026-11-15. Production runs on
> the gx-10: see [GX-10 Handoff](GX10_HANDOFF.md) and the [update runbook](runbooks/gx10-update.md).
> The `railway` providers and profiles still exist in code, so this section is kept
> as reference for that configuration, not as a deployment guide.

Railway provides the simplest single-platform deployment:

1. **Create a Railway project** and add a PostgreSQL service

2. **Set environment variables** on the Railway service:

```bash
PROFILE=railway                     # Or set individual vars
ANTHROPIC_API_KEY=sk-ant-...
ADMIN_API_KEY=your-admin-key
APP_SECRET_KEY=your-secret-key
ALLOWED_ORIGINS=https://your-domain.com
```

3. **Deploy** — the Docker entrypoint automatically runs database migrations on startup

4. **Verify** — visit your Railway URL and check `/health` and `/ready` endpoints

**Important notes:**
- Cloud databases start empty — migrations run automatically via `docker-entrypoint.sh`
- Set `ALLOWED_ORIGINS` to your frontend URL to avoid CORS errors
- The Railway `PORT` is dynamic — the entrypoint handles this automatically

### Database Providers

Choose the PostgreSQL provider that fits your needs:

| Provider | Best For | Key Feature |
|----------|----------|-------------|
| **Local** (default) | Development | Full control, Docker Compose |
| **Supabase** | Cloud hosting | Built-in storage, free tier |
| **Neon** | Serverless workflows | Auto-scaling, database branching |
| **Railway** | Single-platform deploy | PostgreSQL extensions, integrated |

Set explicitly in your environment:

```bash
DATABASE_PROVIDER=local              # or supabase, neon, railway
DATABASE_URL=postgresql://user:pass@host:5432/dbname
```

**Neon branching** for safe experimentation:

```bash
aca neon create test-branch          # Create isolated copy
aca neon connection test-branch      # Get connection string
# ... test changes safely ...
aca neon delete test-branch          # Clean up
```

### Storage Providers

File storage (images, podcasts, audio digests) supports multiple backends:

| Provider | Best For |
|----------|----------|
| **Local** (default) | Development — files in `data/` directory |
| **S3** | AWS or S3-compatible (MinIO) |
| **Supabase** | Supabase Storage (S3-compatible API) |
| **Railway** | Railway's MinIO integration |

```bash
STORAGE_PROVIDER=local               # or s3, supabase, railway
```

### Neo4j Providers

The knowledge graph (for theme analysis and historical context):

| Provider | Best For |
|----------|----------|
| **Local** (default) | Development — via Docker Compose |
| **AuraDB** | Production — free tier at [console.neo4j.io](https://console.neo4j.io/) |

```bash
NEO4J_PROVIDER=local                 # or auradb
NEO4J_LOCAL_URI=bolt://localhost:7687
```

### Observability

Monitor your system with pluggable observability:

| Provider | Best For |
|----------|----------|
| **noop** (default) | No overhead, disabled |
| **Opik** | Self-hosted tracing (run `make opik-up`) |
| **Braintrust** | Cloud evaluations and scoring |
| **OTel** | Generic OTLP backend (Jaeger, Grafana) |

```bash
OBSERVABILITY_PROVIDER=opik          # or braintrust, otel, noop
```

---

## Common Recipes

### Daily routine: automated morning digest

```bash
# Run the complete pipeline
aca pipeline run --period daily \
  --period-start 2026-07-15T00:00:00Z \
  --period-end 2026-07-16T00:00:00Z --wait

# Then open the web UI to review
# http://localhost:5173/review
```

### Add a new RSS feed

Edit `sources.d/rss.yaml`:

```yaml
sources:
  # ... existing feeds ...
  - name: New Newsletter
    url: https://newsletter.example.com/feed
    tags: [ai, startups]
```

Then ingest:

```bash
aca ingest rss
```

### Create a podcast from a digest

```bash
# 1. Make sure you have an approved digest
aca review list
aca review revise 15                 # Type "done" to approve

# 2. Generate the podcast script
aca podcast-script create --digest-id 15 --length standard --wait

# 3. Review the script in the web UI at /scripts
# 4. Approve the script
# 5. Generate audio from the Podcasts page in the web UI
```

### Ingest a single article you found interesting

```bash
aca ingest url https://example.com/great-article --tags ai,research --wait
aca summarize run --wait
```

### Search your content library

The web UI provides search across all ingested content. For CLI-based search:

```bash
# Backfill search index (first time only)
aca manage backfill-chunks

# Search is then available via the API
# GET /api/v1/search?q=transformer+architecture
```

### Switch LLM models for cost savings

```bash
# Use Haiku for summarization (cheaper, faster)
aca settings set model.summarization claude-haiku-4-5

# Use Sonnet for digests (higher quality, customer-facing)
aca settings set model_digest_creation claude-sonnet-5-6
```

### Export data between environments

```bash
# Export from local
aca sync export backup.jsonl --from-profile local

# Import to staging
aca sync import backup.jsonl --to-profile staging --mode replace

# Or push directly
aca sync push --from-profile local --to-profile staging
```

File sync never reads from or writes into a browser-profile directory
(`~/.aca/browser-profiles/`, or `BROWSER_PROFILES_DIR`). Those profiles hold live
session cookies and must not move between machines. A database path that
resolves into one is counted as `excluded` and skipped.

### Customize AI prompts

```bash
# See what prompts are available
aca prompts list

# View the current summarization prompt
aca prompts show pipeline.summarization.system

# Override it
aca prompts set pipeline.summarization.system --file my-custom-prompt.txt

# Test it
aca prompts test pipeline.summarization.system --var content="Sample article text"
```

---

## Troubleshooting

### Services won't start

```bash
# Check Docker is running
docker compose ps

# Restart services
docker compose down && docker compose up -d

# Verify connectivity
aca manage verify-setup
```

### Database migration errors

```bash
# Check for multiple migration heads
alembic heads

# If multiple heads, merge them
alembic merge heads -m "merge migration heads"

# Apply
alembic upgrade head
```

### "Connection refused" errors

- **Database**: Ensure PostgreSQL is running on port 5432 (`docker compose ps`)
- **Neo4j**: Ensure Neo4j is running on port 7687
- **API**: Ensure the backend is running on port 8000 (`make dev-bg`)

### Content ingestion fails

- **Gmail**: Run `aca auth gmail` to (re)authorize OAuth (`--no-browser` on SSH, `--force` to replace a token, `--to bao|railway|secrets-file` to push the token to a secret store; `--deploy` is a deprecated alias for `--to railway`)
- **YouTube playlists**: Ensure Google OAuth is configured; use `--public-only` to skip private playlists
- **X/Twitter**: Verify `XAI_API_KEY` is set
- **Substack or X bookmarks** fail with `credentials_missing` or `session_expired`: run `aca auth status`, then `aca auth session substack` or `aca auth session x` (or the extension's **Sync** button); see [Browser Sessions](#browser-sessions-substack-and-x)
- **Perplexity**: Verify `PERPLEXITY_API_KEY` is set

### Settings or prompt API returns 500

The `ADMIN_API_KEY` environment variable must be set. Without it, admin endpoints are blocked by design:

```bash
aca manage generate-secret
# Add the output as ADMIN_API_KEY in .env or .secrets.yaml
```

### Frontend shows CORS errors

Set `ALLOWED_ORIGINS` to your frontend URL:

```bash
# .env
ALLOWED_ORIGINS=http://localhost:5173
```

For production, set it to your actual domain. When `ENVIRONMENT=production` and only localhost origins are configured, the CORS list is deliberately emptied.

### Profile configuration issues

```bash
# Validate your profile
aca profile validate local

# Check if secrets are resolving
aca profile inspect

# Check for missing secrets
aca manage check-profile-secrets
```
