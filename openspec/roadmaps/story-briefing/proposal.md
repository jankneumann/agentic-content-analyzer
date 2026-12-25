# Story Briefing: From Hundreds of Items to a Handful of Connected Stories

## Motivation

ACA ingests newsletters, X posts, blogs, Substack posts, podcasts, papers and
YouTube videos, summarizes each item, and writes a daily digest. Summaries make
each item shorter, but they do not reduce the number of items. The reader still
cannot tell which of several hundred summaries report the same announcement,
which one is the original, which add something, and which only repeat it.

The reader wants to answer four questions in about ten minutes a day: What is
new? What is growing? Where should I read about it? How does it connect to what
I already follow? From there they want to go deeper into the sources without
losing sight of those connections.

Most of the needed parts exist, but they are not connected:

- **Themes** are extracted for each digest, but stored as JSON inside one
  analysis. The same theme on two days is two unrelated records, and its trend is
  the model's judgement instead of a count.
- **Topics** (`topics`, `KnowledgeBaseService`) are lasting records with history
  and merging, but the daily pipeline never compiles them. The setting for it
  (`kb_pipeline_enabled`) is specified and defined, but no code reads it.
- **The knowledge graph** receives article summaries only through a CLI command
  and an API endpoint, so the daily pipeline reads history from a graph it does
  not fill with new articles.
- **References** between items (`content_references`) can be extracted, but the
  ingestion hook that the `content-references` spec requires has no caller. X bookmarks are the exception.
- **The web app** has a theme table, network graph and timeline, but no path from
  a theme to its best sources.

Success means the reader opens one page, sees the five to seven stories that
matter, knows which source to read for each, sees how they connect to topics they
follow, and trusts the page enough to skip the rest.

### Terms

| Term | Meaning |
|---|---|
| Item | One ingested piece of content (`contents` row) |
| Story | One announcement, event or argument, covered by one or more items over a few days |
| Topic | A lasting subject, such as "agent memory", that many stories belong to |
| Role | What an item contributes to a story: `original`, `adds` or `repeats` |
| Independent source | A publisher that did its own reporting or analysis, instead of repeating another item |

## Capabilities

### Capability: Reference extraction for every item

Links and citations are the strongest evidence of who is repeating whom. Run the
existing reference extraction for every ingested item, resolve links to items we
already have, and backfill recent items. Links are normalized first: newsletters
wrap them in tracking redirects that hide the shared destination.

**Acceptance Outcomes:**
- Items ingested by the daily pipeline have their references stored, whichever source they came from.
- Two items that link to the same article through different tracking links resolve to the same target.
- A failed extraction does not fail the item or the day.

### Capability: Story records

Add lasting records for stories, the items in them, each item's role with the
evidence for it, and links between related stories. A story can continue over
several days, and its ID does not change when it is updated or merged.

**Acceptance Outcomes:**
- A story keeps its ID when later items join it, and a merged story's old ID leads to the new one.
- Every membership and role stores its evidence, method and confidence.
- An item that covers several announcements, such as a news roundup, can belong to several stories.

### Capability: Story grouping

Group new items into stories. Cheap signals propose candidates: search vectors,
shared links, shared names and closeness in time. A model decides only the
unclear cases. Roundup newsletters are split into the announcements they cover.

**Acceptance Outcomes:**
- Running the same day again gives the same stories and creates no duplicates.
- A new item about an existing story joins it instead of starting another.
- An item that cannot be grouped becomes its own story and is never dropped.

### Capability: Grouping quality measurement

Let the reader mark groupings and roles as right or wrong for a sample of days,
and score each version of the pipeline against those labels. Scores and model
calls are recorded in Langfuse, so quality, cost and speed can be compared across
models and prompts. The December 2026 catch-up days are the first data set.

**Acceptance Outcomes:**
- The reader can review one day's groupings in under 15 minutes.
- A command reports wrongly merged stories, wrongly split stories and role accuracy for a labelled day.
- Two pipeline versions can be compared side by side in Langfuse.

### Capability: Source roles and best source

Decide for each item whether it is the original, adds something, or repeats.
Links, publication time and new facts provide the evidence. Pick the best source
to read, which may be a clear analysis instead of the original press release.

