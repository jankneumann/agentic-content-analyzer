# Define the display component catalog

> Parent roadmap: `story-briefing`
> Change ID: `define-the-display-component-catalog`
> Effort: M
> Priority: 3

## Summary

Extract the deep dive's parts into typed components that refer to stored data by ID, with validation and plain fallbacks.

## Dependencies

- `ri-12`

## Acceptance Outcomes

- The deep dive is rendered from catalog components.
- Invalid component data is rejected and shows a plain fallback, not a broken page.
- Numbers and quotes are looked up from stored data and cannot be typed in by a model.

## Rationale

A model can only arrange safe, tested parts. Using them in the fixed pages first proves they work.
