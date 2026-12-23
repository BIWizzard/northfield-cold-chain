"""Tests for the Week 3 team setup script, setup/team_fork.py.

No test contacts GitHub. Git runs for real, but a temporary global config sends every
GitHub address to a temporary folder, and GIT_ALLOW_PROTOCOL refuses any other address.
Commands that start with `gh` go to FakeGitHub.
"""

import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "setup" / "team_fork.py"
SHARED = "BIWizzard/northfield-cold-chain"
FORK = "owner-one/northfield-cold-chain"
READY = "Team setup is ready."
REAL_RUN = subprocess.run
GIT_FOLDER = TEMPLATE = None  # set by setUpModule
CREATED = None  # set by start_after_create

REFUSE = "exit 1"
REFUSE_WORKFLOW = "echo 'refusing to update workflow validate.yml without scope' >&2\nexit 1"
REFUSE_DELETE = ("while read old new ref; do\n"
                 "  case \"$new\" in *[!0]*) ;; *) exit 1 ;; esac\n"
                 "done")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


team_fork = load("team_fork", SCRIPT)


def git(repo, *args):
    return REAL_RUN(["git", "-C", str(repo), *args], check=True, capture_output=True,
                    text=True, encoding="utf-8").stdout.strip()


def git_environment(folder):
    """Environment variables that keep Git inside `folder`, away from the real config and GitHub."""
    config = folder / "gitconfig"
    config.write_text(f"""[user]
    name = Test
    email = test@example.com
[url "{(folder / "github").as_uri()}/"]
    insteadOf = https://github.com/
    insteadOf = git@github.com:
# These repos are tiny, so skip the hook samples and the automatic cleanup. That saves time.
[init]
    templateDir =
[gc]
    auto = 0
[maintenance]
    auto = false
""", encoding="utf-8")
    return {"GIT_CONFIG_GLOBAL": str(config), "GIT_CONFIG_NOSYSTEM": "1", "GIT_ALLOW_PROTOCOL": "file",
            # On Windows, the git on PATH is a wrapper that starts this one. Skipping it saves time.
            "PATH": GIT_FOLDER + os.pathsep + os.environ["PATH"]}


def setUpModule():
    """Build the shared repo and its clone once. Each test copies them, which is much faster."""
    global GIT_FOLDER, TEMPLATE
    GIT_FOLDER = git(ROOT, "--exec-path")
    folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    unittest.addModuleCleanup(folder.cleanup)
    tmp = Path(folder.name).resolve()
    TEMPLATE = tmp / "template"
    shared = TEMPLATE / "github" / f"{SHARED}.git"
    clone = TEMPLATE / "clone"
    work = tmp / "work"
    with mock.patch.dict(os.environ, git_environment(tmp)):
        git(tmp, "init", "-q", "-b", "main", str(work))
        git(work, "commit", "-q", "--allow-empty", "-m", "main")
        for branch in ("w3-start", "m9-solution"):
            git(work, "checkout", "-q", "-b", branch, "main")
            git(work, "commit", "-q", "--allow-empty", "-m", branch)
        git(work, "checkout", "-q", "main")
        git(tmp, "clone", "-q", "--bare", str(work), str(shared))
        git(tmp, "clone", "-q", str(shared), str(clone))
        git(clone, "remote", "set-url", "origin", f"https://github.com/{SHARED}.git")