**Acceptance Outcomes:**
- Every `adds` role names what the item adds, with a passage from it.
- Every story names one best source and says why.
- When no original was ingested, the story says so and links to the likely original if one was cited.

### Capability: Story ranking and source scorecard

Rank stories by independent sources, novelty and relevance to the reader's
topics. Twenty newsletters repeating one press release count as one source, with
the repeats shown separately. Over time, score how often each source is first,
original or useful.

**Acceptance Outcomes:**
- Repeating items raise the shown repeat count but not the independent source count.
- Each story's rank can be explained by its stored components.
- A source report shows, per source, how often it was original, added something or repeated.

### Capability: Topics over time

Attach stories to lasting topics and measure how each topic changes. Trends come
from counts of stories and independent sources per day, not from a model's
opinion. A topic can be new, growing, steady, fading or returning.

**Acceptance Outcomes:**
- Each topic has a daily series of story and independent source counts.
- A topic's state follows documented thresholds, and is withheld when there is too little history.
- A topic with a new name but the same meaning joins the existing topic instead of starting another.

### Capability: Stories in the knowledge graph

Write stories, not every item, to the temporal knowledge graph as part of the
daily pipeline. Use the graph for what counting cannot answer: which companies,
people and products connect two topics, and which facts changed or were
contradicted. Backfill it from existing stories.

**Acceptance Outcomes:**
- Each new or changed story reaches the graph once, linked to its story ID.
- A story can list connected entities and changed facts with their dates and sources.
- When the graph is unavailable, the briefing is still produced and the write is retried later.

### Capability: Briefing service

Assemble a day's briefing as structured data: top stories, topics that changed,
connections, and what was left out. API, CLI and MCP return the same briefing,
with CLI and MCP using the API.

**Acceptance Outcomes:**
- API, CLI and MCP return the same briefing for the same day.
- Every claim refers to the items it came from.
- The briefing states how many items and stories were left out, and they can be listed.

### Capability: Feedback capture

Make it easy to react while reading. On any story, topic, source, passage or
connection, the reader can add a comment, ask a question, follow or mute, mark as
useful or not, or say that a grouping or connection is wrong. One free-text box is
enough: the system works out which kind it is, shows its reading, and the reader
can change it. Questions are answered from the ingested sources where possible.
Everything is kept from the first day, even before it influences processing.

Topic notes already have types for observations, questions, corrections and
insights, and a flag for feeding them back, but no code uses that flag. This
capability extends the idea to everything in the briefing.

**Acceptance Outcomes:**
- Adding a comment or question takes one tap or key plus typing, on desktop and phone, without leaving the page.
- Each entry is stored with what it refers to, the passage selected and the briefing it came from, and is still attached after a story is updated or merged.
- An answer cites its sources, or says that the sources do not answer the question.
- Entries can be made and read through API, CLI and MCP as well as the page.

### Capability: Briefing page

One page with a fixed layout, readable in about ten minutes: story cards, topic
changes, and a map that connects today's stories to followed topics. Selecting a
card highlights its connections. Feedback can be given on everything shown. It
works on a phone.

**Acceptance Outcomes:**
- Each card shows what happened, why it matters, the best source, and the counts of independent and repeating sources.
- Selecting a story highlights its topics and related stories on the map, and the reverse.
- Comments and questions can be added to stories, topics and connections, and earlier ones are shown in place.
- The page is usable on a phone and by keyboard.

### Capability: Story deep dive

Open a story without leaving the map: its timeline, sources grouped by role,
points of disagreement, changed facts, quotes, images, charts, and video clips
that start at the right moment. The reader can ask questions about the story and
move to related stories while keeping a trail of where they came from.

**Acceptance Outcomes:**
- The connections stay visible while a story is open, and the reader can go back step by step.
- Repeating items are folded away but can be opened.
- A video source opens at the passage that covers the story.

### Capability: Applying reader feedback

Turn what the reader wrote into memories that shape later processing: story
grouping, topic matching, ranking, the "why it matters" text and what the system
looks for. A comment about one story can matter for a topic months later. Build on
the existing agent memory service. Each memory keeps its origin and can be
corrected or removed.

**Acceptance Outcomes:**
- A comment on one story changes how a later related story is ranked or explained, and the briefing names the comment that caused it.
- A question that could not be answered stays open, and the reader is told when a later story answers it.
- A corrected grouping stays corrected when the day is processed again, and joins the labelled data set.
- The reader can list, edit, pause and delete every memory, and deleting one ends its influence.

