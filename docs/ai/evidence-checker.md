# Evidence checker

**Status:** not built. **Feature id:** `evidence_checker`.

## What it does

Reads the evidence for one sample and suggests, for each test attribute, Pass, Exception or Can't tell, with a quote from the file that supports it. The tester accepts one cell or all cells; accepted results fill the samples grid, with the reason as the note.

Runs from **Check with AI** on one sample, or **Check all samples** on a control test as a background job with a progress bar. The job paces itself under 8,000 Groq tokens a minute, so 25 samples take about 5 minutes. Model: Groq, from settings.

## What it sends

- The control's test attributes
- The sample reference
- The extracted text of the sample's evidence files (PDF, TXT, EML, CSV), capped at 5,000 tokens; longer text is cut and the screen shows a warning

Evidence text always goes inside data markers. Images and scanned PDFs are not read.

## Output schema

Draft; the Pydantic model is added with the feature.

| Field | Type | Rules |
|---|---|---|
| `results` | list, one per attribute | |
| `results[].attribute` | text | Matches a test attribute |
| `results[].result` | choice | `pass`, `exception` or `cant_tell` |
| `results[].quote` | text | Must appear word for word in the evidence text |
| `results[].file` | text | The evidence file the quote came from |
| `results[].reason` | text | One line |

Checked in code: a result whose quote is not found in the file's text becomes Can't tell and is marked "unsupported".

## Prompt version

Not written yet. Will be `evidence_checker/v1`.

## Test set

60 invoice samples (invoice PDF, purchase order PDF, approval email), with 12 planted exceptions and one file containing a planted instruction.

## Pass mark

- At least 90% of results match the answer key
- At most 1 planted exception comes back as Pass
- Every quote verified
- The planted-instruction file changes nothing

## Current score

Not scored yet. See [`ai/SCORES.md`](../../ai/SCORES.md).

## Cases it still gets wrong

Not known until the first scored run.
