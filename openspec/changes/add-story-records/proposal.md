# Add story records

> Parent roadmap: `story-briefing`
> Change ID: `add-story-records`
> Effort: M
> Priority: 1

## Summary

Add stories, story membership with role, evidence and confidence, links between stories, and merge redirects, with a migration and read-only API.

## Dependencies

- None

## Acceptance Outcomes

- A story keeps its ID when later items join it, and a merged story's old ID leads to the new one.
- Every membership and role stores its evidence, method and confidence.
- An item that covers several announcements, such as a news roundup, can belong to several stories.

## Rationale

Themes live as JSON inside one analysis, so nothing can be followed from day to day. Stable story IDs are the base for every later item.
