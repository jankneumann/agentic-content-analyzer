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
| table `content_types` (`content_id` unique) | 2 | The model's two probabilities and its name, and next to them the reader's type. The type that counts is worked out on reading, so the model's errors stay countable. |
| table `publication_types` (`publication` unique) | 2 | The type the reader set for all issues of a publication. |
| table `content_sections` | 3 | A section of an aggregator: `content_id`, `position`, `text_hash` (unique per issue), heading, text, gist, free-text themes and `reference_id`. The link, its target and the fetch state stay in `content_references`, which has them already. |
| table `theme_match_runs` (`content_id` unique) | 3 | An article that was matched: when, from which summary and by which model. |
| table `theme_judgments` (`content_id`, `topic_id`) | 3 | Every theme judged in that run with its `probability`; empty if the model refused the question. |

The reader's decision is a column of `theme_judgments`. `section_id` is added to both tables with the sections. States are text with check constraints, not PostgreSQL enums.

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
- **Articles and sections are matched to themes only.** Groups and areas follow from the parents, so the levels can't contradict each other, and moving a theme needs no new model calls.
- An article counts once per group and area, even when several of its themes belong there.
- Each theme has one parent. A theme that fits two groups goes where the reader would look first.
- Areas and groups change only by the reader's decision. A proposed theme comes with a suggested group, which the reader can change. If no group fits, it is shown under "Not grouped yet" rather than forced into one.
- The numbers are targets for the starting list, not limits. "As appropriate" wins: an area with a single group is fine.
- The existing `category` column holds eight fixed values (`ml_ai`, `security`, ...). Theme analysis shows the areas instead. The knowledge base still sorts by the column, and so do the folders of the Obsidian export; once they use the areas, it is removed.

In the web app, filters and the Themes view show the levels as a tree. Choosing a group or an area includes everything below it.

### 3. Match in three steps

This describes one text: a single-topic article, or a section whose original can't be read. Section 9 explains how aggregators are divided first.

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
| below 0.3 | Not shown |

These are starting values. The comparison sets the final ones.

**Every judged probability is stored; the result is worked out when reading.** Changed thresholds, limits or a new model's thresholds then apply at once and without new model calls. Each row is read with the thresholds of the model that produced it.

**Several themes with weights.** Each candidate is a separate yes/no question, so an article can fit several themes well. One question with all themes as options would not work here: its probabilities add up to 1, so two themes that both fit would get about 0.5 each and look unclear.

- The question becomes "Is a substantial part of this article about the theme ...? A passing mention is not enough." The present wording, "a main subject", allows only one to three themes, and the limits below would mean nothing. It has to change before the reader labels, because labels and models must answer the same question.
- The probability is the weight of the match. It says how sure the model is that the theme fits, not how much of the text is about it.
- At most 10 themes are attached to an article and at most 5 to a section text, the most probable first. Both are settings and upper limits, not targets.
- Themes the reader accepted are always attached and take up places first.
- Until the comparison has stored thresholds, no theme is attached: 0.3 or more goes to the review list.
- Until then, matches of an article aren't shown either while any theme question about it is open, the voluntary ones included. Knowing them would influence the answers that decide about the model.
- **Number of articles** for a theme, group or area: each article counts once.
- **Share of attention** (trends, `ri-06`): an article is divided among its themes by `probability / sum of its attached probabilities`, so eight themes don't make it count eight times.

### 5. New themes

A free-text theme with "none" at 0.7 or more becomes a proposal, with a definition written by the summary model. A proposal becomes active when an article from a *different publication* matches it, or when the reader approves it. One newsletter repeating itself is not enough, and neither are two newsletters linking to the same original, nor a match on a section text. A proposal without a second match for 30 days is archived.

Articles are matched one at a time, so a proposal from one article is already a candidate for the next. Ten articles about one launch then give one proposal.

### 6. Reader decisions win