class FakeGitHub:
    """Answers the `gh` commands the script uses, and logs the ones that change something."""

    def __init__(self, folder):
        self.folder = folder
        self.me = "owner-one"
        self.users = {"owner-one": "User", "mate-two": "User", "mate-three": "User",
                      "mate-four": "User", "some-org": "Organization"}
        self.repos = {}
        self.changes = []
        self.default_repo = None
        self.installed = True
        self.fork_is_ready = True
        self.failure = None  # (start of the command, stderr)
        self.before_issue = lambda title: None

    def path(self, slug):
        return self.folder / f"{slug}.git"

    def add_fork(self, slug=FORK, parent=SHARED, only_main=False):
        if self.fork_is_ready:
            shutil.copytree(self.path(SHARED), self.path(slug))
            if only_main:
                git(self.path(slug), "branch", "-D", "w3-start", "m9-solution")
        self.repos[slug] = {"full_name": slug, "parent": {"full_name": parent}, "has_issues": False,
                            "default_branch": "main", "collaborators": [slug.split("/")[0]],
                            "invitations": [], "issues": []}
        return self.repos[slug]

    def run(self, args, stdin):
        if not self.installed:
            raise FileNotFoundError("gh")
        if self.failure and " ".join(args).startswith(self.failure[0]):
            return subprocess.CompletedProcess(args, 1, "", self.failure[1])
        reply = self.answer(args[1:], stdin)
        if reply is None:
            return subprocess.CompletedProcess(args, 1, "", "gh: Not Found (HTTP 404)")
        return subprocess.CompletedProcess(args, 0, reply if isinstance(reply, str) else json.dumps(reply), "")

    def answer(self, args, stdin):
        match args:
            case ["api", "--method", method, path]:
                return self.api(method, path)
            case ["repo", "list", owner, "--fork", "--limit", "1000", "--json", "nameWithOwner,parent"]:
                if owner not in self.users:
                    return None
                forks = [repo for slug, repo in self.repos.items() if slug.startswith(f"{owner}/")]
                return [{"nameWithOwner": repo["full_name"], "parent": self.list_parent(repo)} for repo in forks]
            case ["repo", "set-default", slug]:
                self.default_repo = slug
                return ""
            case ["repo", "edit", slug, "--enable-issues"]:
                self.repos[slug]["has_issues"] = True
            case ["repo", "edit", slug, "--default-branch", branch]:
                self.repos[slug]["default_branch"] = branch
            case ["issue", "list", "--repo", slug, "--state", "all", "--limit", "1000", "--json", "title,url"]:
                return [{"title": issue["title"], "url": issue["url"]} for issue in self.repos[slug]["issues"]]
            case ["issue", "create", "--repo", slug, "--title", title, "--body-file", "-"]:
                self.before_issue(title)
                issues = self.repos[slug]["issues"]
                url = f"https://github.com/{slug}/issues/{len(issues) + 1}"
                issues.append({"title": title, "url": url, "body": stdin})
                self.changes.append(args)
                return url + "\n"
            case _:
                raise AssertionError(f"unexpected gh command: {args}")
        self.changes.append(args)
        return ""

    @staticmethod
    def list_parent(repo):
        owner, name = repo["parent"]["full_name"].split("/")
        return {"name": name, "owner": {"login": owner}}

    def api(self, method, path):
        parts = path.split("?")[0].split("/")
        if (method, path) == ("GET", "user"):
            return {"login": self.me}
        if method == "GET" and parts[0] == "users":
            kind = self.users.get(parts[1])
            return kind and {"login": parts[1], "type": kind}
        if (method, path) == ("POST", f"repos/{SHARED}/forks"):
            for slug, repo in self.repos.items():
                if slug.startswith(f"{self.me}/"):
                    return repo
            self.changes.append(["fork"])
            return self.add_fork(f"{self.me}/northfield-cold-chain")
        repo = self.repos.get("/".join(parts[1:3]))
        if repo is None:
            return None
        match (method, parts[3:]):
            case ("GET", []):
                return {**repo, "permissions": {"admin": parts[1] == self.me,
                                                "push": self.me in repo["collaborators"]}}
            case ("GET", ["collaborators"]):
                return [{"login": login} for login in repo["collaborators"]]
            case ("GET", ["invitations"]):
                return repo["invitations"]
            case ("PUT", ["collaborators", login]):
                repo["invitations"] = [item for item in repo["invitations"]
                                       if not item["invitee"] or item["invitee"]["login"] != login]
                repo["invitations"].append({"invitee": {"login": login}, "expired": False})
                self.changes.append(["invite", login])
                return ""
        raise AssertionError(f"unexpected gh api call: {method} {path}")


