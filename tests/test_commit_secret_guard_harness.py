"""Test the commit secret guard, its fixtures, and how the harness runs them."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "hooks/commit_secret_guard.py"
HARNESS = ROOT / "hooks/test_hook.py"
FIXTURES = ROOT / "hooks/fixtures/secrets"


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SecretFixtureTests(unittest.TestCase):
    def test_names_say_whether_the_fixture_blocks(self):
        paths = sorted(FIXTURES.glob("*.json"))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(fixture=path.name):
                fixture = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(fixture["name"], path.stem)
                self.assertEqual(fixture["expect_exit"], 0 if path.stem.startswith("allow-") else 2)
                self.assertEqual("expect_reason" in fixture, fixture["expect_exit"] == 2)
                self.assertIn(fixture["event"]["tool_name"], ("Bash", "PowerShell"))

    def test_no_file_here_holds_anything_shaped_like_a_credential(self):
        guard = load(HOOK)
        for path in (HOOK, HARNESS, Path(__file__), *FIXTURES.glob("*.json")):
            with self.subTest(file=path.name):
                self.assertIsNone(guard.kind_in(path.read_text(encoding="utf-8")))


class SecretGuardTests(unittest.TestCase):
    def test_every_fixture_passes(self):
        completed = subprocess.run([sys.executable, str(HARNESS), "commit_secret_guard"], text=True, capture_output=True)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn(f"{len(list(FIXTURES.glob('*.json')))} passed, 0 failed", completed.stdout)

    def test_a_check_that_cannot_run_blocks(self):
        commit = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}, "cwd": str(ROOT)})
        for name, event, env in (("unreadable event", "not JSON", os.environ),
                                 ("no git", commit, dict(os.environ, PATH=""))):
            with self.subTest(name):
                completed = subprocess.run([sys.executable, str(HOOK)], input=event, text=True, capture_output=True, env=env)
                self.assertEqual(completed.returncode, 2)
                self.assertIn("could not check", completed.stderr)

    def test_the_check_runs_in_the_worktree_of_the_commit(self):
        harness = load(HARNESS)
        with tempfile.TemporaryDirectory(prefix="secret-worktree-test-", ignore_cleanup_errors=True) as folder:
            first, second = Path(folder, "first"), Path(folder, "second")
            first.mkdir()
            harness.run_git(first, "init", "--quiet")
            harness.run_git(first, "commit", "--quiet", "--allow-empty", "--message", "Start")
            harness.run_git(first, "worktree", "add", "--quiet", "-b", "second", str(second))
            (second / "notes.txt").write_text(harness.FAKE_CREDENTIALS["{{AWS_KEY}}"], encoding="utf-8")
            harness.run_git(second, "add", ".")
            for cwd, command, says in (
                    (first, "git commit -m x", ""),
                    (second, "git commit -m x", "notes.txt"),
                    (first, "git -C ../second commit -m x", "notes.txt"),
                    (first, "pushd ../second && git commit -m x", "notes.txt"),
                    (first, "Push-Location ../second; git commit -m x", "notes.txt"),
                    (second, "Git commit -m x", "notes.txt"),
                    # A forced add can stage an ignored file, which the hook doesn't read.
                    (first, "git add -f .env && git commit -m x", "could not check"),
                    (first, "git -C . add -f .env && git commit -m x", "could not check"),
                    (first, "Git add -f .env && git commit -m x", "could not check"),
                    # The hook can't follow these, so it blocks instead of checking the wrong folder.
                    (first, "{ cd ../second && git commit -m x; }", "could not check"),
                    (first, "cd ../second && popd && git commit -m x", "could not check")):
                with self.subTest(command, cwd=cwd.name):
                    event = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)})
                    completed = subprocess.run([sys.executable, str(HOOK)], input=event, text=True, capture_output=True,
                                               env=harness.git_env())
                    self.assertEqual(completed.returncode, 2 if says else 0, completed.stderr)
                    self.assertIn(says, completed.stderr)


class SecretHarnessTests(unittest.TestCase):
    """The harness reports PASS and FAIL. The hooks here are throwaways."""

    def run_harness(self, hook):
        with tempfile.TemporaryDirectory(prefix="secret-harness-test-") as folder:
            hooks = Path(folder, "hooks")
            (hooks / "fixtures/secrets").mkdir(parents=True)
            shutil.copyfile(HARNESS, hooks / "test_hook.py")
            shutil.copyfile(FIXTURES / "block-aws-key.json", hooks / "fixtures/secrets/block-aws-key.json")
            (hooks / "commit_secret_guard.py").write_text(textwrap.dedent(hook), encoding="utf-8")
            return subprocess.run([sys.executable, str(hooks / "test_hook.py"), "commit_secret_guard"],
                                  text=True, capture_output=True)

    def test_the_hook_gets_a_repo_with_the_staged_file(self):
        completed = self.run_harness('''
            import json, subprocess, sys
            folder = json.load(sys.stdin)["cwd"]
            staged = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=folder, capture_output=True, text=True)
            print("an AWS access key ID in", staged.stdout, file=sys.stderr)
            sys.exit(2)
        ''')
        self.assertEqual(completed.stdout, "PASS block-aws-key\n1 passed, 0 failed\n", completed.stderr)

    def test_wrong_results_fail(self):
        hooks = {
            "actual exit 0": "",
            "the reason doesn't say": "import sys; sys.exit(2)",
            "the reason shows the credential": '''
                import json, pathlib, sys
                folder = json.load(sys.stdin)["cwd"]
                print(pathlib.Path(folder, "notes.txt").read_text(), file=sys.stderr)
                sys.exit(2)
            ''',
        }
        for problem, hook in hooks.items():
            with self.subTest(problem):
                completed = self.run_harness(hook)
                self.assertEqual(completed.returncode, 1)
                self.assertIn("FAIL block-aws-key", completed.stdout)
                self.assertIn(problem, completed.stdout)


if __name__ == "__main__":
    unittest.main()
