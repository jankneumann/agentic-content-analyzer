# Track topics over time

> Parent roadmap: `story-briefing`
> Change ID: `track-topics-over-time`
> Effort: L
> Priority: 2

## Summary

Attach stories to the existing lasting topics, store daily counts, and derive topic states from configured thresholds. Replaces the unused kb_pipeline_enabled setting with a working pipeline step.

## Dependencies

- `ri-03`
- `ri-05`

## Acceptance Outcomes

- Each topic has a daily series of story and independent source counts.
- A topic's state follows documented thresholds, and is withheld when there is too little history.
- A topic with a new name but the same meaning joins the existing topic instead of starting another.

## Rationale

Makes new and growing topics measurable instead of a model's opinion.
