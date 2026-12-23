"""Set up your team's fork of the class repo for Week 3.

    python setup/team_fork.py create LOGIN [LOGIN ...]   # Day 9, the fork owner: list your teammates
    python setup/team_fork.py join FORK_OWNER            # Day 9, everyone else
    python setup/team_fork.py day 10                     # Day 10, one person per team
    python setup/team_fork.py day 11                     # Day 11, one person per team

LOGIN and FORK_OWNER are GitHub usernames. Every command is safe to run again: it does
only what is still missing. Exits 0 when the setup is done, and 1 when something needs
fixing; the Fix line says what to do.
"""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
ISSUES = ROOT / "setup" / "issues"
SHARED = "BIWizzard/northfield-cold-chain"
WAIT_TRIES = 24
WAIT_SECONDS = 5

LOGIN = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}"
SLUG = rf"{LOGIN}/[A-Za-z0-9._-]+"
GITHUB_URL = re.compile(r"(?:https://(?:[^/@]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)"
                        rf"({SLUG}?)(?:\.git)?/?", re.IGNORECASE)

RETRY_FIX = "Check your connection and run `gh auth status`, then run this command again."
FACILITATOR_FIX = "Tell your facilitator."
SIGN_IN = ("Run `gh auth setup-git`. If you use SSH, run `ssh -T git@github.com` instead "
           "and fix any error it shows.")
WORKFLOW_FIX = ("Run `gh auth refresh -h github.com -s workflow`, then `gh auth setup-git`, "
                "then run this command again.")


class SetupError(Exception):
    """The setup can't continue; `fix` says what to do about it."""

    def __init__(self, problem: str, fix: str) -> None:
        super().__init__(problem)
        self.problem = problem
        self.fix = fix


def run(args: list[str], input: str | None = None, fix: str = RETRY_FIX, ok: tuple[int, ...] = (0,)) -> str:
    """Run one command and return its stdout. Any exit code not in `ok` is a SetupError."""
    stdin = {"stdin": subprocess.DEVNULL} if input is None else {"input": input}
    try:
        result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", **stdin,
                                env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GH_PROMPT_DISABLED": "1"})
    except FileNotFoundError as error:
        raise SetupError(f"{args[0]} was not found.",
                         f"Install {args[0]}, open a new terminal, then run this command again.") from error
    if result.returncode not in ok:
        raise SetupError(f"{' '.join(args[:2])} failed: {result.stderr.strip()}", fix)
    return result.stdout


def api(path: str, method: str = "GET", fix: str = RETRY_FIX, missing_ok: bool = False) -> dict | list | None:
    """Call the GitHub API. With `missing_ok`, a 404 returns None."""
    try:
        reply = run(["gh", "api", "--method", method, path], fix=fix)
    except SetupError as error:
        if missing_ok and "HTTP 404" in error.problem:
            return None
        raise
    return json.loads(reply) if reply.strip() else {}


def heads(remote: str) -> set[str]:
    """The branch names in a remote, given by name or URL."""
    lines = run(["git", "ls-remote", "--heads", remote]).splitlines()
    return {line.split("\t")[1].removeprefix("refs/heads/") for line in lines}


def push(remote: str, *args: str, fix: str) -> None:
    try:
        run(["git", "push", remote, *args], fix=fix)
    except SetupError as error:
        if "workflow" in error.problem:
            error.fix = WORKFLOW_FIX
        raise


def remotes() -> dict[str, str]:
    """Each remote's URL as written in the config. `git remote get-url` would rewrite it."""
    lines = run(["git", "config", "--get-regexp", r"^remote\..*\.url$"], ok=(0, 1)).splitlines()
    found = {}
    for line in lines:
        key, _, url = line.partition(" ")
        found[key.removeprefix("remote.").removesuffix(".url")] = url
    return found


def slug_from_url(url: str) -> str | None:
    """OWNER/NAME, or None if the URL isn't a GitHub repo."""
    match = GITHUB_URL.fullmatch(url)
    return match and match[1]


def same(first: str | None, second: str) -> bool:
    """Compare logins or repo names. GitHub ignores case in both."""
    return first is not None and first.lower() == second.lower()


