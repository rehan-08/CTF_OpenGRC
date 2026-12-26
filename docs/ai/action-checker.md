# Action checker

**Status:** not built. **Feature id:** `action_checker`.

## What it does

When a business user submits a remediation action, checks whether the submitted evidence fixes the issue. Only auditors see the result; they still close the action or reject it with a comment themselves. Nothing is written to the action by the AI.

Runs automatically when an action is submitted. Model: Groq, from settings.

## What it sends

- The issue
- The action
- The owner's submission note
- The extracted text of the submitted evidence

The note and the evidence text go inside data markers.

## Output schema

Draft; the Pydantic model is added with the feature.

| Field | Type | Rules |
|---|---|---|
| `verdict` | choice | `fixes_it`, `partly_fixes_it` or `does_not_fix_it` |
| `quotes` | list of text | Each must appear word for word in the evidence text |
| `missing` | text | What is still missing; empty when the verdict is `fixes_it` |

## Prompt version

Not written yet. Will be `action_checker/v1`.

## Test set

20 action submissions with an answer key of the expected verdict.

## Pass mark

At least 85% of verdicts match the answer key.

## Current score

Not scored yet. See [`ai/SCORES.md`](../../ai/SCORES.md).

## Cases it still gets wrong

Not known until the first scored run.
