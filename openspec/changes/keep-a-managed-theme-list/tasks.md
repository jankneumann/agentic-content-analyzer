# Tasks: Keep a managed theme list

Each numbered part is one pull request, except part 3.

## 1. List and starting themes

- [x] 1.1 Migration and models: `topics.definition`, `topics.group_id`, status `proposed`, `theme_groups`, `topic_aliases` (filled from existing topics)
- [x] 1.2 One shared constant for hidden statuses; lint and health leave themes on the list alone; compiling finds topics by all their names (depends on 1.1)
- [x] 1.3 Service: create, rename, move, merge (evidence, notes, references), retire, restore themes; add, rename, move, delete groups; approve the list; tests on real PostgreSQL (depends on 1.1)
- [x] 1.4 API routes for 1.3 (depends on 1.3)
- [x] 1.5 `aca kb propose-themes`: cluster existing free-text themes into a proposed list with areas, groups and themes (depends on 1.3)
- [x] 1.6 Theme list page: edit the tree and approve; check it in the running app on desktop and phone size (depends on 1.4)
- [x] 1.7 Reader edits and approves the list

## 2. Model comparison

- [x] 2.1 `LLMRouter.decide` with step `theme_matching`, registry entries, and adapters for OpenAI, Google, TypeSafe, Cloudflare and text models; new key names in settings, seeding script and renderer
- [x] 2.2 Reader stores the TypeSafe key and the Cloudflare token and account ID
- [x] 2.3 Candidate search
- [x] 2.4 Label view that hides model answers
- [x] 2.5a Migration `content_types` and `publication_types`; step `article_type` with the two questions; page Article Types, where the reader corrects an issue, sets "always" for a publication and sees the errors per publication
- [x] 2.5b New question wording ("a substantial part") for models and page; draw questions from single articles only; button to draw them again (depends on 2.5a)
- [x] 2.5d Migration `content_relevance` and `publication_relevance`; step `relevance`; leave out rejected and non-English articles before summarizing; page Publications (depends on 2.5a)
- [x] 2.5e Gmail labels: import all enabled labels, note them on emails, use their areas, article type and relevance rule; settings on the page Publications; `aca kb propose-areas` (depends on 2.5d)
- [x] 2.5f Show all suggested themes on the page Theme Questions; add missing ones and order those that fit; migration `theme_questions.position`; the report measures search misses and the order (depends on 2.5b)
- [x] 2.5g Summaries follow how the article is built: migration `summaries.structure` and `summaries.points`, new summary prompt, points on the pages and in the models' input; a forced rerun keeps the old summary until the new one is stored (depends on 2.5f)
- [x] 2.5i Recognize the article type before the summary and let it decide what the summary keeps; items of news collections link to their sources (depends on 2.5g)
- [ ] 2.5h Summarize the articles of the theme questions again on the gx-10, before the report (depends on 2.5g)
- [ ] 2.5c Reader checks 40 types, draws the questions again on the gx-10 and labels about 100 pairs and 40 names (depends on 2.5b)
- [ ] 2.6 Report (`aca kb compare-models`, built; the decision follows 2.5c and 2.5h) with the measures, candidate search measured on its own, and the decision by the fixed rule

## 3. Matching in the daily run

Three pull requests, each useful on its own.

### 3a. Single articles

- [x] 3.1 Migration `theme_judgments`, `theme_match_runs`; merge rule. Doesn't need 2.6: a model without thresholds attaches nothing
- [x] 3.2 Internal job `match_themes` after every summary run; one transaction per article, retry in the next run; a second run changes nothing (depends on 3.1)
- [x] 3.3a Read matches with thresholds and limits (depends on 3.2)
- [x] 3.3b Page **Theme Matches**: review list, accept and reject, add a missing theme; checked in the running app on desktop and phone size (depends on 3.3a)
- [x] 3.3c Themes on the article page, with the same decisions; checked in the running app on desktop and phone size (depends on 3.3b)
- [ ] 3.3d Split a theme; similarity only, if the comparison picks it (depends on 2.6, 3.3b)
- [ ] 3.4 Proposals: other-publication rule, suggested group, expiry, no duplicates within a run (depends on 3.2)
- [x] 3.5a Theme analysis and digests use the names on the list; the Themes page shows areas instead of the fixed `category` values (depends on 3.2)
- [ ] 3.5b The knowledge base (topic pages, index, health check, Obsidian export, API) uses the areas; then remove `category` (depends on 3.5a)
- [x] 3.6a `aca kb match-themes` for a past period; shows themes, originals per website, and hides articles with open theme questions (depends on 3.3a)
- [ ] 3.6b Reader runs it for the articles from 10 December onward (depends on 2.5h, 3.6a)
- [ ] 3.7 Replace the `kb_match_similarity_threshold` matching and remove the unused `kb_pipeline_enabled` (depends on 3.2)

### 3b. Sections of aggregators

- [ ] 3.8 Migration `content_sections`; split by numbered blocks and links; tests with real layouts: repeated text, no links, teaser, more than 40 items (depends on 3.2)
- [ ] 3.9 Match section texts, unless their original is matched; second label set of 40 section pairs; show section matches when the check passes (depends on 3.8)
- [ ] 3.10 Issue page with sections and their themes; checked in the running app on desktop and phone size (depends on 3.9)

### 3c. Originals

- [x] 3.11 `validate_url` allows public addresses only
- [x] 3.12 Resolve the links of roundup items: redirects, tracking parameters, links never opened, `http` as `https`, 300 lookups a day (depends on 2.5i, 3.11)
- [x] 3.13 Join items about the same news and rank them; read-only report `aca kb news-report` (depends on 3.12)
- [ ] 3.13b Reader checks the report for the issues since 10 December: joined pairs, order, daily limit of 50 (depends on 3.13)
- [x] 3.14a Fetch and summarize originals within the limits; the digest uses them and waits up to 20 minutes (depends on 3.13)
- [x] 3.14b Match originals like any article; states per website (depends on 3.2, 3.14a)
- [ ] 3.15 "Mentioned by" on originals and "original not read" on sections; checked in the running app (depends on 3.3b, 3.14b)
- [ ] 3.16 CLI and MCP tools on top of the API (depends on 3.15)

## 4. Follow-up changes

- [ ] 4.1 Update roadmap items to build on this: `ri-06` (matches), `ri-01` (resolved links), `ri-02` (a section can belong to a story), `ri-03` (sections instead of its own splitting) and `ri-05` ("mentioned by" as evidence for the role "repeats")
- [x] 4.2a Theme map on the page Themes: connections, weeks, publications, and the articles of a theme; checked in the running app on desktop and phone size (depends on 3.3a)
- [ ] 4.2b Themes of articles link to the map, theme filter as a tree (depends on 4.2a)
- [x] 4.3a Test for links between articles ("same news", "builds on", "contradicts"): migration `link_questions`, page **Link Questions**, `scripts/weave_links.py` for Weave-8B, report `aca kb compare-link-models` (depends on 4.2a)
- [ ] 4.3b Reader judges the pairs and runs the comparison; then decide which links to build, if any (depends on 4.3a)
