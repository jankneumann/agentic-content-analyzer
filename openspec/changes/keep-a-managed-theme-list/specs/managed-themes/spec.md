## ADDED Requirements

### Requirement: One theme per subject

The system SHALL keep one list of themes in which different names for the same subject lead to the same theme.

#### Scenario: Different names, same subject
- **WHEN** one summary names "LLM Agents" and another "Agentic AI", and both mean the listed theme "AI agents"
- **THEN** both articles are attached to "AI agents"
- **AND** no new theme is created

#### Scenario: Same name, different subject
- **WHEN** a summary's free-text theme equals a listed name but the article does not fit the theme's definition
- **THEN** the article is not attached to that theme

### Requirement: Themes are grouped in three levels

The system SHALL group themes into groups and groups into areas, SHALL match articles to themes only, and SHALL derive an article's groups and areas from its themes.

#### Scenario: Filter by group
- **WHEN** the reader filters by a group
- **THEN** all articles attached to any theme of that group are shown, each once

#### Scenario: Theme moved to another group
- **WHEN** the reader moves a theme to another group
- **THEN** its articles appear under the new group
- **AND** no article is matched again

#### Scenario: Proposed theme without a fitting group
- **WHEN** a proposed theme becomes active and no group fits
- **THEN** it is shown as not grouped yet

### Requirement: Matches carry a probability

The system SHALL store the probability and the deciding model or reader for each match, and SHALL attach automatically only at or above the configured upper threshold.

#### Scenario: Unclear match
- **WHEN** the probability lies between the lower and the upper threshold
- **THEN** the match appears on the review list
- **AND** the article is not shown under that theme until the reader accepts it

### Requirement: Articles can have several weighted themes

The system SHALL judge each candidate theme on its own, store its probability as weight, and attach at most the configured number of themes, those with the highest probability first.

#### Scenario: Two themes fit equally well
- **WHEN** two themes both have a probability above the upper threshold
- **THEN** both are attached with their own weights

#### Scenario: More themes than the limit
- **WHEN** more themes than the limit are above the upper threshold
- **THEN** only the most probable ones up to the limit are attached
- **AND** the others stay stored and are attached without a new model call when the limit is raised

#### Scenario: Attention shared by several themes
- **WHEN** the share of attention per theme is calculated
- **THEN** the shares of one article add up to one

### Requirement: Aggregators are matched by their originals

The system SHALL recognize whether an article is a single article, an aggregator or both, SHALL split aggregators into sections, and SHALL match the original article behind a section instead of the issue.

#### Scenario: Aggregator issue
- **WHEN** an issue consists of separate items that link to sources elsewhere
- **THEN** the original of each section is matched to themes
- **AND** the issue itself has no themes

#### Scenario: Original matched after its section
- **WHEN** an original is matched and the text of its section was matched before
- **THEN** only the matches of the original are shown and counted

#### Scenario: Slow website
- **WHEN** an original isn't ready 20 minutes after the digest could be written
- **THEN** the digest is created with the roundup's text for that item

#### Scenario: Original used in the digest
- **WHEN** an original is summarized in time
- **THEN** the digest has it as a source, with the publications that mention it
- **AND** the roundups' own text about that news is left out

#### Scenario: Original that is a collection
- **WHEN** an original turns out to be an aggregator
- **THEN** its links are not followed, and the digest uses the text of the first roundup

#### Scenario: Day run again
- **WHEN** the pipeline runs again for a day that already used its daily limit
- **THEN** no further original is chosen for that day

#### Scenario: More news than the daily limit
- **WHEN** a day's roundups have more news than may be fetched
- **THEN** news mentioned by more publications is fetched first, then what is closest to the theme list
- **AND** news left over can still be chosen on the next two days

#### Scenario: Same news in different articles
- **WHEN** two newsletters report the same news and link to different articles
- **THEN** it counts as one item mentioned by two publications, and one article is fetched

#### Scenario: Report before anything is fetched
- **WHEN** the reader runs the news report for past days
- **THEN** it shows what would be fetched and adds no article

#### Scenario: Same original in several newsletters
- **WHEN** three newsletters link to the same article through different tracking links
- **THEN** it is fetched, summarized and matched once
- **AND** it shows all three as mentioning it

#### Scenario: Original can't be read
- **WHEN** the original is behind a paywall, gone, or beyond the daily limit
- **THEN** the themes matched on the section text stay
- **AND** the section is marked as "original not read"

#### Scenario: Issue with its own article
- **WHEN** an issue contains an article of its own and a list of links
- **THEN** its own article and the originals of the list are matched separately

#### Scenario: Invented section
- **WHEN** the model returns a section or link that is not in the stored issue
- **THEN** it is discarded

#### Scenario: Links that change something
- **WHEN** an issue contains unsubscribe, preference, referral or login links
- **THEN** the system never opens them

#### Scenario: Corrected type
- **WHEN** the reader corrects the type of an article
- **THEN** automatic recognition doesn't change it again

