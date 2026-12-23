# [Lab 23] A link in the temperature logger document doesn't open

A colleague wanted to know where logger readings are kept. They opened `knowledge/glossary/gl-logger.md` on GitHub and selected the link after "Where the readings are". GitHub couldn't find the page.

## What to do

1. Assign this issue to yourself.
2. Run `git fetch team`. Then create your own branch from `team/w3-team` with `--no-track`, in its own worktree.
3. Find the document that the link should open. Read it to check that it answers the question.
4. Ask Claude to correct the link. Set `updated` to today's date.
5. In that worktree, run `python tools/validate_bundle.py knowledge/glossary/gl-logger.md`. It prints `OK: 1 files checked`.
6. Open a pull request into `w3-team` in your team's fork. Use `.github/pull_request_template.md` for the description. As the source, name the document that the link now opens.
