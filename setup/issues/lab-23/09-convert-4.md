# [Lab 23] Convert a Lab 21 document, 4 of 5

The documents from Lab 21 need the same format as the rest of the knowledge bundle. This issue converts one of them.

## What to do

1. Assign this issue to yourself.
2. Choose the document you wrote in Lab 21. If it isn't on `w3-team`, choose another Lab 21 document that no teammate is converting. Write its path in a comment on this issue.
3. Run `git fetch team`. Then create your own branch from `team/w3-team` with `--no-track`, in its own worktree.
4. Ask Claude to compare the document with `knowledge/README.md` and bring it into that format. Keep the facts the same.
5. Check every frontmatter field yourself: `id`, `type`, `title`, `owner`, `updated`, and `related`. Some may already be there. Correct any that don't match the README.
6. In that worktree, run `python tools/validate_bundle.py` with the document's path. It prints `OK: 1 files checked`.
7. Open a pull request into `w3-team` in your team's fork. Use `.github/pull_request_template.md` for the description. As the sources, name `knowledge/README.md` and the document's Lab 21 issue.