#### Scenario: Type set for a publication
- **WHEN** the reader sets a publication to always be an aggregator
- **THEN** its issues get that type without asking the model

### Requirement: Publications outside the themes can be left out

The system SHALL suggest per newsletter and feed whether it belongs to the approved theme list, and SHALL leave out a publication for its subject only when the reader decides so. Articles clearly not in English SHALL be left out unless the reader keeps the publication.

#### Scenario: Reject a publication

- **WHEN** the reader rejects a publication
- **THEN** its articles are stored with the reason, but not summarized and not used in new digests

#### Scenario: Take a rejection back

- **WHEN** the reader takes the rejection back
- **THEN** its articles return, and those with a summary count as completed again

#### Scenario: Check each article

- **WHEN** the reader sets a publication to "check each article" and the model is unsure about one
- **THEN** that article stays in

#### Scenario: The check fails

- **WHEN** the model can't be reached before summarizing
- **THEN** the articles are summarized as usual

### Requirement: Gmail labels guide the themes

The system SHALL import every enabled Gmail label, SHALL note the labels on the stored emails, and SHALL use a label's settings as a hint for themes, article type and relevance. A label SHALL NOT assign a theme by itself.

#### Scenario: Label with theme areas

- **WHEN** an email has a label with a theme area
- **THEN** the closest themes of that area are among the candidates, and the model decides which fit

#### Scenario: Only fitting articles

- **WHEN** a label keeps only fitting articles and an article fits no theme with 0.5 or more
- **THEN** the article is stored with the reason, but not summarized

#### Scenario: One label fails

- **WHEN** one label can't be imported
- **THEN** the emails of the other labels are stored and the failure is reported

### Requirement: New themes need confirmation

The system SHALL propose a new theme when no listed theme fits, and SHALL activate it only after a match from a different publication or the reader's approval.

#### Scenario: Second article from the same publication
- **WHEN** a proposed theme is matched again by an article from the same publication
- **THEN** it stays proposed

#### Scenario: Second article from another publication
- **WHEN** a proposed theme is matched by an article from another publication
- **THEN** it becomes active with both articles attached

#### Scenario: Two newsletters with the same original
- **WHEN** a proposed theme is matched only by one original that two newsletters link to
- **THEN** it stays proposed

### Requirement: Reader decisions are kept

The system SHALL NOT change a match or theme decision made by the reader through automatic matching.

#### Scenario: Rejected match
- **WHEN** the reader rejects a match and the article is matched again
- **THEN** the match stays rejected

#### Scenario: Theme that wasn't suggested
- **WHEN** the reader adds a theme to an article that the model didn't suggest
- **THEN** it is attached, and stays attached when the article is matched again

#### Scenario: Themes on the article page
- **WHEN** the reader opens the page of a matched article
- **THEN** its themes are shown and can be changed there, unless it still has open theme questions

#### Scenario: Question already answered
- **WHEN** the reader answered yes or no to a theme of an article in the theme questions
- **THEN** the answer counts as the decision on that match

#### Scenario: Merged themes
- **WHEN** the reader merges two themes
- **THEN** all matches and names belong to the remaining theme
- **AND** the address of the merged theme leads to the remaining one

#### Scenario: Name already taken
- **WHEN** the reader renames a theme to a name another theme on the list has
- **THEN** the change is refused with the name of that theme
- **AND** nothing is changed

#### Scenario: Automatic clean-up
- **WHEN** the knowledge base clean-up runs and a theme on the list has no articles yet, with or without a group
- **THEN** the theme stays on the list

### Requirement: The reader approves the starting list

The system SHALL propose the starting list from existing summaries and SHALL NOT show or use its themes elsewhere before the reader approves the list.

#### Scenario: Before approval
- **WHEN** a list was proposed and not approved
- **THEN** its themes appear on the theme list page only

#### Scenario: Proposing again after approval
- **WHEN** the propose command runs while an approved theme is on the list
- **THEN** it stops without changing anything

#### Scenario: Unusable model reply
- **WHEN** the model's reply can't be read or contains no themes
- **THEN** the command reports the failure and stores nothing

### Requirement: Summaries follow how the article is built

The system SHALL record for each new summary how the article is built, and SHALL keep the separate points, ideas or news items of an article, up to 40, in the order of the article.

#### Scenario: Several people predict what comes next
- **WHEN** an article holds separate ideas by several people
- **THEN** the summary has one entry for each idea, with the person it comes from
- **AND** the models that match themes read these entries

#### Scenario: One argument
- **WHEN** an article makes a single argument
- **THEN** its summary can have no entries

#### Scenario: News roundup
- **WHEN** an article is recognized as an aggregator before it is summarized
- **THEN** its summary has one entry for each item instead of a summary of the whole
- **AND** each entry links to the address the issue gives for it

#### Scenario: Issue with its own article and news items
- **WHEN** an article has the type mixed
- **THEN** the summary is about its own article and the news items are its entries

#### Scenario: Invented link
- **WHEN** the model names a link that isn't in the article
- **THEN** the entry is stored without a link

