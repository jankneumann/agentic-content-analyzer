# Tasks: Keep a managed theme list

Each numbered part is one pull request.

## 1. List and starting themes

- [ ] 1.1 Migration: `topics.definition`, `topics.level`, status `proposed`, `topic_aliases`, `content_topics`, `theme_match_runs`
- [ ] 1.2 Exclude proposed themes from existing `/kb` lists and article compilation
- [ ] 1.3 Rename, move, merge, split, retire in the service and API, with tests on real PostgreSQL
- [ ] 1.4 `aca themes propose-list`: cluster existing free-text themes into a proposed list with areas, groups and themes
- [ ] 1.5 Review page: edit the tree and approve the starting list; check it in the running app on desktop and phone size
- [ ] 1.6 Reader edits and approves the list

## 2. Model comparison

- [ ] 2.1 Candidate search, measured on its own
- [ ] 2.2 One question format with adapters for Haiku 5.5, GPT-6 Luna and Jev (needs a TypeSafe key from the reader)
- [ ] 2.3 Label view that hides model answers
- [ ] 2.4 Reader labels about 100 pairs and 40 names
- [ ] 2.5 Report with the measures and the decision by the fixed rule

## 3. Matching in the daily run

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
