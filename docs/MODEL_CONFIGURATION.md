# Model Selection & Configuration

The system uses a flexible, YAML-based model configuration system that supports multiple LLM providers with automatic failover and per-provider pricing.

## Architecture Overview

The model configuration system consists of three layers:

1. **Model Registry** (`src/config/model_registry.yaml`): Defines all available models, their providers, and pricing
2. **ModelConfig Class** (`src/config/models.py`): Python interface for model selection and provider management
3. **Processor Integration**: Each processor (summarizer, theme analyzer, digest creator) uses ModelConfig

## Pipeline Steps

The content processing pipeline has four distinct LLM steps, each configurable independently:

| Step | Purpose | Default Model | Optimization Strategy |
|------|---------|---------------|----------------------|
| **SUMMARIZATION** | Extract key points from individual content items | Claude Haiku | Fast, cost-effective for straightforward extraction |
| **THEME_ANALYSIS** | Identify patterns across multiple summaries | Claude Sonnet | Quality-critical; benefits from stronger reasoning |
| **DIGEST_CREATION** | Generate multi-audience formatted output | Claude Sonnet | Quality-critical; customer-facing content |
| **HISTORICAL_CONTEXT** | Query knowledge graph for related themes | Claude Haiku | Simple queries; speed matters |

## Model ID System

The project uses **family-based model IDs** for user-facing configuration, while internally managing provider-specific identifiers for API calls.

### Family-Based IDs

**What you use in code and config:**

- Format: `claude-sonnet-4-5` (no version dates)
- Stable across provider and version updates
- Used in: Environment variables, ModelConfig, database `model_used` field
- Example: `config = ModelConfig(summarization="claude-haiku-4-5")`

### Provider-Specific IDs

**Managed internally:**

- Format varies by provider:
  - Anthropic: `claude-sonnet-4-5-20250929` (includes release date)
  - AWS Bedrock: `anthropic.claude-sonnet-4-5-20250929-v1:0` (namespace prefix)
  - Google Vertex AI: `claude-sonnet-4-5@20250929` (@ separator)
- Stored in `model_registry.yaml` under `provider_model_id`
- Automatically selected for API calls based on provider
- Version tracked separately in database `model_version` field

### Benefits

- **Multi-version support**: Different providers can use different release versions
- **Cleaner code**: No version dates in application code
- **Easier updates**: Change provider-specific IDs without code changes
- **Better tracking**: Separate general ID and version in database

### Example

```python
# You use family-based ID
config = ModelConfig(summarization="claude-sonnet-5-6")

# System automatically uses correct provider ID for API:
# - Anthropic: "claude-sonnet-5-6"
```

## Configuration Methods

## Gemini Batch Infrastructure

Gemini batch execution is an opt-in, deferred-processing path. It is disabled
globally and every step remains synchronous by default. This change provides
the reusable persistence, provider, maintenance, and reporting infrastructure;
it does not switch any production pipeline call site to batch mode.

Configure the safe defaults in `settings/models.yaml`:

```yaml
batch:
  enabled: false
  flush_max_requests: 50
  flush_max_wait_minutes: 60
  fallback_max_attempts: 1
  inline_max_bytes: 18874368
batch_execution:
  content_filtering: sync
  caption_proofreading: sync
  youtube_rss_processing: sync
  youtube_processing: sync
```

`GEMINI_BATCH_ENABLED` overrides `batch.enabled`, but a step is deferred only
when its `batch_execution` value is also `batch`. Keep the global switch off
until a workflow-specific rollout has defined how the owning content is gated
and resumed.

The maintenance loop groups pending requests by step and model, submits ripe
groups, polls active Gemini jobs, reconciles results by `request_key`, and runs
bounded synchronous fallback. One worker per PostgreSQL cluster wins a fixed
advisory lock for each tick; other replicas skip it. The provider calls use
`client.aio.batches.create/get` and inline requests only. Payloads at or above
18 MiB are rejected before submission; JSONL file-mode and provider-file
cleanup are intentionally deferred.

Operational commands are read-only:

```bash
aca batch status
aca --json batch status
aca evaluate batch-savings
aca --json evaluate batch-savings
```

