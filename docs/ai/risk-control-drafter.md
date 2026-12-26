# Risk and control drafter

**Status:** not built. **Feature id:** `risk_control_drafter`.

## What it does

Drafts the risks and controls for one objective, and which control covers which risk. The auditor picks the ones to keep, edits them, and accepts; accepting creates the risks, controls and links together, each marked "AI-drafted, accepted by" the person.

Runs from the **Draft with AI** button on an objective. Model: Groq, from settings.

## What it sends

- Objective title and process description
- The project type's labels (so a "Control" may be called something else)
- The risks and controls already on the objective, so the draft does not repeat them

## Output schema

Draft; the Pydantic model is added with the feature.

| Field | Type | Rules |
|---|---|---|
| `risks` | list, 5 to 10 items | |
| `risks[].title` | text | |
| `risks[].description` | text | |
| `risks[].impact` | whole number | 1 to 5 |
| `risks[].likelihood` | whole number | 1 to 5 |
| `risks[].reason` | text | One line |
| `controls` | list, 5 to 12 items | |
| `controls[].title` | text | |
| `controls[].description` | text | |
| `controls[].frequency` | choice | One of the control frequency values |
| `controls[].nature` | choice | One of the control nature values |
| `controls[].method` | choice | One of the control method values |
| `controls[].key` | yes/no | |
| `mitigations` | list of pairs | Which control covers which risk; every risk covered at least once |

## Prompt version

Not written yet. Will be `risk_control_drafter/v1`.

## Test set

20 objectives with process descriptions, each with an answer key of the key risks it should find.

## Pass mark

- At least 70% of key risks found
- No suggested item repeats an existing one
- Every reply is valid against the schema

## Current score

Not scored yet. See [`ai/SCORES.md`](../../ai/SCORES.md).

## Cases it still gets wrong

Not known until the first scored run.
