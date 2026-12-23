# [Lab 23] The lookup document and Claude give different ship dates

A new colleague looked up SHP-0118 the way `knowledge/data-dictionary/dd-lookup.md` says to, and found the ship date 2026-09-25. A teammate asked Claude to look up the same shipment and got 2026-09-24. They want to know where the desk looks up records today.

## What to do

1. Assign this issue to yourself.
2. Run `git fetch team`. Then create your own branch from `team/w3-team` with `--no-track`, in its own worktree.
3. Find out how the desk looks up records now. Note the file that shows it.
4. Ask Claude to correct the document from that source. Set `updated` to today's date.
5. In that worktree, run `python tools/validate_bundle.py knowledge/data-dictionary/dd-lookup.md`. It prints `OK: 1 files checked`.
6. Open a pull request into `w3-team` in your team's fork. Use `.github/pull_request_template.md` for the description, and name your source in it.
