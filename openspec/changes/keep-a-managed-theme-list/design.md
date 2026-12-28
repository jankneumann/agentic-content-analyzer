# Design: Keep a managed theme list

## What exists

- `topics` table: slug, name, category, status (`draft`, `active`, `stale`, `archived`, `merged`), `parent_topic_id`, `merged_into_id`, embedding, and evidence IDs in JSON columns.
- `KnowledgeBaseService._match_to_topic`: exact name, then the single most similar embedding above 0.85, otherwise a new topic at once. One cutoff has to serve both "same" and "different", so it either merges neighbours or creates duplicates.
- `kb_pipeline_enabled` is read by no code, so the daily run doesn't fill `topics`.
- Embeddings run locally on the gx-10 (`bge-small-en-v1.5`, 384 dimensions).

## Decisions

### 1. Use `topics` as the theme list

A second table would mean two lists to keep in step, and `ri-06` already builds on `topics`. Additions:

| Change | Part | Purpose |
|---|---|---|
| `topics.definition` | 1 | One or two sentences: what belongs, what doesn't. The model judges against this, not the name alone. |
| `topics.group_id` | 1 | The group a theme belongs to. |
| `topics.on_theme_list` | 1 | The reader manages this topic as a theme. Stays set when it has no group. |
| `TopicStatus.PROPOSED` | 1 | A theme not yet confirmed. Shown only on the theme list page. |
| table `theme_groups` (`name`, `area_id`, `position`) | 1 | Areas (`area_id` empty) and groups. |
| table `topic_aliases` (`name_key` unique, `name`, `topic_id`) | 1 | All names of a theme, its own included. `name_key` is lower case with punctuation and extra spaces removed; `+` and `#` stay, so "C++" and "C" differ. |
| table `content_topics` (`content_id`, `topic_id`, unique pair) | 3 | The match: `probability`, `state` (`attached`, `review`, `rejected`), `decided_by` (`model`, `reader`), `model`, `created_at`. |
| table `theme_match_runs` (`content_id` unique) | 3 | Whether an article was matched, when, and the last error. |

A table for matches instead of the JSON lists because filtering, counting and merging need it. It is added when something writes it.

**Existing code that reads `topics`:**

- Seven places hide `archived` and `merged` by naming them. They get one shared constant that also contains `proposed`.
- `kb lint --fix` archives topics without evidence, and `kb health --fix` marks old ones stale. Both leave themes on the list alone, with or without a group. Themes nothing was written about yet are not compiled, exported or checked.
- Names are changed in one service function, also for the existing `/kb/topics` routes, so names and aliases can't drift apart. A name that belongs to another theme is refused with a hint to merge; names of archived themes are free, and restoring one needs its name to be free again.
- Compiling articles finds a topic by any of its names and follows merges, so an old name doesn't create the theme again. Proposed themes are not used.
- Merging moves evidence, notes and references in part 1; matches follow in part 3.
- If two existing topics have the same name, the older one gets it and both stay. The reader can merge them.

### 2. Three levels, matched only at the lowest

| Level | Number | Example |
|---|---|---|
| Area | 5 to 8 | AI engineering |
| Group | 20 to 30 | Agents |
| Theme | 60 to 100 | Agent evaluation |

- Areas and groups have their own table, not rows in `topics`: compiling articles, health checks, search and the Obsidian export treat every topic as an article. An area has groups, a group has themes. The service refuses anything else, because the foreign keys alone would allow a theme directly in an area.
- **Articles are matched to themes only.** Groups and areas follow from the parents, so the levels can't contradict each other, and moving a theme needs no new model calls.
- An article counts once per group and area, even when several of its themes belong there.
- Each theme has one parent. A theme that fits two groups goes where the reader would look first.
- Areas and groups change only by the reader's decision. A proposed theme comes with a suggested group, which the reader can change. If no group fits, it is shown under "Not grouped yet" rather than forced into one.
- The numbers are targets for the starting list, not limits. "As appropriate" wins: an area with a single group is fine.
- The existing `category` column holds eight fixed values (`ml_ai`, `security`, ...). It stays for theme analysis until that uses the areas, then it is removed.

In the web app, filters and the Themes view show the levels as a tree. Choosing a group or an area includes everything below it.

### 3. Match in three steps