The savings command is an estimate based on documented token assumptions,
current model pricing, content counts, and a 50% batch multiplier. It does not
submit work. To roll back runtime behavior, set `GEMINI_BATCH_ENABLED=false`;
in-flight jobs remain persisted for inspection and reconciliation.

### 1. Environment-Based (Recommended for Production)

Set model IDs via environment variables (defined in `.env`):

```bash
# Use Haiku for cost optimization (family-based IDs)
MODEL_SUMMARIZATION=claude-haiku-4-5
MODEL_THEME_ANALYSIS=claude-haiku-4-5
MODEL_DIGEST_CREATION=claude-haiku-4-5
MODEL_HISTORICAL_CONTEXT=claude-haiku-4-5

# Provider API keys
ANTHROPIC_API_KEY=sk-ant-...
```

### Summary Input Limit

`SUMMARIZATION_MAX_INPUT_TOKENS` (default `100000`) sets how much of one item is
sent to the summarization model. Longer items are cut at the end and a warning
is logged. Tokens are estimated, so leave room below the model's context window
(200,000 for Claude Haiku 4.5).

### 2. Code-Based Configuration

For custom workflows or testing:

```python
from src.config.models import ModelConfig, ModelStep, Provider, ProviderConfig

# Configure specific models per step (using family-based IDs)
config = ModelConfig(
    summarization="claude-haiku-4-5",      # Fast extraction
    theme_analysis="claude-sonnet-5-6",    # Better reasoning
    digest_creation="claude-sonnet-5-6",   # Quality output
    historical_context="claude-haiku-4-5", # Simple queries
    providers=[
        ProviderConfig(provider=Provider.ANTHROPIC, api_key="sk-ant-...")
    ]
)

# Use in processors
from src.processors.summarizer import ContentSummarizer
summarizer = ContentSummarizer(model_config=config)
```

### 3. Model Override at Runtime

Override model for specific operations:

```python
# Override model for a single operation
from src.agents.claude import ClaudeAgent

agent = ClaudeAgent(
    model_config=config,
    model="claude-opus-4-5"  # Override to highest quality (family-based ID)
)
```

## Provider Configuration & Failover

### Multi-Provider Setup

Configure multiple providers for the same model (automatic failover):

```python
config = ModelConfig(
    providers=[
        # Primary: Direct Anthropic API
        ProviderConfig(
            provider=Provider.ANTHROPIC,
            api_key="sk-ant-primary-...",
        ),
        # Backup: AWS Bedrock (different pricing)
        ProviderConfig(
            provider=Provider.AWS_BEDROCK,
            api_key="bedrock-key-...",
            region="us-east-1"
        ),
        # Tertiary: Vertex AI
        ProviderConfig(
            provider=Provider.VERTEX_AI,
            api_key="vertex-key-...",
            project_id="my-project"
        )
    ]
)
```

### Failover Behavior

- Providers are tried in order of configuration
- If primary fails (API error, rate limit), automatically tries next provider
- All failures are logged; last error is raised if all providers fail
- Provider used is tracked in `provider_used` attribute for cost calculation

### Falling Back to Another Model

When every provider of a model fails, `LLMRouter` tries the models listed under
its `fallback_models` in `settings/models.yaml`, in order:

```yaml
claude-sonnet-5-6:
  fallback_models: [gpt-6.2-sol, grok-4.7]
claude-haiku-5-5:           # summaries
  fallback_models: [gpt-6-luna, grok-4.7]
```

- It moves on when a model declines, stops without an answer, or its API returns
  an error (outage, rate limit, no credits left). Errors in our own code don't
  trigger a fallback.
- A fallback model is skipped when its provider has no key (`OPENAI_API_KEY`,
  `XAI_API_KEY`).
- `LLMResponse.selected_model` and `provider` name the model that answered. Use
  them, not the configured model, to calculate cost or record authorship.
- If every model fails, the error names each one and its reason.
- With tools, the next model starts over, so tools may run a second time.
- Naming a `provider`, or passing `allow_fallback=False` to `generate()`, rules
  out other models. Evaluation judges do this to keep scores comparable.
- Chat does not fall back: its answer is already on screen as it streams.