#### Scenario: Type can't be recognized
- **WHEN** the decision model fails for an article
- **THEN** the article is summarized without a type

#### Scenario: Unusable entry
- **WHEN** the model returns an entry without a title
- **THEN** that entry is left out and the rest of the summary is stored

#### Scenario: Summary from before
- **WHEN** a summary has no recorded structure
- **THEN** it is shown and used as before

#### Scenario: Summarizing again fails
- **WHEN** an article is summarized again and the model fails
- **THEN** the article keeps its earlier summary

### Requirement: Theme analysis and digests use the theme list

Once a theme list is approved, theme analysis and digests SHALL call a theme by its name on the list, and SHALL follow the matches decided for each article.

#### Scenario: Other name of a theme
- **WHEN** the analysis returns "Agentic AI" and "LLM agents", and both are names of the theme "AI agents"
- **THEN** the result has one theme "AI agents" with its area and the articles of both

#### Scenario: Reader decided about an article
- **WHEN** the analysis returns a theme that the reader accepted for one article and rejected for another
- **THEN** the theme includes the first article and not the second, whichever articles the analysis named

#### Scenario: Subject not on the list
- **WHEN** no theme on the list covers a subject
- **THEN** the analysis keeps its own name for it, shown as "Not on your list"

#### Scenario: Name made up in a digest
- **WHEN** a section of a digest names a theme that is neither on the list nor in the analysis
- **THEN** the name is left out

#### Scenario: Article not matched yet
- **WHEN** a digest is written before an article is matched
- **THEN** the analysis assigns the article to themes on the list itself, and the digest doesn't wait

#### Scenario: Analysis fails
- **WHEN** no model answers, or the answer can't be read
- **THEN** the analysis is stored as failed with the reason, the page shows it, and a digest is written without analyzed themes

### Requirement: The reader sees how themes connect and develop

The page Themes SHALL show, for a period, how many articles each theme on the list has per week, which themes share articles, and which publications write about them.

#### Scenario: Selecting a theme
- **WHEN** the reader selects a theme
- **THEN** its articles are listed with date, publication and the roundups that mention them

#### Scenario: Suggested themes
- **WHEN** the reader hasn't decided on a likely theme of an article
- **THEN** it counts only while suggestions are included, and the article is marked as suggested

#### Scenario: Open theme questions
- **WHEN** an article has open theme questions and no model is chosen yet
- **THEN** its themes aren't shown, only that articles are hidden

### Requirement: Links between articles are tested before they are built

The reader SHALL judge pairs of articles without seeing a model's opinion, and a report SHALL compare the models with these answers for each kind of link.

#### Scenario: Judging a pair
- **WHEN** the reader judges a pair
- **THEN** the chosen links, "no link" or "not sure" are stored, and the next open pair is shown

#### Scenario: Too few links
- **WHEN** fewer than 10 pairs have a kind of link
- **THEN** the report says so and picks no model for it

#### Scenario: Model outside of the app
- **WHEN** the answers of Weave are given to the report
- **THEN** it is measured like the others, and wins only if it is clearly better

### Requirement: Matching failures are isolated

The system SHALL finish summaries and digests when theme matching fails, and SHALL retry failed articles in the next run.

#### Scenario: Matching model unavailable
- **WHEN** the matching model fails for one article
- **THEN** the other articles of the run are still matched
- **AND** the digest is still created
- **AND** the failed article is matched in the next run

#### Scenario: Matching doesn't delay the digest
- **WHEN** new articles are summarized
- **THEN** they are matched in a job of their own, and the digest doesn't wait for it

### Requirement: The matching model is chosen by evidence

The system SHALL allow the matching model to be set by configuration, and the choice SHALL rest on a comparison against labels the reader set without seeing the models' answers.

#### Scenario: Matching before the comparison
- **WHEN** articles are matched before the comparison has set thresholds
- **THEN** no theme is attached, and themes of 0.3 or more are left for the reader to check

#### Scenario: Article with open theme questions
- **WHEN** an article is matched that still has open theme questions, needed or voluntary
- **THEN** its matches are not shown until all are answered or the comparison has set thresholds

#### Scenario: No clear winner
- **WHEN** the difference between qualifying models is smaller than the labels can show
- **THEN** the model from a provider already in use is chosen

#### Scenario: Only some suggested themes are judged
- **WHEN** the reader judged some, but not all, of the themes suggested for an article
- **THEN** only the answers to the drawn questions count in the comparison

#### Scenario: Theme the search missed
- **WHEN** the reader adds a theme that wasn't suggested for a completely judged article
- **THEN** it counts as a miss of the search and of no model

#### Scenario: Refused or shortened question
- **WHEN** a model refuses a question, or the input is too long for it
- **THEN** the pair goes to the review list
- **AND** it is not counted as "doesn't fit"

#### Scenario: Missing key
- **WHEN** no key is stored for a candidate model
- **THEN** the comparison runs without it and the report names it