def read_issue(path: Path) -> tuple[str, str]:
    """An issue file's title (its first line, after `# `) and body."""
    title, _, body = path.read_text(encoding="utf-8").partition("\n")
    if not title.startswith("# "):
        raise SetupError(f"{path.name} in {path.parent.name} doesn't start with a `# ` title line.", FACILITATOR_FIX)
    return title[2:].strip(), body.strip()


def check_login(login: str) -> None:
    if "_" in login:
        raise SetupError(f"A company manages the GitHub account {login}, so it can't be used here.",
                         "Use a personal account, then run this command again.")
    if not re.fullmatch(LOGIN, login):
        raise SetupError(f"{login} is not a GitHub username.", "Check the spelling, then run this command again.")


def check_slug(slug: str) -> str:
    if not re.fullmatch(SLUG, slug):
        raise SetupError(f"GitHub returned a repo name this script can't use: {slug}", FACILITATOR_FIX)
    return slug


def check_account() -> str:
    """The signed-in login."""
    me = api("user", fix="Check your connection, run `gh auth login`, then run this command again.")["login"]
    check_login(me)
    return me


def check_origin() -> None:
    """Stop unless `origin` is the class repo, and print the commands that fix it."""
    urls = remotes()
    if same(slug_from_url(urls.get("origin", "")), SHARED):
        return
    steps = []
    if "origin" in urls:
        steps.append(f"`git remote rename origin {'myfork-old' if 'myfork' in urls else 'myfork'}`")
    shared = [name for name, url in urls.items() if same(slug_from_url(url), SHARED)]
    if shared:
        steps.append(f"`git remote rename {shared[0]} origin`")
    else:
        steps.append(f"`git remote add origin https://github.com/{SHARED}.git`")
    raise SetupError("The remote named origin is not the class repo.",
                     f"Run {', then '.join(steps)}, then run this command again.")


def fork_url(slug: str) -> str:
    """The fork's address, in the same form (HTTPS or SSH) as `origin`."""
    if remotes()["origin"].lower().startswith("https://"):
        return f"https://github.com/{slug}.git"
    return f"git@github.com:{slug}.git"


def fetch_shared(source: str) -> None:
    """Fetch a class repo branch, or stop if it isn't published yet."""
    if source not in heads("origin"):
        raise SetupError(f"The class repo doesn't have the branch {source} yet.", FACILITATOR_FIX)
    run(["git", "fetch", "origin", f"+refs/heads/{source}:refs/remotes/origin/{source}"])


def push_shared(url: str, source: str, target: str) -> None:
    """Create the team branch `target` from the class branch `source`. Never move it."""
    already = f"Branch {target} is already there."
    if target in heads(url):
        print(already)
        return
    try:
        # The empty value after the colon means "this branch must not exist yet". Git then
        # refuses the push even if a teammate creates the branch at the same moment.
        push(url, f"--force-with-lease=refs/heads/{target}:",
             f"refs/remotes/origin/{source}:refs/heads/{target}",
             fix=f"{SIGN_IN} Then run this command again.")
    except SetupError:
        if target not in heads(url):
            raise
        print(already)
        return
    print(f"Created branch {target}.")


def apply_settings(slug: str, branch: str | None) -> None:
    """Turn on issues and set the default branch, or list what the owner must do."""
    repo = api(f"repos/{slug}")
    edits = []
    if not repo["has_issues"]:
        edits.append(["--enable-issues"])
    if branch and repo["default_branch"] != branch:
        edits.append(["--default-branch", branch])
    commands = [["gh", "repo", "edit", slug, *edit] for edit in edits]
    if commands and not repo["permissions"]["admin"]:
        print("The fork owner still needs to:")
        for command in commands:
            print(f"  {' '.join(command)}")
        return
    for command in commands:
        run(command)


def issue_files(folder: str) -> list[Path]:
    return sorted((ISSUES / folder).glob("*.md"))


def set_name(folder: str) -> str:
    """`lab-21` is Lab 21."""
    return folder.replace("-", " ").capitalize()