### Capability: End-to-end behavior evals

Test the briefing the way it is used, with gen-eval scenarios across API, CLI and
MCP. Check grounding, grouping, isolation of failures and agreement between the
three interfaces, and send the results to Langfuse.

**Acceptance Outcomes:**
- A scenario fails when the briefing contains a claim its cited items do not support.
- A scenario proves that one failing source or story does not remove the others.
- Results are visible in Langfuse next to the traces of the run.

### Capability: Generative component catalog

Define a small set of tested display components, such as comparison table,
timeline, chart, quote, claim against counterclaim, diagram and video clip. Each
has a typed schema that refers to stored data by ID. The fixed pages use the same
components, so they are proven before a model arranges them.

**Acceptance Outcomes:**
- The deep dive is rendered from catalog components.
- Invalid component data is rejected and shows a plain fallback, not a broken page.
- Numbers and quotes are looked up from stored data and cannot be typed in by a model.

### Capability: Model-composed layouts

Let a model choose and arrange catalog components for a story, for example a
comparison table for competing releases or a timeline for a developing event. It
returns a layout description, never HTML or code.

**Acceptance Outcomes:**
- Different kinds of stories get suitably different layouts, judged against labelled examples.
- An invalid or slow layout falls back to the fixed one.
- The reader can switch to the fixed layout at any time.

### Capability: Generated explainers

Try short generated explainers, such as an annotated diagram or a narrated
walkthrough, for stories that are hard to understand from text. Start with one
format and decide with evidence whether to go further, including to video.

**Acceptance Outcomes:**
- One explainer format works on demand for a story, with sources shown.
- Cost, time and the reader's rating are recorded for each explainer.
- A written recommendation says whether to extend, change or stop.

## Constraints

- One failed item, story or source must not remove the others from the briefing.
- Every statement shown must link to the items that support it. When sources disagree, the briefing must show that instead of choosing silently.
- Counts and trends must be computed from stored records, never written by a model.
- Ingested text is untrusted. It must not be able to change instructions, layouts or tools.
- Model output must never be rendered as HTML or executed.
- New processing must run through the durable operation system and follow the immutable content selection rules.
- CLI and MCP must use the API, so all three return the same results.
- Models, prompts, thresholds and limits must be configuration, not code.
- Daily model cost must have a configurable cap. At the cap, the pipeline must fall back to cheaper grouping and say so.
- Reader comments, questions and memories must be kept until the reader deletes them, included in backups, and never overwritten by processing.
- Any influence of reader feedback must be visible and reversible, and must never hide a major story without saying so.
- Existing digests must keep working throughout.

## Phases

1. **Stories.** Reference extraction, story records, grouping, quality measurement, source roles. Outcome: a trustworthy list of stories per day.
2. **Briefing.** Ranking, topics over time, briefing service, feedback capture, briefing page. Outcome: the first version for daily use.
3. **Depth.** Stories in the graph, deep dive, applying reader feedback, end-to-end evals.
4. **Generative display.** Component catalog, model-composed layouts, generated explainers.

Phase 1 ends with a decision: if grouping is not accurate enough on the labelled
days, improve it before building the page. A briefing that merges unrelated
stories is worse than none, because the reader cannot see the mistake.

## Decisions

Confirmed by the reader on 2026-12-25. Changing one changes the items noted.

| Question | Decision | Affects |
|---|---|---|
| How long should the daily briefing take? | About 10 minutes, 5–7 stories | Ranking, page |
| Does it replace the digest? | No, both run; decide after a month of use | Briefing service |
| Which topics are followed at the start? | The reader picks from topics found in the catch-up days | Topics, ranking |
| Who is it for? | One reader; no sharing or accounts | Feedback, page |
| How is feedback given? | In place while reading, as comments and questions that become memories | Feedback capture, applying feedback |
| How accurate is good enough? | Set after the first labelled days, before the page is built | Quality measurement |

## Out of Scope

- Replacing or removing daily and weekly digests.
- Adding new sources, or fixing missing logins for existing ones.
- Accounts, sharing and different briefings per person.
- Letting a model write HTML, CSS or code for the page.
- Automated posting or sending of briefings.
