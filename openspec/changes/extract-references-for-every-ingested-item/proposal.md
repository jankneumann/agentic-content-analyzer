# Extract references for every ingested item

> Parent roadmap: `story-briefing`
> Change ID: `extract-references-for-every-ingested-item`
> Effort: M
> Priority: 1

## Summary

Call the existing reference hook from ingestion, unwrap tracking links before matching, resolve links to stored items, and backfill recent items.

## Dependencies

- None

## Acceptance Outcomes

- Items ingested by the daily pipeline have their references stored, whichever source they came from.
- Two items that link to the same article through different tracking links resolve to the same target.
- A failed extraction does not fail the item or the day.

## Rationale

Shared links are the strongest evidence that items cover the same story and of who repeats whom. The spec already requires the hook, but nothing calls it.