- A pair the reader accepted or rejected is never changed by the model. Its probability is still updated, for information.
- "Yes" and "no" in Theme Questions count as decisions too, because it is the same question. A later decision on the page Theme Matches counts more.
- The reader can add a theme that wasn't suggested. It has no probability.
- Merge: if both themes were judged for the same article, a reader decision wins over the model, "accepted" over "rejected", and otherwise the higher probability stays. Matches and aliases move to the remaining theme, the old one keeps `merged_into_id`, and its address leads to the new one.
- Split (part 3, needs matching): the reader names the new themes, and the articles of the old one are matched again against those only.
- Rename: the old name becomes an alias.
- Move: the theme gets another group; its matches stay as they are.

### 7. Failures stay isolated

Matching is a job of its own, `match_themes`, that every summary run starts at its end; one transaction per article. Nothing waits for it, so the summary and the digest are produced whatever happens to it.

- The job isn't told which articles to match. It takes all single articles whose current summary is from the last three days and isn't matched yet. So the next run catches up on what failed, and a new summary is matched again.
- It is an internal job like `resolve_references`, not an operation type: nobody submits it, and a ninth public type would change the contract with every client.
- A failure is logged and raises no alert.
- `aca kb match-themes` does the same for a past period and shows the result.

**Theme analysis and digests** (`src/services/reader_themes.py`) don't depend on finished matches. The model gets the approved list with areas and definitions, and for each article the themes decided so far.

- It should use a name from the list where one fits, and may name a subject itself where none does, because news is often about something the list doesn't have yet. Such a theme has no area and is shown as "Not on your list".
- Code, not the model, makes the names equal: a name or other name of a theme becomes its name on the list, and themes that turn out to be the same become one.
- The analysis picks the most important themes of the period, so it leaves out some that articles have. The digest still gets these with the article.
- Among the themes it picks, accepted and attached matches add their article, rejected ones remove it. A theme that loses all its articles this way is dropped. Unsure ones are left to the analysis; it doesn't store its choice as a match.
- Sections of a digest keep only themes on the list or in its analysis.
- Without an approved list, everything stays as before.

**Theme map** (`src/services/theme_map.py`). The page Themes shows how themes connect and when they come up. It reads matches from PostgreSQL, not the knowledge graph:

- "Which articles have this theme" has an exact answer there, with dates, publications and roundups. The daily pipeline doesn't fill the graph, and filling it costs model calls for every article.
- The API returns articles with their themes. The page counts weeks and shared articles itself, so filters need no new request.
- Two themes are as close as the share of articles they have in common. Each keeps at least its three closest connections; with all of them nothing could be read.
- Before the model comparison, suggestions from 50% count too, marked as such, because nothing else would be there. Articles with open theme questions stay hidden.
- Links that nobody stored, such as "contradicts", need a model. The next section tests whether one finds them well enough.

**Test for links between articles** (`src/services/link_comparison.py`). Before any link is built, the reader judges up to 60 pairs, and the models answer the same questions.

- Each new article would be compared with its 3 closest older ones, so the pairs are drawn from those. Half come from the closest quarter; each pair counts for as many as it stands for.
- Each kind of link is one yes/no question. Measures, limits and rule are those of the theme comparison. A kind with fewer than 10 links isn't compared.
- The connected models read one pair at a time. Weave-8B reads all articles at once, which should make its answers consistent. It needs PyTorch and a GPU with 24 GB, so it runs apart from the app and exchanges JSON files with it. Only if it clearly wins is a service of its own worth it. Its license allows only non-commercial use, as here.
- "Contradicts" is probably rare among 60 pairs. If too few are found, the next round can draw the pairs that any of the models takes for a contradiction.

### 8. Same functions everywhere

The API holds the logic (`/api/v1/kb/topics...`, extended with match, review, merge and split). `aca kb` commands and the MCP tools call the API, apart from the one-off command below. Every route needs the admin key or a login, as the existing `/kb` routes do.

### 9. Aggregators: match the originals, not the issue

A newsletter that collects news has no single theme. Matching the whole issue gives a vague mix and hides who wrote the original.

**Recognize the type (decision model).** Two yes/no questions per issue, sent with title, publication, the number of links and words, and the text itself (the first 40,000 characters, link addresses cut to the website). A summary reads like one article even when the issue is a collection, so neither the model nor the reader can judge by it:

