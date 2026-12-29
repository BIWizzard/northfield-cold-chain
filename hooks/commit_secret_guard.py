"""Block a git commit that would add something that looks like a credential."""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


SECONDS = 5  # the most time for each git command. new_files also checks it before each file.

# What to look for, and what to call it. A name or prefix on its own, as in a
# document about keys, doesn't match: each pattern needs a value too.
KINDS = {
    "an AWS access key ID": r"\bAKIA[0-9A-Z]{16}\b",
    "an Anthropic API key": r"\bsk-ant-[\w-]{20,}",
    "a GitHub token": r"\bgh[po]_[A-Za-z0-9]{20,}",
    "a private key": r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----",
    "a password": r"""(?i:password)(?:\s*=\s*(?:"[^"\s$<{%]{4,}"|'[^'\s$<{%]{4,}')"""
                  r"""|=(?!(?i:none|null|true|false|password)\b)[\w!@#^+/-]{4,}(?=[\s"'`;&]|$))""",
}

# One argument in a command, with or without quotes.
ARGUMENT = r"""(?:"[^"]*"|'[^']*'|\\ |[^\s"';&|])+"""
# Git and any options before the subcommand, which are group 1.
GIT = r"""\b(?i:git(?:\.exe)?)["']?""" rf"((?:\s+(?:(?:-[Cc]|--git-dir|--work-tree)\s+(?!-){ARGUMENT}|-{ARGUMENT}))*)"
COMMIT = re.compile(GIT + r"\s+commit(?![\w-])")
# A commit with only these options takes exactly what is staged.
STAGED_ONLY = re.compile(
    rf"(?:\s+(?:(?:-m|--message|-F|--file)[\s=]*{ARGUMENT}|-[qsv]|--amend|--no-edit|--quiet|--signoff))*\s*")
# The hook follows folder changes at the start of a command. It can't be sure
# where any other one leads, so OTHER_FOLDER finds those and the commit is blocked.
CHANGE_FOLDER = r"(?:cd|chdir|sl|pushd|(?:Set|Push)-Location)"
FIRST_FOLDER = re.compile(rf"(?i)\s*{CHANGE_FOLDER}\s+({ARGUMENT})\s*(?:&&|;|\n)")
OTHER_FOLDER = re.compile(
    r"(?i)(?<![\w./-])(?:(?<!\\)cd(?:\.\.|\\)|"  # PowerShell has cd.. and cd\ without a space
    rf"{CHANGE_FOLDER}|popd|Pop-Location|GIT_DIR|GIT_WORK_TREE|--git-dir|--work-tree)(?![\w./\\-])")
IN_FOLDER = re.compile(rf"\s-C\s+({ARGUMENT})")
# A forced add can stage an ignored file such as .env, which new_files skips.
FORCED_ADD = re.compile(GIT + r"\s+add\s(?:[^;&|\n]*\s)?(?:-\w*f\w*|--force)(?!\S)")


def block(reason):
    """Stop the tool call. Claude reads the reason, so say what to fix."""
    for pattern in KINDS.values():
        reason = re.sub(pattern, "[removed]", reason)
    print(reason, file=sys.stderr)
    return 2


def kind_in(text):
    """The kind of credential in text, or None."""
    return next((kind for kind, pattern in KINDS.items() if re.search(pattern, text)), None)


def git(folder, *args):
    # core.fsmonitor can name a program to run, so turn it off.
    done = subprocess.run(["git", "-c", "core.fsmonitor=false", "-c", "core.quotePath=false", *args],
                          cwd=folder, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"), stdin=subprocess.DEVNULL,
                          capture_output=True, timeout=SECONDS, check=True)
    return done.stdout


def plain_text(data):
    # Windows PowerShell can save text as UTF-16. Without the NULs it reads as text.
    return data.decode("utf-8", errors="replace").replace("\0", "")


def added_lines(folder, base):
    """Each (file, line) that the changes since base would add."""
    name, in_header = "", True
    diff = git(folder, "diff", base, "--unified=0", "--text", "--no-relative", "--no-color", "--no-ext-diff", "--no-textconv",
               "--src-prefix=a/", "--dst-prefix=b/")
    for line in plain_text(diff).split("\n"):
        if line.startswith("diff --git "):
            in_header = True
        elif line.startswith("@@"):
            in_header = False
        elif in_header and line.startswith("+++ "):
            name = line[4:].strip().strip('"').removeprefix("b/")
        elif not in_header and line.startswith("+"):
            yield name, line[1:]


def new_files(folder):
    """Each (file, text) that git doesn't track or ignore yet."""
    deadline = time.monotonic() + SECONDS
    names = git(folder, "ls-files", "-z", "--others", "--exclude-standard", ":/").decode("utf-8")
    for name in filter(None, names.split("\0")):
        if time.monotonic() > deadline:
            raise TimeoutError
        path = Path(folder, name)
        if path.is_file():
            yield name, plain_text(path.read_bytes())


def commit_folder(cwd, before, options):
    """The folder the commit runs in, and what comes before the commit besides folder changes."""
    arguments = []
    while found := FIRST_FOLDER.match(before):
        arguments.append(found[1])
        before = before[found.end():]
    if OTHER_FOLDER.search(before + options):
        raise ValueError
    names = [cwd]
    for argument in arguments + IN_FOLDER.findall(options):
        name = re.sub("[\"']", "", argument)
        if "$" in name or "`" in name or "\\ " in name or name == "-":
            raise ValueError
        names.append(os.path.expanduser(name))
    if os.name == "nt":  # Git Bash writes C:/ as /c/
        names = [re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:/", name) for name in names]
    return Path(*names), before


def main():
    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    tool_input = event.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    commit = COMMIT.search(command) if isinstance(command, str) else None
    if not commit:
        return 0

    kind = kind_in(command)
    if kind:
        return block(f"Commit stopped: this command has what looks like {kind} in it. Take it out, then commit again.")

    before, options, after = command[:commit.start()], commit.group(1), command[commit.end():]
    folder, before = commit_folder(event.get("cwd") or ".", before, options)
    if FORCED_ADD.search(before):
        raise ValueError
    # This runs before the command does, so a `git add` in the same command
    # hasn't staged anything yet. Then check every change that it could add too.
    texts = list(added_lines(folder, "--cached"))
    if before.strip() or not STAGED_ONLY.fullmatch(after):
        texts += [*added_lines(folder, "HEAD"), *new_files(folder)]
    for name, text in texts:
        kind = kind_in(text)
        if kind:
            return block(f"Commit stopped: {name} has what looks like {kind}. Take it out and run git add, then run "
                         "git commit on its own. If that file isn't part of this commit, leave it unstaged.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        # Exit code 1 would let the commit through, so block on purpose.
        sys.exit(block(f"Commit stopped: could not check it for credentials ({type(exc).__name__}). "
                       "Go to the repo's folder, run git add, then run git commit -m on its own."))