### Yes/No Decisions

`LLMRouter.decide(model, text, questions)` answers up to 64 yes/no questions
about one text, each with the probability of "yes". Changing the model is a
configuration change (`MODEL_THEME_MATCHING`, `MODEL_ARTICLE_TYPE`, or
**Settings → Models**).

| Model | Provider | Key |
|---|---|---|
| `gpt-6-luna` | OpenAI | `OPENAI_API_KEY` |
| `gemini-decision-1` | Google | `GEMINI_API_KEY` |
| `jev-1.16` | TypeSafe | `TYPESAFE_API_KEY` |
| `clef-2` | Cloudflare | `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` |

Any text model works too: it answers the same questions as JSON.

`aca models check-decisions` asks all four models two sample questions about a
made-up text and shows which keys work.

- Refused or missing answers are listed in `unanswered`. **They never mean "no".**
- Clef shortens long input without an error, so a request that might not fit is
  not sent.
- Models marked `decision_only` can't write text. Only the `theme_matching`,
  `article_type` and `relevance` steps accept them.
- Probabilities of two models aren't on the same scale. Check `model` on the
  result before applying a threshold, because a fallback may have answered.

### Provider-Specific Pricing

The same model costs differently on different providers:

```yaml
# In model_registry.yaml (family-based keys, provider-specific IDs)
anthropic.claude-sonnet-4-5:
  provider_model_id: "claude-sonnet-4-5-20250929"  # Provider-specific ID for API calls
  cost_per_mtok_input: 3.00   # $3/MTok
  cost_per_mtok_output: 15.00  # $15/MTok

aws_bedrock.claude-sonnet-4-5:
  provider_model_id: "anthropic.claude-sonnet-4-5-20250929-v1:0"  # Bedrock format
  cost_per_mtok_input: 3.00
  cost_per_mtok_output: 15.00

google_vertex.claude-sonnet-4-5:
  provider_model_id: "claude-sonnet-4-5@20250929"  # Vertex format
  cost_per_mtok_input: 3.00
  cost_per_mtok_output: 15.00
```

## Cost Optimization Strategies

### Strategy 1: Mixed Model Configuration (Recommended)

Use cheaper models for simple tasks, premium models for quality-critical steps:

```python
# Cost-optimized configuration (family-based IDs)
config = ModelConfig(
    summarization="claude-haiku-4-5",      # $0.80/MTok input, $4/MTok output
    theme_analysis="claude-sonnet-5-6",    # $2/MTok input, $10/MTok output
    digest_creation="claude-sonnet-5-6",   # $2/MTok input, $10/MTok output
    historical_context="claude-haiku-4-5", # $0.80/MTok input, $4/MTok output
)

# Cost savings example (processing 100 content items):
# - Summarization: 100 content items x ~2K tokens = ~$0.80 (Haiku) vs ~$3.00 (Sonnet)
# - Theme analysis: 5 analyses × ~5K tokens = ~$0.38 (Sonnet)
# - Digest creation: 7 digests × ~8K tokens = ~$1.20 (Sonnet)
# Total: ~$2.38 vs ~$4.58 (all Sonnet) = 48% cost reduction
```

### Strategy 2: Quality-First Configuration

Use premium models for all steps when quality is paramount:

```python
# Maximum quality configuration (family-based IDs)
config = ModelConfig(
    summarization="claude-sonnet-5-6",
    theme_analysis="claude-opus-4-5",      # Highest reasoning capability
    digest_creation="claude-opus-4-5",
    historical_context="claude-sonnet-5-6",
)
```

### Strategy 3: Budget-Constrained Configuration

Use fastest, cheapest models for all steps:

```python
# Maximum cost savings (family-based IDs)
config = ModelConfig(
    summarization="claude-haiku-4-5",
    theme_analysis="claude-haiku-4-5",
    digest_creation="claude-haiku-4-5",
    historical_context="claude-haiku-4-5",
)
```

### Cost Tracking

All processors track token usage and calculate costs:

