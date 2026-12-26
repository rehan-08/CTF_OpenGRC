# Test step drafter

**Status:** prompt written (in review in KAN-72); feature not built. **Feature id:** `test_step_drafter`.

## What it does

Drafts how to test one control: yes/no test attributes that every sampled case must show, the evidence to request, and a description of the population to sample from. Accepting writes the control's test attributes and evidence list.

Runs from the **Draft test steps** button on a control. Model: Groq, from settings.

## What it sends

- The control's title, description, frequency, nature and method
- The risks it covers

Title, description and risks are typed by people, so they go inside data markers.

## Output schema

Draft; the Pydantic model is added with the feature.

| Field | Type | Rules |
|---|---|---|
| `attributes` | list, 2 to 6 items | Each a yes/no check a document can answer, at most 200 characters, no repeats |
| `evidence_to_request` | list of text | What to collect for each sampled case |
| `population` | text | One sentence: which records, over what period |

A control holds at most 8 attributes. Changing attributes after testing has started needs a written reason.

## Prompt version

`test_step_drafter/v1` (`ai/prompts/test_step_drafter/v1.txt`, added in KAN-72).

## Test set

20 controls, each with an answer key listing its must-have attribute.

## Pass mark

- At least 80% of attributes judged checkable and relevant
- The must-have attribute is present for at least 80% of controls

## Current score

Not scored yet. See [`ai/SCORES.md`](../../ai/SCORES.md).

## Cases it still gets wrong

Not known until the first scored run.
