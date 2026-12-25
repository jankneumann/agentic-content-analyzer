# Write stories to the knowledge graph

> Parent roadmap: `story-briefing`
> Change ID: `write-stories-to-the-knowledge-graph`
> Effort: M
> Priority: 3

## Summary

Write new and changed stories to the graph as a retried pipeline step, with a backfill, and read back connected entities and changed facts.

## Dependencies

- `ri-03`
- `ri-05`

## Acceptance Outcomes

- Each new or changed story reaches the graph once, linked to its story ID.
- A story can list connected entities and changed facts with their dates and sources.
- When the graph is unavailable, the briefing is still produced and the write is retried later.

## Rationale

The daily pipeline reads history from the graph but does not fill it. Stories are a smaller and cleaner input than every item.