```python
from src.processors.theme_analyzer import ThemeAnalyzer

analyzer = ThemeAnalyzer(model_config=config)
result = await analyzer.analyze_themes(request)

# Access cost data
print(f"Tokens: {result.token_usage} ({result.input_tokens} in, {result.output_tokens} out)")
print(f"Cost: ${result.cost:.4f}")
print(f"Model used: {result.model_used}")
print(f"Provider: {analyzer.provider_used.value}")
```

## Adding New Models

### 1. Add Model to Registry

Edit `src/config/model_registry.yaml`:

```yaml
models:
  # Add new model definition (family-based ID)
  claude-opus-4-5:
    family: claude
    name: "Claude 4.5 Opus"
    supports_vision: true
    supports_video: false
    default_version: "20251024"

provider_model_configs:
  # Add provider-specific configuration
  anthropic.claude-opus-4-5:
    provider_model_id: "claude-opus-4-5-20251024"  # Actual API identifier
    cost_per_mtok_input: 15.00
    cost_per_mtok_output: 75.00
    context_window: 200000
    max_output_tokens: 8192
```

### 2. Use New Model

Set in environment or code:

```bash
# Environment (use family-based ID)
MODEL_THEME_ANALYSIS=claude-opus-4-5
```

```python
# Code (use family-based ID)
config = ModelConfig(
    theme_analysis="claude-opus-4-5"
)
```

## Adding New Providers

### 1. Add Provider Enum

Edit `src/config/models.py`:

```python
class Provider(str, Enum):
    ANTHROPIC = "anthropic"
    AWS_BEDROCK = "aws_bedrock"
    VERTEX_AI = "vertex_ai"
    AZURE_OPENAI = "azure_openai"
    MY_NEW_PROVIDER = "my_new_provider"  # Add here
```

### 2. Add Provider Configuration to YAML

```yaml
provider_model_configs:
  my_new_provider.claude-sonnet-4-5:
    provider_model_id: "provider-specific-identifier"  # Your provider's API identifier
    cost_per_mtok_input: 3.00
    cost_per_mtok_output: 15.00
    context_window: 200000
    max_output_tokens: 8192
```

### 3. Implement Provider Client (if needed)

For providers with different APIs, add implementation in processors:

```python
# In src/processors/theme_analyzer.py
def _call_llm_with_provider(self, provider_config: ProviderConfig, prompt: str):
    if provider_config.provider == Provider.MY_NEW_PROVIDER:
        # Custom implementation for new provider
        client = MyNewProviderClient(api_key=provider_config.api_key)
        response = client.generate(prompt=prompt, model=self.model)
        return response
    elif provider_config.provider == Provider.ANTHROPIC:
        # Existing implementation
        ...
```

## Testing Different Model Combinations

The test suite includes comprehensive tests for different model configurations:

```bash
# Run model combination tests
pytest tests/integration/test_e2e_model_combinations.py -v

# Tests include:
# - Haiku-only configuration (fast/cheap)
# - Sonnet-only configuration (quality)
# - Mixed configuration (optimized)
# - Cost calculation verification
# - Provider failover
# - Model override at agent level
```

## Configuration Best Practices

1. **Start with Mixed Configuration**: Use Haiku for summarization/historical context, Sonnet for theme analysis/digest creation
2. **Monitor Costs**: Track token usage and costs per pipeline run to optimize
3. **Test Before Production**: Use test configurations to verify behavior before changing production settings
4. **Provider Redundancy**: Configure at least 2 providers for production to handle API issues
5. **Environment Variables**: Use env vars for production; code-based config for testing
6. **Model Families**: Stick to same family (Claude) for consistency unless comparing frameworks

## Model Registry Reference

Current available models (see `model_registry.yaml` for full list):

**Note**: Model IDs are now family-based (no version dates). The system automatically uses the correct provider-specific identifier for API calls.

### Claude Family

- `claude-haiku-5-5`: Fastest, cheapest; writes the summaries ($0.10/$0.50 per
  MTok, five times that for prompts over 100K tokens)
- `claude-haiku-4-5`: Previous Haiku ($1/$5 per MTok)
- `claude-sonnet-5-6`: Balanced quality/cost ($2/$10 per MTok)
  - `refusal_fallback: true` in `settings/models.yaml` lets Anthropic finish a
    request this model declines on an older Sonnet, in the same call. The log
    then says which model answered and the category. Some categories
    (`general_harms`, `reasoning_extraction`) are never retried; those requests
    fail with the category in the error.
