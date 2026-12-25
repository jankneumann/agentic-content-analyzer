# Serve the briefing through API, CLI and MCP

> Parent roadmap: `story-briefing`
> Change ID: `serve-the-briefing-through-api-cli-and-mcp`
> Effort: M
> Priority: 2

## Summary

Assemble the day's stories, topic changes, connections and omissions as structured data behind the API, with thin CLI and MCP clients.

## Dependencies

- `ri-06`
- `ri-07`

## Acceptance Outcomes

- API, CLI and MCP return the same briefing for the same day.
- Every claim refers to the items it came from.
- The briefing states how many items and stories were left out, and they can be listed.

## Rationale

One contract keeps the three interfaces aligned and lets the page and evals share the same data.
