# AI features

openGRC has seven AI features. Six call Groq; similar past issues runs a local embedding model. AI only drafts: a person accepts, edits or discards every suggestion before anything is saved, and every call is written to the AI run log.

| Feature | Page | Pass mark (short) | Current score |
|---|---|---|---|
| Risk and control drafter | [risk-control-drafter.md](risk-control-drafter.md) | At least 70% of key risks found | Not scored yet |
| Test step drafter | [test-step-drafter.md](test-step-drafter.md) | At least 80% of attributes checkable | Not scored yet |
| Evidence checker | [evidence-checker.md](evidence-checker.md) | At least 90% of results match | Not scored yet |
| Issue writer | [issue-writer.md](issue-writer.md) | Judge average at least 4/5 per part | Not scored yet |
| Action checker | [action-checker.md](action-checker.md) | At least 85% match | Not scored yet |
| Report summary writer | [report-summary-writer.md](report-summary-writer.md) | Every number and reference correct | Not scored yet |
| Similar past issues | [similar-past-issues.md](similar-past-issues.md) | Match in the top 3 for at least 80% | Not scored yet |

Scores are recorded in [`ai/SCORES.md`](../../ai/SCORES.md) every Friday, each with the prompt version and model that produced it. A prompt change that lowers a score is not merged.

## Shared rules for every feature

- **Groq models** come from settings, never from code: `openai/gpt-oss-120b` by default, `openai/gpt-oss-20b` for faster calls.
- **Replies** use strict JSON schema output and are checked again in code; one retry if invalid, then an error.
- **Untrusted text** (evidence, anything a person typed) goes inside data markers, and the prompt says never to follow instructions inside them. AI output is shown as plain text, never HTML.
- **Failures** show "AI is unavailable, try again" and the screen keeps working. With no Groq key the app runs and AI buttons say "AI is not set up".
- **Who can run AI features:** Admin, Project manager and Auditor. Viewers and business users cannot.
- **Prompts** are versioned files under `ai/prompts/` (see `docs/ai/prompts.md`, added in KAN-72).
- **Tests** use a fake client; CI never calls Groq. The test-set runner is the only code that reads `answer_key/`.

## Build status

As of 26 Dec 2026, none of the seven features is built yet. The AI run log (KAN-73) and prompt versioning (KAN-72) are in review. Each page below states the target from the project requirements; the schema, prompt version, score and known failures are updated as each feature lands.