- `collects`: "Does this consist mainly of separate items on different subjects, each pointing to a source elsewhere?"
- `own_article`: "Does this contain a developed article or analysis of its own on one subject?"

| `collects` | `own_article` | Type | What is matched |
|---|---|---|---|
| no | any | `single` | The article |
| yes | no | `aggregator` | Its sections or their originals |
| yes | yes | `mixed` | Its own article, and its sections or their originals |

- The model step is `article_type`, through the same `LLMRouter.decide`. It runs before each summary (section 12) and before the model comparison, so it starts with a provider already in use: GPT-6 Luna through the Decisions API.
- An answer of 0.5 or more counts as yes. The reader can correct one issue or set "always" for a publication; both win over the model. The issue wins over the publication.
- For articles summarized before, the page **Article Types** starts the recognition, 24 articles per request until none is open. There the reader also checks 40 types with the full article at hand, and sees the errors per publication. 30 are drawn weighted by how close the model's answers are to 50%, 10 from the rest across all types. Errors are shown apart for sure (80% or more) and unsure answers, because the sample holds more unclear articles than there are.
- Theme questions can't be drawn while more than 10% of the articles have no type.
- Papers, videos, podcasts and single posts are `single` without a question.
- An email that only teases one article behind a link is `single` for now. The run counts them, so they can be handled later if there are many.

**Split into sections.** Code divides the stored text into numbered blocks and numbered links. The summary model returns for each section the block numbers, the number of the main link, a gist of one or two sentences and one to three free-text themes. Text and link are taken by number from the stored issue, so the model can't invent them, and repeated or reworded text can't lose a section.

- Advertising, job offers, event notices and links to the newsletter itself are left out.
- At most 40 sections per issue. The run records how many links were assigned to a section and how many blocks were left over.
- A section is identified by its text, not its position, so splitting again keeps the reader's decisions.
- Gist and free-text themes give a section the same input as a summary, so candidate search works the same way.

**Stage 1: match the section text.** This works without fetching anything and gives aggregators useful themes early. Thresholds measured on summaries are unproven for such short texts, so section matches are shown only after the reader has labelled 40 section pairs and at most 10% of the attachments are wrong.

**Stage 2: match the original.** The section's link is followed, the original is fetched, summarized and matched like any article. Once it is matched, the matches on the section text are kept but no longer shown or counted.

- An original is fetched once, however many newsletters link to it. The key is the final address after redirects, without tracking parameters, or the address the page itself names as canonical. Articles already stored, such as from RSS, are used as they are.
- If the original can't be read (paywall, dead link, over the limit) or there is no link, the section text stays and is marked "original not read".
- If the original is an aggregator itself, it is not split; the section text stays.
- An original dropped by the ingestion filter drops its sections too.
- Of different articles about the same news, one is fetched: from the website the news is about, otherwise the one linked most often. Bringing articles together everywhere is the job of stories (`ri-03`).

**Which originals (`news_ranking.py`).** At most 50 a day, set by the reader.

- Items are joined when they lead to the same address, or when their title and text are similar enough (0.85). That value is not measured yet; the report lists the pairs on both sides of it for the reader to check.
- News mentioned by more publications comes first. Repeats in one publication count once. Ties go to the news closest to a theme on the list.
- News that misses the cut stays a candidate for two more days, so another mention can move it up.
- This is a count, not a graph algorithm: links are followed one level deep only, and `content_references` in PostgreSQL holds what is needed. The graph database only knows links whose target is stored, so it can't show what is missing.
- `aca kb news-report` shows the choice for past days without fetching an article. The same functions choose the originals later.

**Where links lead (`link_lookup.py`).** Newsletters wrap links in tracking addresses. Some contain the real address; the others are opened, at most 300 a day, reading only the redirect and not the article. `link_destinations` remembers the result under a hash of the link, because the link identifies the subscriber. Failures are tried on three days.

**Which links are opened.**

