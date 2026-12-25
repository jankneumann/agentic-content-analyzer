# Add end-to-end briefing evals

> Parent roadmap: `story-briefing`
> Change ID: `add-end-to-end-briefing-evals`
> Effort: M
> Priority: 2

## Summary

Add gen-eval scenarios for grounding, grouping, failure isolation and agreement between API, CLI and MCP, with results in Langfuse.

## Dependencies

- `ri-04`
- `ri-08`

## Acceptance Outcomes

- A scenario fails when the briefing contains a claim its cited items do not support.
- A scenario proves that one failing source or story does not remove the others.
- Results are visible in Langfuse next to the traces of the run.

## Rationale

Checks behavior as the reader experiences it, and gives later generative work a safety net.
