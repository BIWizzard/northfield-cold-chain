# [Lab 23] Two carrier documents have the same ID

A colleague searched the knowledge bundle for CAR-05 and found two documents with that ID. They give the carrier different names:

- `knowledge/carriers/car-05.md`
- `knowledge/carriers/silver-meadow.md`

## What to do

1. Assign this issue to yourself.
2. Run `git fetch team`. Then create your own branch from `team/w3-team` with `--no-track`, in its own worktree.
3. Find the carrier's name in a source outside the knowledge bundle.
4. Keep the document that matches the source, and delete the other one.
5. Remove the deleted document's line from `knowledge/index.md`.
6. In that worktree, run the full check: `python tools/validate_bundle.py`. No line names either document. Lines about other documents belong to other issues.
7. Open a pull request into `w3-team` in your team's fork. Use `.github/pull_request_template.md` for the description. Name your source, and paste the result of the full check.

The check on the pull request doesn't see deleted files. Only the full check finds a link to a document that is gone.
