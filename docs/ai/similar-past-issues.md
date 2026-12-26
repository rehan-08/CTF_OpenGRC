# Similar past issues

**Status:** not built. **Feature id:** `similar_issues`.

## What it does

Shows the 5 past issues most similar to the one being viewed or drafted, from projects the user can see, so auditors can reuse earlier findings. Read-only: nothing is saved.

Runs as a **Similar issues** panel on an issue and while drafting one. Model: all-MiniLM-L6-v2 on CPU, through sentence-transformers. No Groq call, no prompt.

## What it stores and sends

- One 384-dimension vector per issue, built from its title and condition, in a pgvector column, updated when either changes
- At query time: the vector of the current issue's title and condition

## Output schema

| Field | Type | Rules |
|---|---|---|
| `matches` | list, up to 5 | Only issues from projects the user can see, never another organization's |
| `matches[].issue` | reference | |
| `matches[].score` | number | Cosine similarity, 0 to 1 |

## Prompt version

None: this feature uses no prompt. The scores record the embedding model name instead.

## Test set

30 queries, each with an answer key naming the past issue that should match. The past issues come from the closed AP audit 2025 project.

## Pass mark

The matching past issue is in the top 3 for at least 80% of queries.

## Current score

Not scored yet. See [`ai/SCORES.md`](../../ai/SCORES.md).

## Cases it still gets wrong

Not known until the first scored run.
