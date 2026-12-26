# Extract slides from marked talks

> Parent roadmap: `story-briefing`
> Change ID: `extract-slides-from-marked-talks`
> Effort: L
> Priority: 5

## Summary

Let the reader mark a talk for slide extraction, first by adding it to a dedicated YouTube playlist. For marked talks only, produce a detailed summary with an entry per slide, and keep the slide images. Narrow the video down to candidate frames with cheap scene detection, then let a local vision model choose the frames to keep.

## Dependencies

- `ri-12`

## Acceptance Outcomes

- A talk added to the slides playlist gets slide extraction, and other videos do not.
- Each slide entry has its timestamp, title, text and a description of its charts or diagrams.
- Repeated slides and shots of the speaker are left out of the kept frames, judged against labelled talks.
- When the video cannot be downloaded, the talk still gets its detailed summary, and the missing images are reported.

## Rationale

High-value talks carry much of their content on slides, which the transcript misses. Doing this for every video would cost time and downloads for little gain.
