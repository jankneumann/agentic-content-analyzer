# Optional Langfuse MCP access

ACA uses Langfuse for telemetry. A prompt-management MCP connection is optional.
Confirm which project and endpoint the user intends to use. Keep ACA and
coordinator credentials separate. Never send self-hosted credentials to a
cloud endpoint. See the project's `docs/OPENBAO.md` and `docs/TAILNET.md`.

For a server that supports Basic auth, supply the full Authorization header
in the client environment, including the Basic prefix. With both API keys
provided by the selected project's secret manager, run in a private shell
with tracing off.

```bash
: "${LANGFUSE_PUBLIC_KEY:?missing}" "${LANGFUSE_SECRET_KEY:?missing}"
export LANGFUSE_AUTHORIZATION="Basic $(printf '%s:%s' "$LANGFUSE_PUBLIC_KEY" "$LANGFUSE_SECRET_KEY" | base64 | tr -d '\n')"
```

For [Claude Code](https://code.claude.com/docs/en/mcp), merge just the
`langfuse` entry from `.mcp/mcp.json` in this skill into the project's ignored
`.mcp.json`. For [Codex](https://developers.openai.com/codex/mcp/), add a
table to the trusted project's ignored `.codex/config.toml`. Set the host
to the actual Langfuse origin in either example before enabling it.

```toml
[mcp_servers.langfuse]
url = "https://langfuse.example.invalid/api/public/mcp"
env_http_headers = { Authorization = "LANGFUSE_AUTHORIZATION" }
```

Restart the client from that environment. Confirm the intended endpoint and
check available tools with a read-only prompt listing before attempting writes.
Remove only the added entry to disconnect. Keep resolved headers out of files,
chat and logs. Session tracing is independent and requires separate consent.
