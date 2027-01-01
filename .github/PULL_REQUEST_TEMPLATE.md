## What and why

## How it was tested
- [ ] `uv run pytest` (unit)
- [ ] `pytest -m ns3` in the container, if the change touches ns-3, the loop or outputs
- [ ] `uv run pytest -m docs` (the commands of the documents, up to the first that needs Docker)
- [ ] The whole diff reviewed before opening the pull request; what the review found and what changed is under "What and why"

## Checklist
- [ ] CHANGELOG.md updated under "Unreleased"
- [ ] Docs updated (tutorial, how-to, reference or explanation)
- [ ] An ADR in docs/adr/ if this changes a structural decision
