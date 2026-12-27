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
