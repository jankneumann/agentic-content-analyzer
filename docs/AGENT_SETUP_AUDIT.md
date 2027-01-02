# Agent setup review, 29 December 2026

**Recommendation** — Keep one shared catalog and make external services
optional. Use GitHub Issues for follow-up, GX-10 for production, and ACA's
stdio MCP server only in checkouts that need it. See the
[setup and verification guide](AGENT_SETUP.md).

## Scope and evidence

This review covers the year from 2025-12-29 through 2026-12-29 on
[main at 9b7ec7e9](https://github.com/jankneumann/agentic-content-analyzer/tree/9b7ec7e9).
It includes merged contributions regardless of author. Git history shows
changes, not invocation frequency. Decisions use working callers, current
infrastructure, workflow dependencies and duplicate content. Machine-specific
configuration, transcripts and credentials stay outside this report.

Before the refresh, 244 tracked client `SKILL.md` files represented overlapping
snapshots (73 shared, 83 Claude, 44 Codex and 44 Gemini). Three more client
links pointed to one ACA deployment source. Across those paths there were
**96 distinct directory names**. Seven Codex and Gemini feature directories
even advertised their `linear-*` counterpart's name.

This branch keeps 80 of the 96, retires 16 and adds four for **84 skills**.
The catalog contains 71 toolkit entries, 12 OpenSpec workflows and ACA
deployment. Claude links to the same files. The old three-entry
`skills-lock.json` covered two retired skills and Neon. The selected Neon
files now come from the pinned toolkit like the other vendor references.

## Instructions and client settings

| Commit or period | Change | Decision |
|---|---|---|
| Jan 10, `7d3153f3` | Root and OpenSpec instructions introduced proposal workflow | Keep spec discovery through the CLI and tracked schemas |
| Jan 18, `d0650960` | Added session completion, push and Beads tracking | Keep verification and push, scope cleanup to the task |
| Jan 19, `9495cd28` and `0e3f0b07` | Added documentation routing and updated OpenSpec migration notes | Keep task links and historical case studies |
| Jan 23, `e2dfbbf5`, `f63f1aef` | Added provider links and Beads details, moved commands toward skills | Repair missing anchors and keep current workflows |
| Feb 19–23, `5406ade0`, `6071e2af`, `a4e78727`, `15ad84ad` | Removed `openspec/AGENTS.md` and the root include, checked in client bundles and deployment skill | Leave the obsolete include removed and retain the native commands |
| Mar 4–28, `17142a38`, `2202d6ea`, `055a101c` | Added provider skills, four Supabase `AGENTS.md` copies and the shared skill tree | Keep one nested guide and correct its partial-index example |
| Mar 31–May 19, `8aa5bb03`, `533bfb8a`, `e686d9ee`, `6c2b70c7`, `14395d91` | Toolkit syncs, public-release cleanup and merge reliability fixes | Keep `auto-dev-loop` retired and use the current merge tools |
| Apr 11–Jul 28, `55e4c48f`, `e2a9aaeb`, `579d0878` | Added the cloud hook, moved away from permission bypass, removed auto mode | Gate startup on remote sessions, keep explicit prompts and remove Railway host allowances |
| Jul 22, `ba83eb38`, `40007fe6` | Replaced Beads guidance with GitHub Issues and tracked OpenSpec schemas | Keep both decisions and retire the leftover merge driver |
| Aug 18–Sep 26, `c961739e`, `9877d5fe`, `0390a68d`, `3b64960b`, `627f82fa`, `d86fb2d8` | Bundle refreshes, all-origin rebase preference, context Make targets and staging guard | Restore rebase after a sync reverted it. Test both that behavior and the exclusion of `.git-context/` |
| Nov 15–27, `8cfeb1b0` | Railway retired and deployment files removed | Replace the stale production skill and provider scripts with the [GX-10 runbook](runbooks/gx10-update.md) |

## MCP history

| When | Evidence and decision |
|---|---|
| January | Context7 became mandatory in `b89d75e0` and remained so in `55f4e0d0` without a project registration. Make it optional and allow official documentation. Graphiti's old MCP setup predates this window. ACA uses [graphiti-core](../src/storage/graphiti_client.py) directly. |
| March | Neon templates arrived in `2202d6ea`. Keep one as an optional example. The ACA server started in `0257208c`, with arXiv and references added in `bdba77a9` and `155ed6b3`. |
| April | `d384916c` and `89e35c9f` added client and desktop installers. Replace the shared settings JSON registrations with opt-in project configuration. Keep desktop targets explicit. Model, sync, KB, Hugging Face and transport work culminated in OpenAPI alignment (`b2c36e03`, `f03a0de2`). |
| May | Five May 9 ingestion changes standardized responses. The Langfuse template and installer arrived in `6c2b70c7`. Keep prompt access optional, remove the global token writer and avoid a default cloud endpoint. |
| July | `18d129a6`, `e697bcfb`, `d17987bb`, `b78fb039`, `e8c1baad` consolidated tools, standardized errors and shared workflows. Keep the [canonical manifest](../src/mcp_tools/toolsets.py) as the authority over older examples. |
| August–September | Preserve the SDK compatibility cap (`bdfd40d6`), vault ingestion, observability, X bookmarks and retries (`56f8973f`, `37d955c0`, `4ae662b9`, `e90353cd`). |
| December | Gmail date bounds, managed themes and search behavior changed in `1a6e155e`, `94b9fe12` and `386541e8`. Stdio discovery yielded 43 tools. Keep the application API unchanged. |
| Skill references | Coordinator and Chrome DevTools instructions describe optional servers. The context guide also mentions GitHub, PostgreSQL and filesystem access as examples. Correct the browser package reference. Keep hosted services, browser access, telemetry and transcript uploads out of default configuration. |

## Skill decisions

The [toolkit snapshot](https://github.com/jankneumann/agentic-coding-tools/tree/3891e973dc79e0a20336ff4688ad0d90e236c033/skills)
supplies the runtime, helper libraries and selected schema assets. The
[manifest](../.agents/skills/install-manifest.json) records the source and
dependencies. The installed OpenSpec CLI generated the commands at 1.7.0.
The inventory below uses the first and last non-merge commits touching each
skill directory across clients, including supporting files. Dates use Git
committer time in 2026 (MM-DD and short SHA). A single entry means both endpoints were the same.

### Keep for change delivery

The feature lifecycle, independent review and GitHub merge workflows share these helpers.

| Skill | First change | Last change |
|---|---|---|
| [`explore-feature`](../.agents/skills/explore-feature/SKILL.md) | 02-21 a4e78727 | 09-06 627f82fa |
| [`plan-feature`](../.agents/skills/plan-feature/SKILL.md) | 02-21 a4e78727 | 09-06 627f82fa |
| [`iterate-on-plan`](../.agents/skills/iterate-on-plan/SKILL.md) | 02-21 a4e78727 | 09-06 627f82fa |
| [`implement-feature`](../.agents/skills/implement-feature/SKILL.md) | 02-21 a4e78727 | 09-06 627f82fa |
| [`iterate-on-implementation`](../.agents/skills/iterate-on-implementation/SKILL.md) | 02-21 a4e78727 | 09-06 627f82fa |
| [`validate-feature`](../.agents/skills/validate-feature/SKILL.md) | 02-21 a4e78727 | 09-06 627f82fa |
| [`cleanup-feature`](../.agents/skills/cleanup-feature/SKILL.md) | 02-21 a4e78727 | 09-06 627f82fa |
| [`quick-task`](../.agents/skills/quick-task/SKILL.md) | 04-02 533bfb8a | 08-18 c961739e |
| [`merge-pull-requests`](../.agents/skills/merge-pull-requests/SKILL.md) | 02-21 a4e78727 | 09-26 d86fb2d8 |
| [`worktree`](../.agents/skills/worktree/SKILL.md) | 03-28 055a101c | 09-06 627f82fa |
| [`parallel-review-plan`](../.agents/skills/parallel-review-plan/SKILL.md) | 03-21 2202d6ea | 09-06 627f82fa |
| [`parallel-review-implementation`](../.agents/skills/parallel-review-implementation/SKILL.md) | 03-21 2202d6ea | 09-06 627f82fa |
| [`parallel-infrastructure`](../.agents/skills/parallel-infrastructure/SKILL.md) | 03-28 055a101c | 09-06 627f82fa |
| [`review-artifacts`](../.agents/skills/review-artifacts/SKILL.md) | 07-22 ba83eb38 | 08-18 c961739e |
| [`update-specs`](../.agents/skills/update-specs/SKILL.md) | 02-21 a4e78727 | 07-22 ba83eb38 |
| [`prioritize-proposals`](../.agents/skills/prioritize-proposals/SKILL.md) | 02-21 a4e78727 | 08-18 c961739e |

### Keep for roadmap work

Roadmap planning and implementation use the runtime, worktree and validation scripts. Use automation only when requested.

| Skill | First change | Last change |
|---|---|---|
| [`plan-roadmap`](../.agents/skills/plan-roadmap/SKILL.md) | 04-14 5866a6a4 | 09-06 627f82fa |
| [`refine-roadmap`](../.agents/skills/refine-roadmap/SKILL.md) | 09-06 627f82fa | — |
| [`archive-roadmap`](../.agents/skills/archive-roadmap/SKILL.md) | 05-16 6c2b70c7 | 08-18 c961739e |
| [`roadmap-runtime`](../.agents/skills/roadmap-runtime/SKILL.md) | 04-14 5866a6a4 | 09-06 627f82fa |
| [`autopilot`](../.agents/skills/autopilot/SKILL.md) | 04-10 e686d9ee | 09-06 627f82fa |
| [`autopilot-roadmap`](../.agents/skills/autopilot-roadmap/SKILL.md) | 04-14 5866a6a4 | 09-06 627f82fa |
| [`expedite`](../.agents/skills/expedite/SKILL.md) | 05-16 6c2b70c7 | 09-06 627f82fa |
| [`supervise`](../.agents/skills/supervise/SKILL.md) | 09-06 627f82fa | — |
| [`vision`](../.agents/skills/vision/SKILL.md) | 09-06 627f82fa | — |
| [`prototype-feature`](../.agents/skills/prototype-feature/SKILL.md) | 05-16 6c2b70c7 | 07-22 ba83eb38 |

### Keep for context and validation

The Make targets, CLI evaluation suite, UI tests and skill dependencies use these tools.

| Skill | First change | Last change |
|---|---|---|
| [`project-context-refresh`](../.agents/skills/project-context-refresh/SKILL.md) | 08-18 c961739e | 09-06 627f82fa |
| [`project-context-runtime`](../.agents/skills/project-context-runtime/SKILL.md) | 08-18 c961739e | — |
| [`refresh-architecture`](../.agents/skills/refresh-architecture/SKILL.md) | 02-21 a4e78727 | 09-06 627f82fa |
| [`codebase-atlas`](../.agents/skills/codebase-atlas/SKILL.md) | 09-06 627f82fa | — |
| [`validate-packages`](../.agents/skills/validate-packages/SKILL.md) | 03-28 055a101c | 09-06 627f82fa |
| [`validate-flows`](../.agents/skills/validate-flows/SKILL.md) | 03-28 055a101c | 09-06 627f82fa |
| [`gen-eval`](../.agents/skills/gen-eval/SKILL.md) | 04-02 533bfb8a | 07-22 ba83eb38 |
| [`gen-eval-scenario`](../.agents/skills/gen-eval-scenario/SKILL.md) | 04-10 e686d9ee | 07-22 ba83eb38 |
| [`playwright-validator`](../.agents/skills/playwright-validator/SKILL.md) | 05-16 6c2b70c7 | 08-18 c961739e |
| [`browser-testing-with-devtools`](../.agents/skills/browser-testing-with-devtools/SKILL.md) | 05-16 6c2b70c7 | — |

### Keep for targeted engineering work

These guides cover supported parts of the Python, SQL, web and API stack. Load the relevant one for the task.

| Skill | First change | Last change |
|---|---|---|
| [`agent-ergonomics`](../.agents/skills/agent-ergonomics/SKILL.md) | 09-06 627f82fa | — |
| [`api-and-interface-design`](../.agents/skills/api-and-interface-design/SKILL.md) | 05-16 6c2b70c7 | — |
| [`bug-scrub`](../.agents/skills/bug-scrub/SKILL.md) | 02-21 9ee36f67 | 09-06 627f82fa |
| [`changelog-version`](../.agents/skills/changelog-version/SKILL.md) | 04-02 533bfb8a | 08-18 c961739e |
| [`context-engineering`](../.agents/skills/context-engineering/SKILL.md) | 05-16 6c2b70c7 | 08-18 c961739e |
| [`debugging-and-error-recovery`](../.agents/skills/debugging-and-error-recovery/SKILL.md) | 05-16 6c2b70c7 | 08-18 c961739e |
| [`deprecation-and-migration`](../.agents/skills/deprecation-and-migration/SKILL.md) | 05-16 6c2b70c7 | — |
| [`documentation-and-adrs`](../.agents/skills/documentation-and-adrs/SKILL.md) | 05-16 6c2b70c7 | 07-22 ba83eb38 |
| [`fix-scrub`](../.agents/skills/fix-scrub/SKILL.md) | 02-21 9ee36f67 | 08-18 c961739e |
| [`frontend-ui-engineering`](../.agents/skills/frontend-ui-engineering/SKILL.md) | 05-16 6c2b70c7 | — |
| [`performance-optimization`](../.agents/skills/performance-optimization/SKILL.md) | 05-16 6c2b70c7 | — |
| [`security-review`](../.agents/skills/security-review/SKILL.md) | 02-21 a4e78727 | 09-06 627f82fa |
| [`simplify`](../.agents/skills/simplify/SKILL.md) | 05-16 6c2b70c7 | 08-18 c961739e |
| [`source-driven-development`](../.agents/skills/source-driven-development/SKILL.md) | 05-16 6c2b70c7 | — |
| [`tech-debt-analysis`](../.agents/skills/tech-debt-analysis/SKILL.md) | 04-10 e686d9ee | 09-06 627f82fa |
| [`test-driven-development`](../.agents/skills/test-driven-development/SKILL.md) | 05-16 6c2b70c7 | — |

### Keep as optional integrations

These support existing storage, secret, observability, document and vault paths. The skills do not register services.

| Skill | First change | Last change |
|---|---|---|
| [`bao-vault`](../.agents/skills/bao-vault/SKILL.md) | 03-28 055a101c | 09-06 627f82fa |
| [`langfuse`](../.agents/skills/langfuse/SKILL.md) | 05-16 6c2b70c7 | 08-18 c961739e |
| [`neon-postgres`](../.agents/skills/neon-postgres/SKILL.md) | 03-04 17142a38 | 03-31 8aa5bb03 |
| [`supabase-postgres-best-practices`](../.agents/skills/supabase-postgres-best-practices/SKILL.md) | 03-21 2202d6ea | 08-18 c961739e |
| [`defuddle`](../.agents/skills/defuddle/SKILL.md) | 07-22 ba83eb38 | — |
| [`json-canvas`](../.agents/skills/json-canvas/SKILL.md) | 07-22 ba83eb38 | — |
| [`obsidian-bases`](../.agents/skills/obsidian-bases/SKILL.md) | 07-22 ba83eb38 | — |
| [`obsidian-cli`](../.agents/skills/obsidian-cli/SKILL.md) | 07-22 ba83eb38 | — |
| [`obsidian-markdown`](../.agents/skills/obsidian-markdown/SKILL.md) | 07-22 ba83eb38 | — |

### Keep for explicit or dependent use

Workflow scripts reference the bridge and status renderer. Metrics, transcript analysis, vendor status and memory need separate inputs or services.

| Skill | First change | Last change |
|---|---|---|
| [`agent-metrics`](../.agents/skills/agent-metrics/SKILL.md) | 07-22 ba83eb38 | — |
| [`collect-transcripts`](../.agents/skills/collect-transcripts/SKILL.md) | 07-22 ba83eb38 | 08-18 c961739e |
| [`coordination-bridge`](../.agents/skills/coordination-bridge/SKILL.md) | 03-28 055a101c | 09-06 627f82fa |
| [`coordinator-task-status-renderer`](../.agents/skills/coordinator-task-status-renderer/SKILL.md) | 05-16 6c2b70c7 | 09-06 627f82fa |
| [`improve-harness`](../.agents/skills/improve-harness/SKILL.md) | 07-22 ba83eb38 | 08-18 c961739e |
| [`session-log`](../.agents/skills/session-log/SKILL.md) | 03-28 055a101c | 09-06 627f82fa |
| [`vendor-status`](../.agents/skills/vendor-status/SKILL.md) | 04-02 533bfb8a | 07-22 ba83eb38 |

### Refresh the existing OpenSpec workflows

Retain the original command set alongside the new workflows.

| Skill | First change | Last change |
|---|---|---|
| [`openspec-apply-change`](../.agents/skills/openspec-apply-change/SKILL.md) | 02-20 6071e2af | 02-23 15ad84ad |
| [`openspec-archive-change`](../.agents/skills/openspec-archive-change/SKILL.md) | 02-20 6071e2af | 02-23 15ad84ad |
| [`openspec-bulk-archive-change`](../.agents/skills/openspec-bulk-archive-change/SKILL.md) | 02-20 6071e2af | 02-23 15ad84ad |
| [`openspec-continue-change`](../.agents/skills/openspec-continue-change/SKILL.md) | 02-20 6071e2af | 02-23 15ad84ad |
| [`openspec-explore`](../.agents/skills/openspec-explore/SKILL.md) | 02-20 6071e2af | 02-23 15ad84ad |
| [`openspec-ff-change`](../.agents/skills/openspec-ff-change/SKILL.md) | 02-20 6071e2af | 02-23 15ad84ad |
| [`openspec-new-change`](../.agents/skills/openspec-new-change/SKILL.md) | 02-20 6071e2af | 02-23 15ad84ad |
| [`openspec-onboard`](../.agents/skills/openspec-onboard/SKILL.md) | 02-20 6071e2af | 02-23 15ad84ad |
| [`openspec-sync-specs`](../.agents/skills/openspec-sync-specs/SKILL.md) | 02-20 6071e2af | 02-23 15ad84ad |
| [`openspec-verify-change`](../.agents/skills/openspec-verify-change/SKILL.md) | 02-20 6071e2af | 02-23 15ad84ad |

### Rewrite for ACA

Use the production runbook and actual project startup script instead of historical provider and toolkit installation instructions.

| Skill | First change | Last change |
|---|---|---|
| [`aca-deployment`](../skills/aca-deployment/SKILL.md) | 02-23 15ad84ad | 03-04 17142a38 |
| [`session-bootstrap`](../.agents/skills/session-bootstrap/SKILL.md) | 04-12 0851f326 | 09-06 627f82fa |

### Retire duplicate entry points

Use the matching unprefixed lifecycle skill. The parallel review and infrastructure skills remain available.

| Skill | First change | Last change |
|---|---|---|
| `linear-cleanup-feature` | 03-21 2202d6ea | 03-28 055a101c |
| `linear-explore-feature` | 03-21 2202d6ea | 03-28 055a101c |
| `linear-implement-feature` | 03-21 2202d6ea | 03-28 055a101c |
| `linear-iterate-on-implementation` | 03-21 2202d6ea | 03-28 055a101c |
| `linear-iterate-on-plan` | 03-21 2202d6ea | 03-28 055a101c |
| `linear-plan-feature` | 03-21 2202d6ea | 03-28 055a101c |
| `linear-validate-feature` | 03-21 2202d6ea | 03-28 055a101c |
| `parallel-cleanup-feature` | 03-21 2202d6ea | 03-28 055a101c |
| `parallel-explore-feature` | 03-21 2202d6ea | 03-28 055a101c |
| `parallel-implement-feature` | 03-21 2202d6ea | 03-28 055a101c |
| `parallel-plan-feature` | 03-21 2202d6ea | 03-28 055a101c |
| `parallel-validate-feature` | 03-21 2202d6ea | 03-28 055a101c |

### Retire from this checkout

Use GitHub Issues and worktree for the former Beads or coordinator workflow. Manage coordinator installation in its own repository. Railway has no production target. Use local PostgreSQL or Neon branching instead of provisioning a throwaway account.

| Skill | First change | Last change |
|---|---|---|
| `openspec-beads-worktree` | 02-21 a4e78727 | 05-16 6c2b70c7 |
| `setup-coordinator` | 03-21 2202d6ea | 09-06 627f82fa |
| `use-railway` | 03-04 17142a38 | 08-18 c961739e |
| `claimable-postgres` | 03-04 17142a38 | 05-16 6c2b70c7 |

### Already retired

This April removal remains in effect. The current automation entry point is autopilot.

| Skill | First change | Last change |
|---|---|---|
| `auto-dev-loop` | 03-28 055a101c | 04-10 e686d9ee |

### Add with this refresh

The toolkit adds decision review and evidence tracking. OpenSpec adds proposal creation and change updates.

| Skill | First change | Last change |
|---|---|---|
| [`audit-choices`](../.agents/skills/audit-choices/SKILL.md) | This PR | — |
| [`evidence-ledger`](../.agents/skills/evidence-ledger/SKILL.md) | This PR | — |
| [`openspec-propose`](../.agents/skills/openspec-propose/SKILL.md) | This PR | — |
| [`openspec-update-change`](../.agents/skills/openspec-update-change/SKILL.md) | This PR | — |