class TeamForkTestCase(unittest.TestCase):
    """A shared repo, a participant's clone of it, and a fake GitHub."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.start_from(TEMPLATE)

        self.issues = self.tmp / "issues"
        self.write_issue("help.md", "[Help] Ask for help here")
        for name in ("lab-21/01.md", "lab-21/02.md", "lab-22/01.md", "lab-22/02.md"):
            self.write_issue(name, f"Issue {name}")

        self.commands = []
        self.out = io.StringIO()
        self.patch(mock.patch.object(subprocess, "run", self.fake_run))
        for name, value in (("ISSUES", self.issues), ("WAIT_SECONDS", 0), ("WAIT_TRIES", 2)):
            self.patch(mock.patch.object(team_fork, name, value))

    def start_from(self, template):
        """Work in a new copy of `template`, with a fake GitHub that has no forks yet."""
        folder = self.tmp / template.name
        shutil.copytree(template, folder)
        self.patch(mock.patch.dict(os.environ, git_environment(folder)))
        self.github = FakeGitHub(folder / "github")
        self.shared = self.github.path(SHARED)
        self.clone = folder / "clone"
        self.patch(mock.patch.object(team_fork, "ROOT", self.clone))

    def patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_run(self, args, **options):
        self.commands.append(args)
        if args[0] == "gh":
            return self.github.run(args, options.get("input"))
        return REAL_RUN(args, **options)

    def write_issue(self, name, title):
        path = self.issues / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# {title}\n\nBody of {title}\n", encoding="utf-8")

    def refuse_pushes(self, body, slug=FORK):
        """Add a hook that refuses pushes. It needs LF line endings, also on Windows."""
        hook = self.github.path(slug) / "hooks" / "pre-receive"
        hook.parent.mkdir(exist_ok=True)
        with hook.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(f"#!/bin/sh\n{body}\n")
        hook.chmod(0o755)

    def script(self, *args, code=0):
        """Run the script, check its exit code, and return what it printed."""
        self.out = io.StringIO()
        with contextlib.redirect_stdout(self.out):
            result = team_fork.main(list(args))
        output = self.out.getvalue()
        self.assertEqual(result, code, output)
        if code:
            self.assertIn("FAIL  ", output)
            self.assertIn("      Fix: ", output)
            self.assertNotIn(READY, output)
        return output

    def fix(self, output):
        return output.split("      Fix: ")[1]

    def last_line(self, output):
        return output.splitlines()[-1]

    def branches(self, slug=FORK):
        lines = git(self.github.path(slug), "for-each-ref", "--format=%(refname:short) %(objectname)",
                    "refs/heads").splitlines()
        return dict(line.split() for line in lines)

    def config(self, name):
        return git(self.clone, "config", name)

    def titles(self, slug=FORK):
        return [issue["title"] for issue in self.github.repos[slug]["issues"]]

    def invited(self, slug=FORK):
        return [item["invitee"]["login"] for item in self.github.repos[slug]["invitations"] if item["invitee"]]

    def state(self):
        """Everything a second run must leave alone."""
        return (self.branches(), (self.clone / ".git" / "config").read_text(encoding="utf-8"),
                copy.deepcopy(self.github.repos), list(self.github.changes))

    def team_fork_exists(self, me="owner-one"):
        """A fork that `create` has set up, seen by `me`, who has accepted the invitation."""
        repo = self.github.add_fork()
        repo.update(has_issues=True, default_branch="w3-team")
        git(self.github.path(FORK), "branch", "w3-team", "w3-start")
        self.github.me = me
        if me not in repo["collaborators"]:
            repo["collaborators"].append(me)
        return repo

    def add_team_remote(self, slug=FORK):
        git(self.clone, "remote", "add", "team", f"https://github.com/{slug}.git")


class CreateTest(TeamForkTestCase):
    def create(self, *logins, code=0):
        return self.script("create", *(logins or ("mate-two", "mate-three")), code=code)

    def start_after_create(self):
        """Start from a copy of what one real `create` left behind. The first test to need it runs it."""
        global CREATED
        if CREATED is None:
            self.create()
            folder = TEMPLATE.parent / "created"
            for name in ("github", "clone"):
                shutil.copytree(self.clone.parent / name, folder / name)
            CREATED = folder, self.github.repos, self.github.changes
        folder, repos, changes = CREATED
        self.start_from(folder)
        self.github.repos, self.github.changes = copy.deepcopy((repos, changes))

    def test_create_sets_up_the_fork(self):
        output = self.create()
        repo = self.github.repos[FORK]
        self.assertTrue(repo["has_issues"])
        self.assertEqual(repo["default_branch"], "w3-team")
        self.assertEqual(self.branches()["w3-team"], git(self.shared, "rev-parse", "w3-start"))
        self.assertEqual(self.invited(), ["mate-two", "mate-three"])
        self.assertEqual(self.titles(), ["[Help] Ask for help here", "Issue lab-21/01.md", "Issue lab-21/02.md",
                                         "Issue lab-22/01.md", "Issue lab-22/02.md"])
        self.assertIn("Body of Issue lab-21/01.md", repo["issues"][1]["body"])
        self.assertFalse([name for name in self.branches() if name.startswith("setup-")])
        self.assertEqual(self.last_line(output), READY)

    def test_links_are_printed_before_lab_issues(self):
        printed = {}
        self.github.before_issue = lambda title: printed.setdefault(title, self.out.getvalue())
        self.create()
        before_lab = printed["Issue lab-21/01.md"]
        self.assertIn(f"https://github.com/{FORK}/invitations", before_lab)
        self.assertIn(f"https://github.com/{FORK}/issues/1", before_lab)

    def test_second_run_changes_nothing(self):
        self.start_after_create()
        before = self.state()
        self.assertEqual(self.last_line(self.create()), READY)
        self.assertEqual(self.state(), before)

    def test_existing_branch_is_never_moved(self):
        self.start_after_create()
        fork = self.github.path(FORK)
        commit = git(fork, "commit-tree", "-p", "w3-team", "-m", "team work", "w3-team^{tree}")
        git(fork, "update-ref", "refs/heads/w3-team", commit)
        self.create()
        self.assertEqual(self.branches()["w3-team"], commit)

    def test_rerun_with_a_new_login_invites_only_that_person(self):
        self.start_after_create()
        self.github.repos[FORK]["invitations"].append({"invitee": None, "expired": False})
        self.github.changes.clear()
        self.create("mate-two", "mate-three", "mate-four")
        self.assertEqual(self.github.changes, [["invite", "mate-four"]])

    def test_rerun_after_day_11_keeps_the_default_branch(self):
        self.start_after_create()
        self.write_issue("module-10/01.md", "App issue")
        self.script("day", "11")
        self.create()
        self.assertEqual(self.github.repos[FORK]["default_branch"], "w3-team-app")

    def test_existing_fork_with_only_main_and_another_name(self):
        slug = "owner-one/my-cold-chain"
        self.github.add_fork(slug, only_main=True)
        self.assertEqual(list(self.branches(slug)), ["main"])
        self.create()
        self.assertEqual(self.branches(slug)["w3-team"], git(self.shared, "rev-parse", "w3-start"))
        self.assertEqual(self.config("remote.team.url"), f"https://github.com/{slug}.git")

    def test_remote_that_points_to_the_fork_is_renamed(self):
        git(self.clone, "remote", "add", "myfork", f"https://github.com/{FORK}")
        self.create()
        self.assertEqual(git(self.clone, "remote").splitlines(), ["origin", "team"])

    def test_missing_lab_22_is_reported(self):
        shutil.rmtree(self.issues / "lab-22")
        output = self.create()
        self.assertIn("Not added: Lab 22 issues (none in setup/issues/lab-22). Tell your facilitator.", output)
        self.assertEqual(self.last_line(output), READY)

    def test_expired_invitation_is_sent_again(self):
        self.start_after_create()
        self.github.repos[FORK]["invitations"][0]["expired"] = True
        self.github.changes.clear()
        self.create("mate-two")
        self.assertEqual(self.github.changes, [["invite", "mate-two"]])

    def test_fork_of_another_repo_is_refused(self):
        self.github.add_fork(parent="someone/northfield-cold-chain")
        before = self.branches()
        self.assertIn("next person", self.fix(self.create(code=1)))
        self.assertEqual(self.branches(), before)
        self.assertEqual(self.github.changes, [])

    def test_fork_that_never_becomes_ready(self):
        self.github.fork_is_ready = False
        fix = self.fix(self.create(code=1))
        self.assertIn("Wait a minute", fix)
        self.assertIn("run `create` again", fix)

    def test_missing_w3_start_stops_before_the_fork(self):
        git(self.shared, "branch", "-D", "w3-start")
        self.assertIn("tell your facilitator", self.create(code=1).lower())
        self.assertEqual(self.github.changes, [])

    def test_refused_shared_push_prints_the_sign_in_fix(self):
        self.github.add_fork(only_main=True)
        for hook, workflow in ((REFUSE, False), (REFUSE_WORKFLOW, True)):
            with self.subTest(workflow=workflow):
                self.refuse_pushes(hook)
                fix = self.fix(self.create(code=1))
                self.assertIn("gh auth setup-git", fix)
                self.assertEqual("gh auth refresh -h github.com -s workflow" in fix, workflow)

    def test_refused_setup_push_gives_the_owner_fix(self):
        self.team_fork_exists()
        self.refuse_pushes(REFUSE)
        fix = self.fix(self.create(code=1))
        self.assertIn("gh auth setup-git", fix)
        self.assertIn("run `create` again", fix)
        self.assertNotIn("accept the invitation", fix)

    def test_branch_created_at_the_same_moment(self):
        git(self.clone, "fetch", "-q", "origin", "+refs/heads/w3-start:refs/remotes/origin/w3-start")
        self.github.add_fork()
        git(self.github.path(FORK), "branch", "w3-team", "w3-start~1")
        before = self.branches()["w3-team"]
        real_heads = team_fork.heads
        calls = []

        def heads(remote):
            calls.append(remote)
            found = real_heads(remote)
            return found - {"w3-team"} if len(calls) == 1 else found

        with mock.patch.object(team_fork, "heads", heads), contextlib.redirect_stdout(self.out):
            team_fork.push_shared(f"https://github.com/{FORK}.git", "w3-start", "w3-team")
        self.assertTrue([args for args in self.commands if args[:2] == ["git", "push"]])
        self.assertEqual(self.branches()["w3-team"], before)

    def test_failed_command_stops_the_script(self):
        self.github.failure = ("gh issue create", "caf\u00e9 is closed")
        output = self.create(code=1)
        self.assertIn("FAIL  gh issue failed: caf? is closed", output)
        self.assertTrue(output.isascii())

    def test_issue_file_without_a_title(self):
        (self.issues / "lab-21" / "02.md").write_text("No title\n", encoding="utf-8")
        self.assertIn("02.md", self.create(code=1))
        self.assertEqual(self.titles(), ["[Help] Ask for help here"])


class JoinTest(TeamForkTestCase):
    def join(self, owner="owner-one", code=0):
        return self.script("join", owner, code=code)

    def test_join_connects_the_clone(self):
        self.team_fork_exists("mate-two")
        self.assertEqual(self.last_line(self.join()), READY)
        self.assertEqual(self.config("remote.team.url"), f"https://github.com/{FORK}.git")
        self.assertEqual(self.config("remote.pushDefault"), "team")
        self.assertEqual(self.config("checkout.defaultRemote"), "origin")
        self.assertEqual(self.github.default_repo, FORK)
        self.assertNotIn("setup-mate-two", self.branches())

    def test_join_points_team_at_a_new_owner(self):
        self.team_fork_exists("mate-two")
        self.add_team_remote("mate-three/northfield-cold-chain")
        self.join()
        self.assertEqual(self.config("remote.team.url"), f"https://github.com/{FORK}.git")

    def test_refused_push_says_accept_the_invitation(self):
        self.team_fork_exists("mate-two")
        self.refuse_pushes(REFUSE)
        fix = self.fix(self.join(code=1))
        self.assertIn(f"https://github.com/{FORK}/invitations", fix)
        self.assertIn("python setup/team_fork.py join owner-one", fix)

    def test_join_before_the_branch_exists(self):
        self.team_fork_exists("mate-two")
        git(self.github.path(FORK), "branch", "-D", "w3-team")
        self.assertIn("Wait", self.fix(self.join(code=1)))

    def test_join_unknown_owner(self):
        for owner in ("nobody", "mate-three"):
            with self.subTest(owner=owner):
                self.assertIn("spelling", self.fix(self.join(owner, code=1)))

    def test_failed_delete_says_run_it_again(self):
        self.team_fork_exists("mate-two")
        self.refuse_pushes(REFUSE_DELETE)
        fix = self.fix(self.join(code=1))
        self.assertIn("setup-mate-two", self.branches())
        self.assertIn("un this command again", fix)
        self.assertNotIn("invitation", fix)

    def test_ssh_origin_gives_an_ssh_team_address(self):
        self.team_fork_exists("mate-two")
        git(self.clone, "remote", "set-url", "origin", f"git@github.com:{SHARED}.git")
        self.join()
        self.assertEqual(self.config("remote.team.url"), f"git@github.com:{FORK}.git")

    def test_slug_from_url(self):
        for start in ("https://github.com/", "https://mate-two@github.com/", "git@github.com:",
                      "ssh://git@github.com/"):
            for end in ("", ".git", "/", ".git/"):
                with self.subTest(start=start, end=end):
                    self.assertEqual(team_fork.slug_from_url(start + FORK + end), FORK)
        with self.subTest("another site"):
            self.assertIsNone(team_fork.slug_from_url(f"https://example.com/{FORK}.git"))


class DayTest(TeamForkTestCase):
    def test_day_10_adds_issues_and_prints_the_actions_link(self):
        self.team_fork_exists("mate-two")
        self.add_team_remote()
        self.write_issue("lab-23/01.md", "Flaw one")
        output = self.script("day", "10")
        self.assertEqual(self.titles(), ["Flaw one"])
        self.assertIn(f"https://github.com/{FORK}/actions", output)
        self.assertEqual(self.last_line(output), "Day 10 setup is done.")

    def test_day_without_issues_fails_and_names_the_folder(self):
        self.team_fork_exists()
        self.add_team_remote()
        with self.subTest(day=10):
            output = self.script("day", "10", code=1)
            self.assertIn("setup/issues/lab-23", output)
            self.assertIn(f"https://github.com/{FORK}/actions", output)
        with self.subTest(day=11):
            self.assertIn("setup/issues/module-10", self.script("day", "11", code=1))
            self.assertIn("w3-team-app", self.branches())

    def test_day_11_creates_the_app_branch(self):
        self.team_fork_exists()
        self.add_team_remote()
        self.write_issue("module-10/01.md", "App issue")
        self.assertEqual(self.last_line(self.script("day", "11")), "Day 11 setup is done.")
        self.assertEqual(self.branches()["w3-team-app"], git(self.shared, "rev-parse", "m9-solution"))
        self.assertEqual(self.github.repos[FORK]["default_branch"], "w3-team-app")
        self.assertEqual(self.titles(), ["App issue"])
        before = self.state()
        self.script("day", "11")
        self.assertEqual(self.state(), before)

    def test_day_11_as_a_teammate_lists_the_owner_step(self):
        self.team_fork_exists("mate-two")
        self.add_team_remote()
        self.write_issue("module-10/01.md", "App issue")
        output = self.script("day", "11")
        self.assertIn("w3-team-app", self.branches())
        self.assertEqual(self.github.repos[FORK]["default_branch"], "w3-team")
        self.assertIn("The fork owner still needs to:", output)
        self.assertIn(f"gh repo edit {FORK} --default-branch w3-team-app", output)
        self.assertNotIn("--enable-issues", output)

    def test_day_11_without_m9_solution_changes_nothing(self):
        self.team_fork_exists()
        self.add_team_remote()
        self.write_issue("module-10/01.md", "App issue")
        git(self.shared, "branch", "-D", "m9-solution")
        before = self.state()
        self.assertIn("m9-solution", self.script("day", "11", code=1))
        self.assertEqual(self.state(), before)

    def test_day_without_a_team_remote_says_join(self):
        self.team_fork_exists()
        self.assertIn("team_fork.py join", self.fix(self.script("day", "10", code=1)))
        git(self.clone, "remote", "add", "team", "https://example.com/a/b.git")
        self.assertIn("team_fork.py join", self.fix(self.script("day", "10", code=1)))

    def test_day_refuses_the_class_repo_as_team(self):
        self.github.fork_is_ready = False  # the class repo's folder is already there
        self.github.add_fork(SHARED)["collaborators"].append("owner-one")
        self.add_team_remote(SHARED)
        before = self.branches(SHARED)
        for slug in (SHARED, SHARED.upper()):
            git(self.clone, "remote", "set-url", "team", f"https://github.com/{slug}.git")
            for number in ("10", "11"):
                with self.subTest(slug=slug, day=number):
                    self.assertIn("team_fork.py join", self.fix(self.script("day", number, code=1)))
        self.assertEqual(self.github.changes, [])
        self.assertEqual(self.branches(SHARED), before)

    def test_day_before_the_invitation_is_accepted(self):
        self.add_team_remote()
        self.github.me = "mate-two"
        with self.subTest("the fork can't be read"):
            self.assertIn("accept the invitation", self.fix(self.script("day", "10", code=1)))
        self.github.add_fork()
        with self.subTest("no permission to push"):
            self.assertIn("accept the invitation", self.fix(self.script("day", "11", code=1)))
        self.assertEqual(self.github.changes, [])
        self.assertNotIn("w3-team-app", self.branches())


class RefusalTest(TeamForkTestCase):
    def test_bad_logins_run_no_command(self):
        for login in ("mate_two", "mate two", "mate;two", "a" * 40):
            for command in (("create", "mate-three", login), ("join", login)):
                with self.subTest(command=command):
                    self.script(*command, code=1)
        for command in ("create", "join"):
            with self.subTest(command=command, login="-mate"):
                with self.assertRaises(SystemExit) as stopped, contextlib.redirect_stderr(io.StringIO()):
                    team_fork.main([command, "-mate"])
                self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(self.commands, [])

    def test_unknown_login_stops_before_the_fork(self):
        output = self.script("create", "mate-two", "nobody", "some-org", code=1)
        self.assertIn("nobody", output)
        self.assertIn("some-org", output)
        self.assertNotIn("mate-two", output)
        self.assertEqual(self.github.changes, [])

    def test_company_managed_account_is_refused(self):
        self.github.me = "owner_company"
        output = self.script("create", "mate-two", code=1)
        self.assertIn("company", output)
        self.assertIn("personal account", self.fix(output))
        self.assertEqual(self.github.changes, [])

    def test_wrong_origin_prints_the_fix(self):
        shared = f"https://github.com/{SHARED}.git"
        fork = f"https://github.com/{FORK}.git"
        add = f"git remote add origin {shared}"
        cases = {
            "another remote is the class repo": (
                {"origin": fork, "upstream": shared},
                ["git remote rename origin myfork`", "git remote rename upstream origin`"]),
            "no remote is the class repo": ({"origin": fork}, ["git remote rename origin myfork`", add]),
            "no origin": ({"other": fork}, [add]),
            "myfork is taken": ({"origin": fork, "myfork": fork}, ["git remote rename origin myfork-old`", add]),
        }
        for name, (remotes, expected) in cases.items():
            with self.subTest(name):
                for remote in git(self.clone, "remote").splitlines():
                    git(self.clone, "remote", "remove", remote)
                for remote, url in remotes.items():
                    git(self.clone, "remote", "add", remote, url)
                fix = self.fix(self.script("create", "mate-two", code=1))
                for command in expected:
                    self.assertIn(command, fix)
                self.assertEqual("rename origin" in fix, "origin" in remotes)
                self.assertIn("run this command again", fix)
        self.assertEqual(self.github.changes, [])

    def test_gh_not_installed(self):
        self.github.installed = False
        self.assertIn("Install gh", self.fix(self.script("create", "mate-two", code=1)))

    def test_not_signed_in(self):
        self.github.failure = ("gh api --method GET user", "not logged in")
        self.assertIn("gh auth login", self.fix(self.script("create", "mate-two", code=1)))


class ShippedIssuesTest(unittest.TestCase):
    def test_help_issue(self):
        title, body = team_fork.read_issue(ROOT / "setup" / "issues" / "help.md")
        self.assertEqual(title, "[Help] Ask for help here")
        self.assertTrue(body)


class RepoTest(unittest.TestCase):
    """The script and the repo as they ship. Nothing is patched, and only `--help` is run."""

    def test_participant_files_are_not_tracked(self):
        self.assertEqual(git(ROOT, "ls-files", "progress.md", "evals/register.csv"), "")

    def test_script_starts_from_the_command_line(self):
        result = REAL_RUN([sys.executable, str(SCRIPT), "--help"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        for command in ("create", "join", "day"):
            self.assertIn(command, result.stdout)


if __name__ == "__main__":
    unittest.main()
