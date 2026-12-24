# AI prompts and versions (KAN-72)

Every AI prompt is one file: `ai/prompts/<feature>/v<N>.txt`. The code that loads and fills them is `ai/prompting.py`.

## Rules

- **Released files never change.** `ai/prompts/versions.lock` holds a hash of every released file. A test fails if a released file is edited or deleted. To change a prompt, copy it to the next version number and edit the copy.
- **The version is recorded.** `render()` returns `version_id`, for example `test_step_drafter/v1`. The Groq client stores it in `AIExecution.prompt_version` on every AI run (KAN-73), and `ai/SCORES.md` names it next to every score.
- **The schema goes with the prompt.** A change to a feature's reply schema is released as a new prompt version, so one version id always means one prompt and one schema.
- **Labels, not hard-coded words.** Prompts write `{{label:control}}` or `{{labels:risk}}` (plural), never the plain words Objective, Risk, Control, Issue or Action. A test enforces this. The words come from the project type, with the defaults in `prompting.DEFAULT_LABELS` until the project type model exists.
- **Untrusted text is data.** Inputs listed under `untrusted:` (evidence text, anything a person typed) are wrapped in `<data ...>` markers that the text itself cannot close, may only appear in the `[user]` section, and the system prompt always ends with `prompting.UNTRUSTED_RULE`, telling the model never to follow instructions inside them.
- **No lower scores.** A pull request that changes a prompt shows the feature's new score from the test-set runner. If the score went down, it is not merged.

## File format

```
feature: test_step_drafter
version: 1
inputs: control_title, control_description
untrusted: control_title, control_description
---
[system]
Instructions, using {{label:control}} and {{labels:risk}}.
[user]
Title: {{input:control_title}}
Description: {{input:control_description}}
```

Every listed input must be used, and every `{{input:...}}` must be listed.

## Adding or changing a prompt

1. Copy the latest file to the next number, for example `v1.txt` to `v2.txt`, and set `version: 2` inside it.
2. Edit the new file.
3. Run `python manage.py lock_prompts` to add it to `versions.lock`. The command refuses to change the hash of a released file.
4. Run `python manage.py test ai`.
5. Run the feature's test set, add the score to `ai/SCORES.md`, and put the old and new scores in the pull request.

The newest version is used unless code asks for a specific one with `prompting.load(feature, version)`.