1. **Known names (code).** A summary's free-text theme that equals a theme name or alias gives a candidate.
2. **Find candidates (local embeddings).** For each free-text theme, the 5 nearest themes by name, alias and definition; for the executive summary, the 5 nearest. Merged, at most 20. This step only has to include the right theme, not rank it. Proposed themes are candidates too.
3. **Judge (model).** One request per article with title, executive summary, insights and free-text themes:
   - per candidate, yes/no: "Is this theme a main subject of the article, as defined?"
   - per free-text theme, one choice: which candidate means the same subject, or none.

Known names still go through the judgment: "Agents" in an article on estate agents should not count.

### 4. Act on the probability

| Probability | Result |
|---|---|
| 0.7 or more | Attached |
| 0.3 to 0.7 | On the review list, not shown as a theme |
| below 0.3 | Not stored |

These are starting values. The comparison sets the final ones.

### 5. New themes

A free-text theme with "none" at 0.7 or more becomes a proposal, with a definition written by the summary model. A proposal becomes active when an article from a *different publication* matches it, or when the reader approves it. One newsletter repeating itself is not enough. A proposal without a second match for 30 days is archived.

Articles are matched one at a time, so a proposal from one article is already a candidate for the next. Ten articles about one launch then give one proposal.

### 6. Reader decisions win

- A pair the reader accepted or rejected is never changed by the model.
- Merge: matches and aliases move to the remaining theme, the old one keeps `merged_into_id`, and its address leads to the new one.
- Split (part 3, needs matching): the reader names the new themes, and the articles of the old one are matched again against those only.
- Rename: the old name becomes an alias.
- Move: the theme gets another group; its matches stay as they are.

### 7. Failures stay isolated

Matching is a separate step after summarization, one transaction per article. If the model or the embedding server fails, the summary and the digest are still produced, the article is recorded as unmatched, and the next run tries it again.

### 8. Same functions everywhere

The API holds the logic (`/api/v1/kb/topics...`, extended with match, review, merge and split). `aca kb` commands and the MCP tools call the API, apart from the one-off command below. Every route needs the admin key or a login, as the existing `/kb` routes do.

## Starting list

1. Collect the free-text themes of the 10 to 25 December summaries.
2. Names that differ only in spelling become one, close ones (embedding) a cluster. This only shortens the input.
3. Sonnet 5.6 gets up to 300 clusters with their names, number of articles and publications, and returns areas, groups and themes with definitions, and which clusters belong to each theme. The names in those clusters become the theme's other names. Clusters it leaves out are counted in the output, not lost: part 3 matches those articles.
4. The reader edits the result on the theme list page. Nothing is active before that. A topic that already exists under the same name stays and takes over the place, definition and names of the proposed theme.
5. Match the December articles against the approved list (part 3).

This is a one-off maintenance command, `aca kb propose-themes`, run on the host like `aca manage backfill-chunks`. It is not a workflow and gets no operation type. It refuses to run when a list exists; `--replace` discards a list only while nothing in it is approved.

The reader confirmed 60 to 100 themes and asked for the two levels above. Company and product names are not themes; they belong to the knowledge graph.

## Model comparison

### Candidates

Prices and limits are from the providers' documentation, read on 27 December 2026.

| Candidate | Input price per million tokens | Notes |
|---|---|---|
| Embedding similarity only | none | Baseline. If a model doesn't beat this clearly, use none. |
| Haiku 5.5 | $0.10 (output $0.50) | Text model, already in use. States its probability in text, which may be poorly calibrated. |
| GPT-6 Luna, Decisions API | $0.10 | Existing OpenAI key. |
| Gemini Decision 1 | $0.10 | Existing Google key. Paid tier isn't used for training. |
| Jev 1.16.0 (TypeSafe) | $0.042 ($0.021 until 31 December 2026) | New key. |
| Clef 2 (Cloudflare) | $0.24 | New token and account ID. Open weights, so it could later run on the gx-10. |

Decision models return a probability directly and don't bill output. Gemini Decision 2 is a preview without a published price, so it is left out for now. Clef Flash ($0.038) is tried only if Clef 2 does well.

Estimated daily cost is a few cents at most for each. **Cost therefore does not decide; quality does.**

### Decision models behind the model router

`LLMRouter` gets one method next to `generate`:

```python
await router.decide(model, text, {question_id: question})  # -> probabilities, unanswered
```

