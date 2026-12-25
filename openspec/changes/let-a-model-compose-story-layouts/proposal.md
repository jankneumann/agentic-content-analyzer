# Let a model compose story layouts

> Parent roadmap: `story-briefing`
> Change ID: `let-a-model-compose-story-layouts`
> Effort: L
> Priority: 4

## Summary

Have a model choose and arrange catalog components per story as a validated layout description, with the fixed layout as fallback.

## Dependencies

- `ri-14`
- `ri-15`

## Acceptance Outcomes

- Different kinds of stories get suitably different layouts, judged against labelled examples.
- An invalid or slow layout falls back to the fixed one.
- The reader can switch to the fixed layout at any time.

## Rationale

Fits the display to the story, which is the core of the generative UI idea, without giving up trust in the content.