def add_issues(slug: str, name: str, paths: list[Path]) -> list[str]:
    """Create the issues whose titles aren't in the fork yet. Returns the URL of every one."""
    listed = json.loads(run(["gh", "issue", "list", "--repo", slug, "--state", "all", "--limit", "1000",
                             "--json", "title,url"]))
    existing = {issue["title"]: issue["url"] for issue in listed}
    urls = []
    added = 0
    for title, body in [read_issue(path) for path in paths]:
        if title in existing:
            urls.append(existing[title])
            continue
        urls.append(run(["gh", "issue", "create", "--repo", slug, "--title", title, "--body-file", "-"],
                        input=body).strip())
        added += 1
    print(f"{name} issues: {added} added, {len(urls) - added} already there.")
    return urls


def set_team_remote(slug: str) -> None:
    """Make `team` point to the fork, reusing a remote that already does."""
    urls = remotes()
    if same(slug_from_url(urls.get("team", "")), slug):
        return
    if "team" in urls:
        run(["git", "remote", "set-url", "team", fork_url(slug)])
        return
    for name, url in urls.items():
        if name != "origin" and same(slug_from_url(url), slug):
            run(["git", "remote", "rename", name, "team"])
            return
    run(["git", "remote", "add", "team", fork_url(slug)])


def connect(slug: str, me: str) -> None:
    """Connect this clone to the fork, and prove it with a test push."""
    set_team_remote(slug)
    run(["git", "config", "remote.pushDefault", "team"])
    run(["git", "config", "checkout.defaultRemote", "origin"])
    run(["gh", "repo", "set-default", slug])
    if "w3-team" not in heads("team"):
        raise SetupError("The fork doesn't have the branch w3-team yet.",
                         "Wait until the fork owner sees the two links, then run this command again.")
    run(["git", "fetch", "--prune", "team"])

    owner = slug.split("/")[0]
    if same(owner, me):
        fix = f"{SIGN_IN} Then run `create` again with the same logins."
    else:
        fix = (f"Open https://github.com/{slug}/invitations and accept the invitation. "
               f"If you already accepted it, run `gh auth setup-git`. If you use SSH, run "
               f"`ssh -T git@github.com` instead and fix any error it shows. "
               f"Then run `python setup/team_fork.py join {owner}` again.")
    push("team", f"refs/remotes/team/w3-team:refs/heads/setup-{me}", fix=fix)
    push("team", "--delete", f"setup-{me}", fix="Run this command again.")
    print("Team setup is ready.")


def check_teammates(logins: list[str], me: str) -> list[str]:
    """The teammates to invite, without duplicates or `me`. Stops if any isn't a person on GitHub."""
    teammates = list({login.lower(): login for login in logins if not same(login, me)}.values())
    unknown = []
    for login in teammates:
        user = api(f"users/{login}", missing_ok=True)
        if user is None or user["type"] != "User":
            unknown.append(login)
    if unknown:
        raise SetupError(f"Not a person's GitHub account: {', '.join(unknown)}",
                         "Check the spelling with your teammates, then run this command again.")
    return teammates


def make_fork() -> str:
    """Make the fork, or find the one this account already has."""
    fork = api(f"repos/{SHARED}/forks", "POST")
    slug = check_slug(fork["full_name"])
    if not same((fork.get("parent") or {}).get("full_name"), SHARED):
        raise SetupError(f"{slug} is not a fork of {SHARED}, so this account can't own the team's fork.",
                         "The next person on the team list becomes the fork owner and runs `create`.")
    return slug


def wait_for_fork(url: str) -> None:
    """GitHub makes a fork in the background, so Git can't use it straight away."""
    print("Waiting for the fork to be ready...")
    for _ in range(WAIT_TRIES):
        try:
            branches = heads(url)
        except SetupError:
            branches = set()
        if branches:
            return
        time.sleep(WAIT_SECONDS)
    raise SetupError("The fork isn't ready yet.", "Wait a minute, then run `create` again with the same logins.")


def invite(slug: str, teammates: list[str]) -> None:
    """Invite everyone who isn't in the fork and has no open invitation."""
    known = {person["login"].lower() for person in api(f"repos/{slug}/collaborators?per_page=100")}
    # GitHub returns a null invitee for an invitation sent by email.
    known |= {item["invitee"]["login"].lower() for item in api(f"repos/{slug}/invitations?per_page=100")
              if item["invitee"] and not item["expired"]}
    for login in teammates:
        if login.lower() in known:
            print(f"{login} is already invited.")
        else:
            api(f"repos/{slug}/collaborators/{login}", "PUT")
            print(f"Invited {login}.")


