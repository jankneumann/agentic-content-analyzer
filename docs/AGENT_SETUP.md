# Coding agents and MCP

For a normal change, start with [AGENTS.md](../AGENTS.md) and the
[development environment](SETUP.md#local-development-recommended).
The checked-in skills work without a network install. The ACA server is
optional. [ACA application agents](ACA-AGENTS.md) are a separate feature.

## Choose a workflow

| Need | Entry point |
|---|---|
| Small fix | Run focused tests. Use `quick-task` for a short task plan. |
| Explore or plan a change | `openspec list`, then `openspec-explore`, `openspec-propose` or `plan-feature` |
| Implement an existing proposal | `openspec-apply-change` or `implement-feature`, then `validate-feature` |
| Plan several dependent changes | `plan-roadmap` and `refine-roadmap` |
| Diagnose production | `aca-deployment` and the [GX-10 runbook](runbooks/gx10-update.md) |
| Review the setup or recover an old command | [December 2026 inventory and replacements](AGENT_SETUP_AUDIT.md) |

The [catalog](../.agents/skills/install-manifest.json) lists dependencies and
smoke checks. [Codex](https://developers.openai.com/codex/skills/) and
[Gemini CLI](https://geminicli.com/docs/cli/skills/) use `.agents/skills/`.
[Claude Code](https://code.claude.com/docs/en/skills) follows relative links
under `.claude/skills/`. Use a checkout with Git symlink support. The
[deployment skill](../skills/aca-deployment/SKILL.md) is maintained in
`skills/aca-deployment/`. The other skills live in the shared directory.

Claude and Gemini retain their native `opsx` commands. The cloud
[SessionStart hook](https://code.claude.com/docs/en/hooks) runs
[bootstrap-cloud.sh](../scripts/bootstrap-cloud.sh) when
`CLAUDE_CODE_REMOTE=true`. Local sessions skip installation. Cloud environments
need a private writable `ACA_BOOTSTRAP_AUDIT_DIR` (default
`/srv/aca/bootstrap-audit`), including for `--check`.

## Connect a client to ACA

From the checkout root, install the locked environment and select a client.

```bash
uv sync --frozen --extra dev
source .venv/bin/activate
make mcp-install-claude     # Claude Code only
make mcp-install-codex      # Codex only
# Or run make mcp-install for both
```

| Scope | Config | How to verify |
|---|---|---|
| [Claude Code project](https://code.claude.com/docs/en/mcp) | `.mcp.json` | Restart, review the approval prompt, run `claude mcp get newsletter-aggregator` |
| [Trusted Codex project](https://developers.openai.com/codex/mcp/) | `.codex/config.toml` | Restart, run `codex mcp get newsletter-aggregator`, then check `/mcp` |
| Claude Desktop on macOS | `~/Library/Application Support/Claude/claude_desktop_config.json` | Explicit user-wide `make mcp-install-claude-desktop`, then restart |
| Codex user-wide | `~/.codex/config.toml` | Explicit `make mcp-install-codex-desktop`, then restart |

Project configs are ignored by Git and point to this checkout's absolute
`.venv/bin/aca-mcp` path. Each worktree needs its own environment and
registration. Use one scope per client. `make mcp-install-desktop` selects
both user-wide targets. Prefer the project targets on shared machines.

The [installer](../scripts/configure_mcp.py) checks all selected configs
before writing. It refuses a conflicting entry, a linked config file or a
customized TOML block on removal. Inspect the existing entry locally if it
reports a conflict. Run `make mcp-uninstall` before moving a checkout, or
`make mcp-uninstall-desktop` for both user-wide targets. For one desktop
client replace `install` with `uninstall` in its target name. Uninstall
leaves unrelated settings in place. Remove old user-wide entries from the
checkout that created them. Never copy private settings into Git.

### Verify the target before using tools

The client starts ACA over stdio. Independently,
[runtime.py](../src/mcp_tools/runtime.py) selects how the tools reach ACA.

- With both `ACA_API_BASE_URL` and `ACA_ADMIN_KEY` set in the **server process**,
  tools use the configured HTTP API. For a remote API, also set
  `ACA_MCP_STRICT_HTTP=1` or pass `--strict-http` to fail at startup if either
  value is missing. Use the client's environment forwarding mechanism and
  an approved secret source. Check what the child process receives.
- Without the pair, the default is in-process access to the configured
  application stores. A partial pair emits a warning and still selects
  in-process access unless strict mode is enabled. An HTTP request failure
  never triggers a local retry.
- Use `get_capabilities` for read-only discovery. Compare `supported_tools`
  with the [registration manifest](../src/mcp_tools/toolsets.py).
  Workflow submissions return operation handles. Use `get_operation_status`
  or `wait_for_operation` to observe them. A worker must process the queue.

For external transports and host exposure, consult [Tailnet](TAILNET.md)
and [API consumers](API_CONSUMERS.md). The project installer creates no
network listener. Graphiti uses its Python library and graph driver directly.

## Optional integrations

| Integration | Use when | Without it |
|---|---|---|
| GitHub | Fetch issues and PRs with a connected client | Use authenticated `gh` |
| PostgreSQL or filesystem | A specific environment provides scoped access | Use project database tools and the working tree |
| Context7 | Already available for version-specific library docs | Consult the project's official documentation |
| Chrome DevTools MCP | Interactive browser diagnosis with a test profile | Use [Playwright](TESTING.md#e2e-testing-playwright) |
| Neon MCP | Managing an opted-in development branch | Use the [Neon CLI workflow](SETUP.md#neon-serverless-postgresql-bring-your-own) |
| Langfuse MCP | Managing prompts for an explicitly chosen project | Use the [Langfuse skill](../.agents/skills/langfuse/SKILL.md) and [optional setup](../.agents/skills/langfuse/references/mcp-setup.md) |
| Coordinator MCP or HTTP | A separately provisioned coordination service is available | Use GitHub Issues, Git worktrees and standalone workflows |
| Railway MCP | Legacy provider maintenance in a separate environment | ACA production runs on GX-10 |

The Neon and Langfuse templates inside skills are examples. None of these
services is registered by `make mcp-install`. Keep transcript collection,
export and tracing off unless the user authorizes them for the intended
destination.

## Verification

Run from the root with the virtual environment active.

```bash
python .agents/skills/shared/validate_install_manifest.py --skills-root .agents/skills
python -m pytest --no-cov tests/scripts/test_agent_setup.py tests/test_convergence_git_context.py \
  tests/scripts/test_configure_mcp.py tests/scripts/test_bootstrap_cloud_clean_host.py \
  tests/mcp tests/mcp_tools tests/unit/test_mcp_reference_tools.py
openspec validate --strict --all
git diff --check
```

## Refresh the bundle

The manifest records the upstream commit. ACA curates that snapshot and
keeps local changes. For a refresh, check out the desired
[toolkit revision](https://github.com/jankneumann/agentic-coding-tools)
separately. Stage its output in a temporary directory to review the diff.

```bash
stage=$(mktemp -d)
bash "$TOOLKIT/skills/install.sh" --target "$stage" --agents agents --mode rsync \
  --deps none --python-tools none --openspec-cli none --openspec-assets sync
diff -qr -x __pycache__ .agents/skills "$stage/.agents/skills"
```

Set `TOOLKIT` to that checkout first. Review changed scripts, licenses,
dependencies and linked assets. Preserve the [local decisions](AGENT_SETUP_AUDIT.md),
especially rebase defaults, convergence staging, credential handling and
cloud bootstrap. Keep toolkit tests upstream. Update the manifest and
relative Claude links with the selected skills. Sync each retained skill's
`install_assets/openspec/` into `openspec/`, preserving existing schemas.

For an [OpenSpec](https://github.com/Fission-AI/OpenSpec) refresh, generate the
custom workflow set in a scratch project. Use the 12 filenames in
`.claude/commands/opsx/` as workflow IDs. Copy the generated skills once to
`.agents/skills/` and update both client command directories. Run the checks
above before committing.
