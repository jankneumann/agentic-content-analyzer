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

### Requirement: New themes need confirmation

The system SHALL propose a new theme when no listed theme fits, and SHALL activate it only after a match from a different publication or the reader's approval.

#### Scenario: Second article from the same publication
- **WHEN** a proposed theme is matched again by an article from the same publication
- **THEN** it stays proposed

#### Scenario: Second article from another publication
- **WHEN** a proposed theme is matched by an article from another publication
- **THEN** it becomes active with both articles attached

### Requirement: Reader decisions are kept

The system SHALL NOT change a match or theme decision made by the reader through automatic matching.

#### Scenario: Rejected match
- **WHEN** the reader rejects a match and the article is matched again
- **THEN** the match stays rejected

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

### Requirement: Matching failures are isolated

The system SHALL finish summaries and digests when theme matching fails, and SHALL retry failed articles in the next run.

#### Scenario: Matching model unavailable
- **WHEN** the matching model fails for one article
- **THEN** the other articles of the run are still matched
- **AND** the digest is still created
- **AND** the failed article is matched in the next run

### Requirement: The matching model is chosen by evidence

The system SHALL allow the matching model to be set by configuration, and the choice SHALL rest on a comparison against labels the reader set without seeing the models' answers.

#### Scenario: No clear winner
- **WHEN** the difference between qualifying models is smaller than the labels can show
- **THEN** the model from a provider already in use is chosen

#### Scenario: Refused or shortened question
- **WHEN** a model refuses a question, or the input is too long for it
- **THEN** the pair goes to the review list
- **AND** it is not counted as "doesn't fit"

#### Scenario: Missing key
- **WHEN** no key is stored for a candidate model
- **THEN** the comparison runs without it and the report names it