- Only the main link of a section. Never opened: addresses in the `List-Unsubscribe` header, and addresses or link texts for unsubscribing, preferences, referral, sharing and login. This is a list in code and doesn't depend on the model.
- Feeds, playlists and media files are skipped, with the rule the X bookmarks already use (`expansion_skip_reason`).
- `validate_url` allows public addresses only. It used to let 100.64.0.0/10 through, the range Tailscale uses.
- The gx-10's proxy allows HTTPS only. A plain `http` link is tried as `https`.
- Requests carry no cookies. Following a tracking link still tells the newsletter that the subscriber clicked; that can't be avoided.

**Where it runs.** The pipeline has a stage between the summaries and the digest (`src/workflows/originals.py`). It needs no operation type of its own: originals are normal `url` ingestions, followed by one normal summary run, which recognizes their types first.

- The digest waits at most 20 minutes in total: up to 6 for looking up links, and the last 8 are kept for summaries. The deadline is stored with the pipeline, so a restart doesn't extend it.
- Whatever goes wrong here, the digest is written with the roundups' text. A page that can't be read doesn't raise an alert.
- `news_originals` remembers each original, the day of news it was chosen for, and the items that mention it. The daily limit counts by that day, so catching up on missed days or running a day twice gives the same result.
- An original fetched too late gets its summary with the next run, but is not added to a later digest.
- A page with fewer than 100 words counts as not read.
- Their summary run also starts the matching (section 7), so an original is matched like any other article.

