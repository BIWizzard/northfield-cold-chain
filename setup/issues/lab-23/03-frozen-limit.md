# [Lab 23] Two documents disagree about frozen loads on LN-08

Two colleagues asked whether a reading of -16.0 C is in range for a frozen load on LN-08. One read `knowledge/lanes/ln-08.md` and said yes. The other read a different document in the knowledge bundle and said no.

## What to do

1. Assign this issue to yourself.
2. Run `git fetch team`. Then create your own branch from `team/w3-team` with `--no-track`, in its own worktree.
3. Find the source that decides the limit.
4. Ask Claude to correct the document that disagrees with that source. Set `updated` to today's date.
5. In that worktree, run `python tools/validate_bundle.py` with the path of the document you changed. It prints `OK: 1 files checked`.
6. Open a pull request into `w3-team` in your team's fork. Use `.github/pull_request_template.md` for the description, and name your source in it.