- Only yes/no questions are built, at most 64 at a time, because matching needs nothing else.
- The registry in `settings/models.yaml` lists the decision models with their providers and prices. `Provider` gains `typesafe` and `cloudflare`. The step is `theme_matching`, so changing the model is a configuration change.
- `decide` uses the same fallback order, cost tracking and tracing as `generate`. A text model such as Haiku 5.5 answers the same questions as JSON, so it can be compared and can serve as fallback.
- Thresholds belong to a model and are stored with it. A fallback to another model uses that model's thresholds; a model without thresholds only fills the review list.

One adapter per provider hides these differences:

| | Questions | Per request | Special case |
|---|---|---|---|
| OpenAI | List, type `predicate` | 400 | Can refuse a single question |
| Google | Map, type `noul` | 1,000 | A safety block fails the whole request |
| TypeSafe | Map, type `noul` | 64k tokens | Error when too long |
| Cloudflare | Map, type `noul` | 64 | **Shortens long input without an error** |

A refused question goes to the review list; it never counts as "no". For Clef, input that could exceed its 65,536 tokens is refused before sending, because an answer about half an article would look like any other.

### Labels

The reader answers about 100 article-theme pairs with yes, no or not sure, on the page **Theme Questions**: two per article from 50 articles. They are drawn from the article's candidates, a third each from ranks 1 to 3, 4 to 10 and 11 to 20. Themes outside the candidates are left out, because the model never sees them. In addition 40 free-text names that aren't on the list: which theme, or none.

- No model has answered anything at that point, and the page shows no similarity or rank.
- Likely themes are drawn more often than they occur. Each pair stores how many candidates it stands for, so the report can weight it.
- "Not sure" answers are left out of the measures.
- Questions can be drawn again only while none is answered. If a theme is merged or removed, its pairs are dropped, because the definition they were judged by is gone.

### Measures

- **Wrong attachments** and **missed themes** at the thresholds
- Share that lands on the review list (work for the reader)
- Correct "none fits" decisions
- Calibration: of the pairs given about 80%, are about 80% right?
- Failed or refused requests, time per article, cost per article

The attach threshold is the lowest one with at most 5% wrong attachments. That is half the limit in rule 1, because a threshold set right at the limit exceeds it on about every second new sample; in a simulation, nearly perfect models failed that way. The review threshold is the highest one that drops at most 10% of the fitting themes. It needs a limit of its own: rule 2 below counts a missed theme and a review case the same, so by that sum alone the review list would always shrink to nothing.

Thresholds are chosen on part of the labels and measured on the rest, in five rounds, split by article, so they aren't judged on the labels that set them. Every model sees the same candidates, and candidate search is measured separately: how often is the right theme among the 20?

### Decision rule, fixed in advance

1. A candidate must keep wrong attachments at or below 10% of all attachments.
2. Among those, prefer the one with the fewest missed themes plus review cases.
3. 100 pairs can only show large differences, roughly 10 percentage points. If the difference is smaller, prefer a model whose provider is already in use, and Haiku 5.5 among those.

Missed themes and review cases are added up as a share of all pairs. Embedding similarity takes part as a candidate and wins when no model is clearly better. This, the two limits for the thresholds and the order of preference were settled on 27 December 2026, before the reader had answered any question.

`aca kb compare-models` prints the report. With `--apply` it stores the thresholds of all compared models and sets the chosen one. Every model gets all the questions the daily run would ask about an article, so time and cost are realistic.

The model is set in configuration as step `theme_matching`, with the existing fallback order. Labels are kept as a dataset for later models. The production rate of reader corrections is recorded per model.

### Privacy

Summaries, including those of paid newsletters, go to every provider in the comparison. OpenAI and Google already receive content from this app; TypeSafe and Cloudflare are new. The reader agreed to TypeSafe on 27 December 2026 and named Cloudflare's Clef as a candidate the same day. TypeSafe states it doesn't train on customer data; a standard retention period was not found. Daily use sends summaries only to the chosen model and its fallbacks.

Keys are stored in OpenBao as `typesafe_api_key`, `cloudflare_api_token` and `cloudflare_account_id`. The seeding script and the renderer accept only names they know, so both are extended first (task 2.1). A candidate without a key is skipped and named in the report.

## Not included

Trends and daily counts (`ri-06`), grouping into stories (`ri-05`), clickable themes and filters (next change).

## Risks

- **The list grows without limit.** Other-publication rule, 30-day expiry, and a monthly list of themes that share most of their articles.
- **Broad themes swallow everything.** Definitions state what doesn't belong; a theme on more than 20% of a week's articles is suggested for splitting.
- **Changing a definition changes past matches.** Only the model's decisions for that theme are repeated, never the reader's.
