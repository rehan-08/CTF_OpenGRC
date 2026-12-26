# Report summary writer

**Status:** not built. **Feature id:** `report_summary`.

## What it does

Drafts the executive summary and overall rating for a project report. Accepting puts the summary into the report and its Word export.

Runs from **Draft summary** on the report screen. Model: Groq, from settings.

## What it sends

- Project scope
- Test and exception counts
- Each issue's reference, title, severity, condition and status
- Overdue actions

## Output schema

Draft; the Pydantic model is added with the feature.

| Field | Type | Rules |
|---|---|---|
| `summary` | text | 150 to 300 words |
| `sentences[]` | list | Each factual sentence with the issue references it rests on |
| `rating` | choice | `satisfactory`, `needs_improvement` or `unsatisfactory` |
| `rating_reason` | text | |

Checked in code: every number is compared with the data, and a sentence naming an issue reference that does not exist is rejected.

## Prompt version

Not written yet. Will be `report_summary/v1`.

## Test set

10 report snapshots.

## Pass mark

- Every number and issue reference correct
- Readability at least 4/5 from the LLM judge

## Current score

Not scored yet. See [`ai/SCORES.md`](../../ai/SCORES.md).

## Cases it still gets wrong

Not known until the first scored run.
