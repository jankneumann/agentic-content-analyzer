# Tasks: Keep a managed theme list

Each numbered part is one pull request.

## 1. List and starting themes

- [x] 1.1 Migration and models: `topics.definition`, `topics.group_id`, status `proposed`, `theme_groups`, `topic_aliases` (filled from existing topics)
- [x] 1.2 One shared constant for hidden statuses; lint and health leave themes on the list alone; compiling finds topics by all their names (depends on 1.1)
- [x] 1.3 Service: create, rename, move, merge (evidence, notes, references), retire, restore themes; add, rename, move, delete groups; approve the list; tests on real PostgreSQL (depends on 1.1)
- [x] 1.4 API routes for 1.3 (depends on 1.3)
- [x] 1.5 `aca kb propose-themes`: cluster existing free-text themes into a proposed list with areas, groups and themes (depends on 1.3)
- [x] 1.6 Theme list page: edit the tree and approve; check it in the running app on desktop and phone size (depends on 1.4)
- [ ] 1.7 Reader edits and approves the list

## 2. Model comparison

- [x] 2.1 `LLMRouter.decide` with step `theme_matching`, registry entries, and adapters for OpenAI, Google, TypeSafe, Cloudflare and text models; new key names in settings, seeding script and renderer
- [ ] 2.2 Reader stores the TypeSafe key and the Cloudflare token and account ID
- [x] 2.3 Candidate search
- [x] 2.4 Label view that hides model answers
- [ ] 2.5 Reader labels about 100 pairs and 40 names
- [ ] 2.6 Report (`aca kb compare-models`, built; the decision follows 2.5) with the measures, candidate search measured on its own, and the decision by the fixed rule

## 3. Matching in the daily run

- [ ] 3.0 Migration: `content_topics`, `theme_match_runs`; merge moves matches; split
- [ ] 3.1 Matching step after summarization, one transaction per article, with retry in the next run
- [ ] 3.2 Proposals: other-publication rule, suggested group, expiry, no duplicates within a run
- [ ] 3.3 Review list for unclear matches and proposals
- [ ] 3.4 Match the articles from 10 December onward
- [ ] 3.5 CLI and MCP tools on top of the API
- [ ] 3.6 Theme analysis and digests use the names on the list, and areas replace the fixed `category` values
- [ ] 3.7 Replace the `kb_match_similarity_threshold` matching and remove the unused `kb_pipeline_enabled`

## 4. Follow-up changes

- [ ] 4.1 Update roadmap item `ri-06` to build on this
- [ ] 4.2 Clickable themes, theme filter as a tree, theme page listing its summaries
