# Working on Agentic Content Analyzer

Start with `git status --short --branch`. Work on a focused branch, preserve
unrelated changes and check the relevant guide before significant edits.
[CLAUDE.md](CLAUDE.md) has the command reference and the wider documentation index.

## Where to start

| Task | Read first |
|---|---|
| Install or configure a checkout | [Setup](docs/SETUP.md), [profiles](docs/PROFILES.md) and [file storage](docs/SETUP.md#file-storage-variables-optional) |
| Develop a feature | [Architecture](docs/ARCHITECTURE.md), [development](docs/DEVELOPMENT.md) and the relevant [OpenSpec specs](openspec/specs/) |
| Change ingestion or workflows | [Canonical workflow boundary](docs/ARCHITECTURE.md#canonical-workflow-boundary), [source matrix](docs/TESTING.md#canonical-source-workflow-matrix) and [API consumers](docs/API_CONSUMERS.md) |
| Change markdown or refactor models | [Markdown pipeline](docs/MARKDOWN_PIPELINE_DESIGN.md) and [case studies](docs/CASE_STUDIES.md) |
| Write tests or debug failures | [Testing](docs/TESTING.md) and [gotchas](docs/GOTCHAS.md) |
| Maintain coding skills or MCP clients | [Agent setup](docs/AGENT_SETUP.md) and [skill manifest](.agents/skills/install-manifest.json) |
| Work on ACA's analysis agents | [Application agents](docs/ACA-AGENTS.md) |
| Check production | [GX-10 handoff](docs/GX10_HANDOFF.md), [update runbook](docs/runbooks/gx10-update.md) and [OpenBao](docs/OPENBAO.md) |

## Repository conventions

- Use Python 3.12+ and the project `.venv`. For a new checkout run
  `uv sync --frozen --extra dev`. Keep local credentials and generated client
  settings out of commits and logs.
- For workflow changes, keep CLI, HTTP, MCP and web contracts aligned.
  Submit durable jobs through `OperationService` or the canonical API.
  Register ingestion sources in `src/ingestion/registry.py` and update fixtures.
- Use GitHub Issues for follow-up work. Skills that mention a coordinator can
  run standalone where supported. ACA has no mandatory coordinator, Linear,
  Beads or documentation MCP dependency.
- For an OpenSpec change, inspect `openspec list` and the relevant proposal,
  specs and tasks. Keep `openspec/schemas/` tracked as the stable local schema
  and template reference. When archiving changes, run `make decisions` and
  include the updated index in the archive commit.
- GX-10 is the only production target. Production changes require an explicit
  deployment request. The Railway profiles are historical.

## Finish a change

1. Run focused tests and the applicable lint and build checks. Use `make lint-ci`
   for Python, `openspec validate --strict --all` for specs and
   [the setup checks](docs/AGENT_SETUP.md#verification) for agent tooling.
2. File GitHub issues for remaining work. Update or close related issues.
3. Review `git diff --cached` and commit only the intended changes. Keep
   `.git-context/` untracked. Preserve the commit sequence by default.
4. Fetch and rebase on the intended upstream. For a new branch, run
   `git fetch --prune origin`, `git rebase origin/main`, then
   `git push -u origin HEAD`. For an existing tracking branch, use
   `git pull --rebase` and `git push`. Resolve failures and retry.
5. Verify the push succeeded and `git status --short --branch` shows the
   branch in sync with its upstream. Remove only temporary state created
   for this task. Preserve other worktrees and stashes.
6. Hand off the branch or PR, checks run and any remaining issues. A change
   is complete once it is committed, pushed and verified.
