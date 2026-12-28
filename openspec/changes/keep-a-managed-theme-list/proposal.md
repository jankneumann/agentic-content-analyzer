# Keep a managed theme list

## Why

Themes are how the reader finds related material, but today each summary invents its own. `key_themes` is free text written per article, so "AI agents", "LLM Agents" and "Agentic AI" are three themes. Filtering by theme, following a theme over time and linking from a digest to a theme all need one shared list.

## What Changes

- One list of themes, each with a name, a short definition and other names, grouped into three levels: 5 to 8 areas, 20 to 30 groups and 60 to 100 themes.
- Every summarized article is matched to themes on the list. Each match stores a probability and who decided it.
- An article can have several themes, up to a limit, and the probability is the weight of each.
- Aggregator newsletters are split into sections. The original article behind each section is fetched, summarized once and matched; the issue itself gets no themes.
- Clear matches are attached automatically, unclear ones go to a review list.
- When nothing fits, a new theme is proposed. It becomes real when an article from another publication matches it or when the reader approves it.
- The reader can rename, move, merge, split and retire themes. Links and history follow.
- The matching model is chosen by a comparison on examples the reader labels.
- The original free-text themes are kept, so any decision can be repeated.

## Impact

- Affected code: `src/models/topic.py`, `src/services/knowledge_base.py`, `src/api/kb_routes.py`, the daily pipeline, `web/src/routes/themes.tsx`, one migration in part 1, one in part 2 and two in part 3, and one new operation type, `themes.match`. Fetching originals reuses the URL ingestion operation and `content_references`.
- Splitting aggregators and finding originals moves here from roadmap items `ri-01` and `ri-03`, which then use the stored sections.
- Brings the matching part of roadmap item `ri-06` (track topics over time) forward. `ri-06` then keeps the daily counts and trends.
- Needed by: clickable themes, the theme filter in the Summary list, and opening a theme's summaries from the Themes view.
