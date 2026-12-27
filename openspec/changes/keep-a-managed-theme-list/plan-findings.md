# Plan findings

## Iteration 1 (27 December 2026, single reviewer, checked against the code)

| # | Type | Criticality | Finding | Fix |
|---|---|---|---|---|
| 1 | feasibility | high | Areas and groups as `topics` rows would be compiled, exported and archived as orphans by existing code | Own table `theme_groups` |
| 2 | consistency | high | Seven queries hide statuses by name; proposed themes would show in all of them | One shared constant |
| 3 | completeness | high | `kb lint --fix` would archive approved themes without articles | Grouped themes are exempt |
| 4 | scope | medium | Match tables had no writer in part 1 | Moved to part 3, with split |
| 5 | clarity | medium | `aca themes` next to the existing `aca theme` | `aca kb propose-themes` |
| 6 | feasibility | medium | Proposing a list as a workflow would need a ninth operation type | One-off maintenance command |
| 7 | completeness | medium | No rule for name collisions, repeated proposing, unusable model replies | Scenarios added |

Left as they are: none at medium or above.

## Iteration 2 (27 December 2026, Codex; one outside reviewer, so no cross-check between vendors)

| # | Type | Criticality | Finding | Fix |
|---|---|---|---|---|
| 1 | compatibility | high | Two existing topics may share a name, which would fail the migration | Older one gets the name, both stay |
| 2 | correctness | high | Compiling articles would bypass other names, merges and approval | Part of 1.2 |
| 3 | completeness | high | Merge didn't mention evidence, notes and references | Part of 1.3 |
| 4 | correctness | high | Themes without a group weren't protected from clean-up | `topics.on_theme_list` |
| 5 | correctness | medium | `related_topic_ids` is rewritten by compiling and holds topic ids only | Second group dropped |
| 6 | correctness | medium | Foreign keys don't enforce the three levels | Service checks, tested |
| 7 | consistency | high | Rules for names after archiving and restoring missing | Names are freed and claimed again |

## Code review of part 1 (27 December 2026, Codex; one outside reviewer)

Six defects found, all fixed and tested: `--replace` failed with production's session settings; themes with evidence but no article were never compiled; two merges at the same time lost evidence; a proposed theme could take a name another topic had before; references to a merged topic stayed; a restored theme lost its place on the list. The tests now use production's session settings.
