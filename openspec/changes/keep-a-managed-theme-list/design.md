# Design: Keep a managed theme list

## What exists

- `topics` table: slug, name, category, status (`draft`, `active`, `stale`, `archived`, `merged`), `parent_topic_id`, `merged_into_id`, embedding, and evidence IDs in JSON columns.
- `KnowledgeBaseService._match_to_topic`: exact name, then the single most similar embedding above 0.85, otherwise a new topic at once. One cutoff has to serve both "same" and "different", so it either merges neighbours or creates duplicates.
- `kb_pipeline_enabled` is read by no code, so the daily run doesn't fill `topics`.
- Embeddings run locally on the gx-10 (`bge-small-en-v1.5`, 384 dimensions).

## Decisions

### 1. Use `topics` as the theme list

A second table would mean two lists to keep in step, and `ri-06` already builds on `topics`. Additions:

| Change | Purpose |
|---|---|
| `topics.definition` | One or two sentences: what belongs, what doesn't. The model judges against this, not the name alone. |
| `topics.level` | Area, group or theme. |
| `TopicStatus.PROPOSED` | A theme not yet confirmed. Shown only on the review page. |
| table `topic_aliases` (`name_key` unique, `topic_id`) | Other names. `name_key` is lower case with punctuation and extra spaces removed. |
| table `content_topics` (`content_id`, `topic_id`, unique pair) | The match: `probability`, `state` (`attached`, `review`, `rejected`), `decided_by` (`model`, `reader`), `model`, `created_at`. |
| table `theme_match_runs` (`content_id` unique) | Whether an article was matched, when, and the last error. |

A table instead of the JSON lists because filtering, counting and merging need it.

### 2. Three levels, matched only at the lowest

| Level | Number | Example |
|---|---|---|
| Area | 5 to 8 | AI engineering |
| Group | 20 to 30 | Agents |
| Theme | 60 to 100 | Agent evaluation |

- `topics.level` (`area`, `group`, `theme`) states the level, `parent_topic_id` the place. A theme's parent is a group, a group's parent an area. The service refuses other combinations.
- **Articles are matched to themes only.** Groups and areas follow from the parents, so the levels can't contradict each other, and moving a theme needs no new model calls.
- An article counts once per group and area, even when several of its themes belong there.
- Each theme has one parent. A theme that fits two groups goes where the reader would look first; the other link is stored in `related_topic_ids`.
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
- Split: the reader names the new themes, and the articles of the old one are matched again against those only.
- Rename: the old name becomes an alias.
- Move: the theme gets another group; its matches stay as they are.

### 7. Failures stay isolated

Matching is a separate step after summarization, one transaction per article. If the model or the embedding server fails, the summary and the digest are still produced, the article is recorded as unmatched, and the next run tries it again.

### 8. Same functions everywhere

The API holds the logic (`/api/v1/kb/topics...`, extended with match, review, merge and split). `aca themes` and the MCP tools call the API.

## Starting list

1. Collect the free-text themes of the 10 to 25 December summaries.
2. Cluster them by embedding in steps: names for the same subject become one theme, close themes one group, close groups one area. Then let Sonnet 5.6 propose names, definitions and aliases, and move what the clustering put in the wrong place.
3. The reader edits the result on the review page. Nothing is active before that.
4. Match the December articles against the approved list.

The reader confirmed 60 to 100 themes and asked for the two levels above. Company and product names are not themes; they belong to the knowledge graph.

## Model comparison

### Candidates

| Candidate | Price per million tokens (input / output) | Notes |
|---|---|---|
| Embedding similarity only | none | Baseline. If a model doesn't beat this clearly, use none. |
| Haiku 5.5 | $0.10 / $0.50 | Provider already in use. States its probability in text, which may be poorly calibrated. |
| GPT-6 Luna | $0.10 / $0.50 | Provider already in use as fallback. Same limitation. |
| Jev 1.16.0 (TypeSafe) | $0.042 input ($0.021 until 31 December 2026) | Made for yes/no judgments and returns the probability directly. New provider, new key. No published calibration figures found. |

Estimated daily cost is about 1 cent for Jev and 2 to 3 cents for the others. **Cost therefore does not decide; quality does.**

### Labels

The reader labels about 100 article-theme pairs with yes or no, on the review page: a third similar, a third borderline, a third dissimilar by embedding, from at least 30 articles. In addition 40 free-text themes: which theme on the list, or none. The models' answers stay hidden until all labels are set.

### Measures

- **Wrong attachments** and **missed themes** at the thresholds
- Share that lands on the review list (work for the reader)
- Correct "none fits" decisions
- Calibration: of the pairs given about 80%, are about 80% right?
- Failed or refused requests, time per article, cost per article

Thresholds are chosen on part of the labels and measured on the rest, in five rounds, split by article, so they aren't judged on the labels that set them. Every model sees the same candidates, and candidate search is measured separately: how often is the right theme among the 20?

### Decision rule, fixed in advance

1. A candidate must keep wrong attachments at or below 10% of all attachments.
2. Among those, prefer the one with the fewest missed themes plus review cases.
3. 100 pairs can only show large differences, roughly 10 percentage points. If the difference is smaller, use Haiku 5.5, which needs no new provider.

The model is set in configuration as step `theme_matching`, with the existing fallback order. Labels are kept as a dataset for later models. The production rate of reader corrections is recorded per model.

### Privacy

Jev would receive summaries, including those of paid newsletters. TypeSafe states it doesn't train on customer data; a standard retention period was not found. The reader agreed on 27 December 2026 to use it for the comparison. Daily use follows the decision rule. It needs a TypeSafe key, stored in OpenBao.

## Not included

Trends and daily counts (`ri-06`), grouping into stories (`ri-05`), clickable themes and filters (next change).

## Risks

- **The list grows without limit.** Other-publication rule, 30-day expiry, and a monthly list of themes that share most of their articles.
- **Broad themes swallow everything.** Definitions state what doesn't belong; a theme on more than 20% of a week's articles is suggested for splitting.
- **Changing a definition changes past matches.** Only the model's decisions for that theme are repeated, never the reader's.