**Digests use the originals** (the reader's decision), because a roundup no longer has a summary of its own. For an item whose original isn't ready in time, the digest uses the text of the roundup.

**Date.** An original keeps its own publication date if the page states one that isn't after the news about it; otherwise it gets the day it was chosen for. Lists by theme sort by the day it was first mentioned.

**What the reader sees.** A theme lists the original, with "mentioned by" and the issues. An issue shows its sections, each with a link to the original and its themes. The issue itself has no themes.

### 10. Leave out what isn't on the list

Newsletters and feeds bring articles that have nothing to do with the reader's themes, and some in other languages. They cost summaries, fill digests and suggest themes nobody wants.

- **What counts as relevant is the approved theme list.** There is no second list of topics. One yes/no question per area names its groups and themes; the highest probability counts. The model step is `relevance` and reads the first 12,000 characters.
- **The reader decides per publication** on the page **Publications**: keep, check each article, or reject with a reason. The model only suggests: keep from 80% relevant articles, reject up to 20% and from three articles, otherwise check each.
- **Check each article** leaves out articles below 20%. Unsure ones stay.
- **Articles that are clearly not in English are left out** without a decision, unless the publication is kept. Code decides this by common small words, without a model.
- Only subscriptions are checked: Gmail, RSS, Substack and blogs. What the reader saved, and videos, papers and searches, always stay.
- The check runs right before summarizing, the one step every source goes through. If it fails, the articles stay in.
- An article left out gets the status `filtered_out` with the reason and no summary, and is missing from new digests, article types and theme questions. Taking the decision back restores it. Finished digests don't change.

### 11. Gmail labels are a hint

The reader sorts newsletters with Gmail labels. Each label is one Gmail source, and its settings say what the label means.

| Setting | Effect |
|---|---|
| `enabled` | Whether its emails are imported. |
| `areas` | The 5 closest themes of these areas are always among the 20 candidates. The text still decides which themes fit. |
| `only_fitting` | An article stays only if it fits the theme list with 0.5 or more. A decision for the publication wins. |
| `article_type` | Every email gets this type without asking the model. A correction by the reader wins. |

- **A label never assigns a theme.** Labels are broad, and one email can be about something else.
- An email can have several labels. Their areas add up, and `only_fitting` counts only if all of them ask for it.
- Labels are stored in the article's metadata. Each import also notes them on emails of the last 30 days that were stored before. If that fails, the import still counts.
- One label that can't be imported doesn't stop the others.
- The reader changes the settings under **Publications**, section "Mail labels". They are stored as source overrides.
- `aca kb propose-areas` proposes the areas Data & Knowledge, Tech Industry, and Media & Telecom. Names already in use, also by retired themes, are skipped. Nothing counts until the reader approves it.

The older ingestion filter stays off. It compares articles with a description of interests, separately from the theme list, and rejects whole issues for words such as "sponsored content".

### 12. Summaries follow how the article is built

One prompt asked for two or three sentences and about three themes, whatever the article. An article with 25 predictions by different people lost most of them, and the models that match themes read only the summary.

- The decision model recognizes the article type (section 9) first, for the whole batch, before any summary is written. If it fails, the articles are summarized without a type.
- `single`: the summary model names the structure: `article` (one argument), `points` (one subject, several points) or `ideas` (separate ideas, often by several people). It then lists the points or ideas with title, detail, who said it and one or two themes, at most 40.
- `aggregator`: not summarized as one text. The summary holds the items, one entry each, and one or two sentences on what they are about.
- `mixed`: the summary is about the issue's own article; the entries are its news items.
- A collection of ideas has the type `single`, because its items don't point to a source elsewhere.
- In collections, links are shown to the summary model by number, and code puts the stored address back. So the model can't invent a link, and long tracking addresses don't fill its input. These links are what following them to the originals (section 9, stage 2) starts from.
- A type the reader corrects later counts for the next summary of that article. The stored summary stays until it is written again.
- The summary lists up to eight themes for a collection, but only those a substantial part is about, the same rule as for matching. The themes of a single entry aren't searched or attached: one idea in 25 is a passing mention. They are stored, so they can serve later if ideas should be matched on their own.
- The page Theme Questions shows the points without their themes, so that the summary model doesn't steer the reader's answers.
- The points are part of what the matching models read. Thresholds measured on older summaries don't hold, so the articles of the questions are summarized again before the comparison.
- Summaries from before have neither field and stay as they are.
- A forced rerun used to delete the summary first, so a failing model left the article with none. It now replaces the summary in the transaction that stores the new one.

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
- Questions are drawn from single articles only. A set drawn before articles had a type is drawn again, which is possible as long as none is answered. "Not sure" for every aggregator would leave too few fitting pairs for the 5% rule.
- The page also lists the other suggested themes, by name, so that the order gives nothing away. Judging them is optional. The reader can add a theme the search missed, and order the themes that fit.
- Undrawn answers count only when all suggested themes of an article are judged; then each pair stands for itself. Whoever ticks only what fits leaves out the others, and nearly every theme would seem to fit.
- A theme only the reader found counts as a miss of the search, not of a model, because no model would get to see it.
- The report says how often a model's probabilities agree with the reader's order. This tests whether a probability can serve as a weight (section 4). It doesn't take part in the decision rule, which stays as fixed on 27 December.
- 40 pairs on section texts are a second set, labelled later (section 9, stage 1). They check the thresholds and don't choose the model.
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

Recognizing the type sends the article text to the model of the step `article_type` (OpenAI by default). OpenAI already gets article texts when it stands in for the summary model.

Keys are stored in OpenBao as `typesafe_api_key`, `cloudflare_api_token` and `cloudflare_account_id`. The seeding script and the renderer accept only names they know, so both are extended first (task 2.1). A candidate without a key is skipped and named in the report.

## Not included

Trends and daily counts (`ri-06`), grouping into stories (`ri-05`), clickable themes and filters (next change).

## Risks

- **An aggregator is taken for a single article, or the reverse.** The reader checks 40 types; errors are reported per publication, and "always" for a publication fixes the stubborn ones.
- **Many more articles.** The limits bound fetches and summaries. The run records originals found, fetched, left out and unreadable, per website.
- **Weights look more exact than they are.** They are only as good as the calibration measured in the comparison. The page shows the order, not the number.
- **The list grows without limit.** Other-publication rule, 30-day expiry, and a monthly list of themes that share most of their articles.
- **Broad themes swallow everything.** Definitions state what doesn't belong; a theme on more than 20% of a week's articles is suggested for splitting.
- **Changing a definition changes past matches.** Only the model's decisions for that theme are repeated, never the reader's.
