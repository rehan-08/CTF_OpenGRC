# Issue writer

**Status:** not built. **Feature id:** `issue_writer`.

## What it does

Drafts an issue from a failed control test: title, condition, criteria, cause, effect, recommendation and a suggested severity. Accepting fills the draft issue, marked "AI-drafted, accepted by" the person.

Runs from **Draft issue** when raising an issue from a failed test. Model: Groq, from settings.

## What it sends

- The control and the risks it covers
- Its test attributes
- The exceptions (sample references and tester notes)
- The population and the sample size
- The control owner's name

## Output schema

Draft; the Pydantic model is added with the feature.

| Field | Type | Rules |
|---|---|---|
| `title` | text | |
| `condition` | text | What was found, with counts such as "3 of 25 invoices" |
| `criteria` | text | What should have happened |
| `cause` | text | "To be confirmed with" plus the control owner's name when the input shows no cause |
| `effect` | text | |
| `recommendation` | text | |
| `severity` | choice | One of the issue severity values |
| `severity_reason` | text | |

Checked in code: every count and amount is compared with the data; a mismatch blocks the suggestion.

## Prompt version

Not written yet. Will be `issue_writer/v1`.

## Test set

20 failed tests with an answer key of the expected severity.

## Pass mark

- Every count correct
- LLM judge average at least 4/5 on each of condition, criteria, cause, effect and recommendation
- Severity within one level of the answer key for at least 80%

## Current score

Not scored yet. See [`ai/SCORES.md`](../../ai/SCORES.md).

## Cases it still gets wrong

Not known until the first scored run.