def create(logins: list[str], me: str) -> None:
    teammates = check_teammates(logins, me)
    fetch_shared("w3-start")
    slug = make_fork()
    url = fork_url(slug)
    wait_for_fork(url)
    apply_settings(slug, None)
    push_shared(url, "w3-start", "w3-team")
    # After Day 11 the default is w3-team-app, and a late `create` must not undo that.
    if "w3-team-app" not in heads(url):
        apply_settings(slug, "w3-team")
    invite(slug, teammates)
    help_url = add_issues(slug, "Help", [ISSUES / "help.md"])[0]
    print("Send these two links to your team:")
    print(f"  Invitation: https://github.com/{slug}/invitations")
    print(f"  Help issue: {help_url}")
    for folder in ("lab-21", "lab-22"):
        paths = issue_files(folder)
        if paths:
            add_issues(slug, set_name(folder), paths)
        else:
            print(f"Not added: {set_name(folder)} issues (none in setup/issues/{folder}). Tell your facilitator.")
    connect(slug, me)


def join(owner: str, me: str) -> None:
    fix = "Check your connection and the spelling of the fork owner's login, then run this command again."
    forks = json.loads(run(["gh", "repo", "list", owner, "--fork", "--limit", "1000",
                            "--json", "nameWithOwner,parent"], fix=fix))
    for fork in forks:
        parent = fork["parent"]
        if parent and same(f"{parent['owner']['login']}/{parent['name']}", SHARED):
            connect(check_slug(fork["nameWithOwner"]), me)
            return
    raise SetupError(f"{owner} has no fork of {SHARED}.", fix)


def day(number: str) -> None:
    slug = slug_from_url(remotes().get("team", ""))
    if slug is None or same(slug, SHARED):
        raise SetupError("This clone isn't connected to your team's fork.",
                         "Run `python setup/team_fork.py join FORK_OWNER`, then run this command again.")
    repo = api(f"repos/{slug}", missing_ok=True)
    if repo is None or not repo["permissions"]["push"]:
        raise SetupError(f"You can't change {slug} yet.",
                         f"Open https://github.com/{slug}/invitations and accept the invitation, "
                         "then run this command again.")
    if number == "10":
        folder = "lab-23"
        apply_settings(slug, None)
    else:
        folder = "module-10"
        fetch_shared("m9-solution")
        push_shared(fork_url(slug), "m9-solution", "w3-team-app")
        apply_settings(slug, "w3-team-app")
    paths = issue_files(folder)
    if paths:
        add_issues(slug, set_name(folder), paths)
    if number == "10":
        print(f"The fork owner turns on Actions here: https://github.com/{slug}/actions")
    if not paths:
        raise SetupError(f"No {set_name(folder)} issues were added: there are none in setup/issues/{folder}.",
                         FACILITATOR_FIX)
    print(f"Day {number} setup is done.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("create", help="make the team's fork and invite your teammates")
    command.add_argument("logins", nargs="+", metavar="LOGIN", help="a teammate's GitHub username")
    command = commands.add_parser("join", help="connect this clone to your team's fork")
    command.add_argument("fork_owner", metavar="FORK_OWNER", help="the fork owner's GitHub username")
    command = commands.add_parser("day", help="add the Day 10 or Day 11 setup to the fork")
    command.add_argument("number", choices=["10", "11"])
    options = parser.parse_args(argv)
    try:
        if options.command == "create":
            logins = options.logins
        elif options.command == "join":
            logins = [options.fork_owner]
        else:
            logins = []
        for login in logins:
            check_login(login)
        me = check_account()
        check_origin()
        if options.command == "create":
            create(logins, me)
        elif options.command == "join":
            join(options.fork_owner, me)
        else:
            day(options.number)
    except SetupError as error:
        # Messages from git and gh can hold characters that a Windows terminal can't print.
        for line in (f"FAIL  {error.problem}", f"      Fix: {error.fix}"):
            print(line.encode("ascii", "replace").decode("ascii"))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