- `claude-opus-4-5`: Highest quality ($15/$75 per MTok)
- `claude-sonnet-4`: Legacy Claude Sonnet 4 ($3/$15 per MTok)

### Gemini Family

For framework comparison:

- `gemini-2.0-flash`: Fast, affordable, 1M context
- `gemini-2.0-pro`: High quality, 2M context

### OpenAI Family

- `gpt-4o`: Standard GPT-4o
- `gpt-4o-mini`: Smaller, faster GPT-4o
- `o1-mini`: Reasoning-focused model
- `gemini-2.0-pro-001`: Premium quality

### GPT Family

For framework comparison:

- `gpt-4.5-turbo-2025-02-27`: Latest GPT-4.5
- `gpt-4o-2024-11-20`: Multimodal GPT-4o

## Troubleshooting

### Model not found

Ensure model ID matches exactly in `model_registry.yaml`:

```python
# Check available models
from src.config.models import MODEL_REGISTRY
print(MODEL_REGISTRY.keys())
```

### Provider API error

Check API keys in `.env` and provider status:

```bash
# Verify environment variables
echo $ANTHROPIC_API_KEY
```

### Unexpected costs

Verify provider-specific pricing in YAML matches actual provider pricing:

```python
# Check cost calculation (use family-based ID)
cost = config.calculate_cost(
    model_id="claude-sonnet-5-6",
    input_tokens=1000,
    output_tokens=500,
    provider=Provider.ANTHROPIC
)
print(f"Estimated cost: ${cost:.4f}")
```

## Dynamic Routing

The system supports **dynamic LLM routing** — automatically selecting between a strong (expensive) and weak (cheap) model per pipeline step based on prompt complexity.

### How It Works

1. **Complexity classification**: Each prompt is embedded, then a lightweight logistic regression classifier predicts a complexity score (0.0–1.0)
2. **Threshold routing**: If score >= threshold → strong model; below → weak model
3. **Cold start fallback**: Before any classifier is trained, all prompts route to the strong model (safe default)

### Configuration

Dynamic routing is configured in `settings/models.yaml` under the `routing:` section:

```yaml
routing:
  summarization:
    mode: fixed          # "fixed" or "dynamic"
    enabled: false       # Must be true AND mode=dynamic for routing
    strong_model: claude-sonnet-5-6
    weak_model: claude-haiku-4-5
    threshold: 0.5
```

Override via environment variables:
```bash
ROUTING_SUMMARIZATION_MODE=dynamic    # Enable dynamic mode
```

### Evaluation Framework

The LLM-as-Judge evaluation framework measures whether the weak model produces acceptable quality:

1. **Create dataset**: `aca evaluate create-dataset --step summarization`
2. **Run evaluation**: `aca evaluate run <dataset-id>` — runs multi-judge consensus evaluation
3. **Calibrate threshold**: `aca evaluate calibrate --step summarization`
4. **View report**: `aca evaluate report --step summarization`

Judges use blinded A/B comparison with position randomization to mitigate bias. Consensus is computed via majority vote across 1–3 judges.

### API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/evaluation/datasets` | List evaluation datasets |
| POST | `/api/v1/evaluation/datasets` | Create dataset |
| POST | `/api/v1/evaluation/datasets/{id}/run` | Run evaluation |
| GET | `/api/v1/evaluation/report` | Cost savings report |
| GET | `/api/v1/evaluation/routing-config` | List routing configs |
| PUT | `/api/v1/evaluation/routing-config/{step}` | Update routing config |

### Key Files

| File | Purpose |
|------|---------|
| `src/services/complexity_router.py` | Embedding + classifier routing |
| `src/evaluation/judge.py` | LLM-as-Judge with blinded A/B |
| `src/evaluation/consensus.py` | Multi-judge consensus engine |
| `src/evaluation/calibrator.py` | Threshold calibration from eval data |
| `src/services/evaluation_service.py` | Dataset management & orchestration |
| `settings/evaluation.yaml` | Quality criteria per step |
