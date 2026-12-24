## Jira ticket

KAN-

## What changed

## How it was tested

- [ ] `python manage.py test accounts controls notifications core ai` passes
- [ ] New views have tests for: success, not signed in, wrong role, other organization, invalid input

## AI changes (skip if none)

- [ ] Tests use the fake client; nothing calls Groq
- [ ] Any prompt change is a new version file, locked with `python manage.py lock_prompts`
- [ ] Feature score before and after, with prompt version and model:
- [ ] The score did not go down
