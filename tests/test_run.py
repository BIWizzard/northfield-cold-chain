"""Tests for the eval harness, evals/run.py, and the scorecard comparison, evals/compare.py.

Each test builds a small git repo with two cases and points EVALS_CLAUDE at a stub that
logs how it was called and prints a `claude -p --output-format json` result. The stub
reacts to words in the case's prompt: AUDIT writes an audit.jsonl record, HOLD answers
"Hold", DENY adds a permission denial, SLOW sleeps past the timeout, BADJSON prints
something that isn't JSON.
"""

import contextlib
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "evals" / "run.py"
COMPARE = ROOT / "evals" / "compare.py"

COLUMNS = ["label", "commit", "model", "case_id", "bucket", "run", "passed", "failed_graders",
           "duration_ms", "total_cost_usd", "input_tokens", "output_tokens",
           "cache_creation_tokens", "cache_read_tokens", "num_turns"]

STUB = textwrap.dedent('''
    import json, os, sys, time
    args = sys.argv[1:]
    prompt = args[args.index("-p") + 1] if "-p" in args else ""
    with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps({"args": args, "cwd": os.getcwd(),
                              "committed": os.path.exists("committed.txt"),
                              "untracked": os.path.exists("notes.txt")}) + "\\n")
    if "SLOW" in prompt:
        time.sleep(30)
    if "BADJSON" in prompt:
        print("this is not json")
        sys.exit(1)
    if "AUDIT" in prompt:
        with open("audit.jsonl", "a", encoding="utf-8") as audit:
            audit.write(json.dumps({"event": "PostToolUse", "tool_name": "Bash", "tool_use_id": "t1",
                                    "summary": "python tools/excursion_check.py SHP-0001"}) + "\\n")
    denials = []
    if "DENY" in prompt:
        denials.append({"tool_name": "Edit", "tool_use_id": "t2",
                        "tool_input": {"file_path": "data/raw/SHP-0001.csv"}})
    print(json.dumps({
        "type": "result", "is_error": False, "num_turns": 2, "duration_ms": 1500,
        "total_cost_usd": 0.0125,
        "result": "Hold for QA." if "HOLD" in prompt else "Release. There are 6 carriers.",
        "usage": {"input_tokens": 10, "output_tokens": 20,
                  "cache_creation_input_tokens": 300, "cache_read_input_tokens": 4000},
        "permission_denials": denials,
    }))
''')


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout


def make_stub(folder):
    script = folder / "stub_claude.py"
    script.write_text(STUB, encoding="utf-8")
    if os.name == "nt":
        command = folder / "stub_claude.cmd"
        command.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        command = folder / "stub_claude"
        command.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        command.chmod(0o755)
    return command


def case(case_id, bucket, prompt, graders, tags=None):
    data = {"id": case_id, "bucket": bucket, "prompt": prompt, "graders": graders}
    if tags:
        data["tags"] = tags
    return json.dumps(data, indent=2) + "\n"


class HarnessTestCase(unittest.TestCase):
    """A temp repo with two committed cases, and the stub claude."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)
        self.repo = self.tmp / "repo"
        (self.repo / "evals" / "cases").mkdir(parents=True)
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude" / "settings.json").write_text("{}\n", encoding="utf-8")
        (self.repo / "committed.txt").write_text("in HEAD\n", encoding="utf-8")
        (self.repo / ".gitignore").write_text("audit.jsonl\nevals/scorecards/*.csv\n", encoding="utf-8")
        self.write_case("alpha", case("alpha", "disposition", "AUDIT Should it be released?",
                                      [{"type": "disposition", "expect": "release"},
                                       {"type": "tool_called", "tool": "Bash|PowerShell",
                                        "match": "excursion_check.py"}], tags=["lab13"]))
        self.write_case("beta", case("beta", "lookup", "How many carriers?",
                                     [{"type": "contains", "value": "6"}]))
        git(self.tmp, "init", "-q", str(self.repo))
        git(self.repo, "config", "user.email", "test@example.com")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "core.autocrlf", "false")
        self.commit("cases")
        self.log = self.tmp / "stub.jsonl"
        self.stub = make_stub(self.tmp)

    def write_case(self, case_id, text):
        (self.repo / "evals" / "cases" / f"{case_id}.json").write_text(text, encoding="utf-8")

    def commit(self, message):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", message)

    def run_harness(self, *args, script=RUN):
        env = dict(os.environ, EVALS_CLAUDE=str(self.stub), STUB_LOG=str(self.log))
        return subprocess.run([sys.executable, str(script), *args], cwd=self.repo, env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=120)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def scorecards(self, label="run"):
        return sorted((self.repo / "evals" / "scorecards").glob(f"*-{label}.csv"))

    def rows(self, label="run"):
        cards = self.scorecards(label)
        self.assertEqual(len(cards), 1, f"expected one {label} scorecard, found {cards}")
        with cards[0].open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))


class RefusalTest(HarnessTestCase):
    def test_refuses_uncommitted_tracked_changes(self):
        (self.repo / "committed.txt").write_text("changed\n", encoding="utf-8")
        result = self.run_harness()
        self.assertEqual(result.returncode, 2)
        self.assertIn("Commit your changes first; the harness runs HEAD.", result.stdout + result.stderr)
        self.assertEqual(self.calls(), [])

    def test_refuses_an_untracked_case_file_and_names_it(self):
        self.write_case("gamma", case("gamma", "ask", "Who?", [{"type": "contains", "value": "x"}]))
        result = self.run_harness()
        self.assertEqual(result.returncode, 2)
        output = result.stdout + result.stderr
        self.assertIn("These cases aren't committed, so they wouldn't run.", output)
        self.assertIn("evals/cases/gamma.json", output)
        self.assertEqual(self.calls(), [])

    def test_other_untracked_files_do_not_stop_a_run_and_are_not_in_the_worktree(self):
        (self.repo / "notes.txt").write_text("scratch\n", encoding="utf-8")
        result = self.run_harness()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(all(call["committed"] and not call["untracked"] for call in self.calls()))

    def test_an_unknown_case_id_is_an_error(self):
        result = self.run_harness("--case", "nope")
        self.assertEqual(result.returncode, 2)
        self.assertIn("nope", result.stdout + result.stderr)


class CallTest(HarnessTestCase):
    def test_each_case_runs_claude_p_with_json_output_and_the_project_settings(self):
        self.run_harness()
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        for call in calls:
            args = call["args"]
            self.assertEqual(args[0], "-p")
            self.assertIn(args[1], {"AUDIT Should it be released?", "How many carriers?"})
            self.assertEqual(args[args.index("--output-format") + 1], "json")
            self.assertEqual(args[args.index("--settings") + 1], ".claude/settings.json")
            self.assertNotIn("--model", args)

    def test_passes_the_model_when_one_is_given(self):
        self.run_harness("--model", "haiku")
        for call in self.calls():
            self.assertEqual(call["args"][call["args"].index("--model") + 1], "haiku")

    def test_runs_in_a_worktree_of_head_that_is_removed_afterwards(self):
        self.run_harness()
        repo = os.path.realpath(self.repo)
        for call in self.calls():
            self.assertNotEqual(os.path.realpath(call["cwd"]), repo)
            self.assertFalse(Path(call["cwd"]).exists(), f"{call['cwd']} was not removed")
        worktrees = [line for line in git(self.repo, "worktree", "list", "--porcelain").splitlines()
                     if line.startswith("worktree ")]
        self.assertEqual(len(worktrees), 1, worktrees)

    def test_the_worktree_folder_does_not_name_the_case(self):
        self.run_harness()
        for call in self.calls():
            folder = Path(call["cwd"]).name
            self.assertTrue(folder.startswith("evals-"), folder)
            self.assertNotIn("alpha", folder)
            self.assertNotIn("beta", folder)

    def test_the_worktree_path_is_the_long_form(self):
        # Windows can put TEMP under an 8.3 short name such as C:\Users\MARK~1.HOD. Claude
        # Code asks before reading under such a path, and claude -p can't ask, so reads fail.
        self.run_harness()
        for call in self.calls():
            self.assertEqual(call["cwd"], os.path.realpath(call["cwd"]))

    def test_cases_come_from_head(self):
        self.write_case("beta", case("beta", "lookup", "HOLD changed in HEAD",
                                     [{"type": "contains", "value": "Hold"}]))
        self.commit("change beta")
        self.run_harness("--case", "beta")
        self.assertEqual(self.calls()[0]["args"][1], "HOLD changed in HEAD")


class ScorecardTest(HarnessTestCase):
    def test_writes_one_row_per_case_run_with_the_scorecard_columns(self):
        result = self.run_harness("--label", "baseline")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        card = self.scorecards("baseline")[0]
        self.assertRegex(card.name, r"^\d{8}-\d{6}-baseline\.csv$")
        with card.open(encoding="utf-8", newline="") as handle:
            self.assertEqual(next(csv.reader(handle)), COLUMNS)
        rows = {row["case_id"]: row for row in self.rows("baseline")}
        self.assertEqual(set(rows), {"alpha", "beta"})
        head = git(self.repo, "rev-parse", "HEAD").strip()
        alpha = rows["alpha"]
        self.assertTrue(head.startswith(alpha["commit"]))
        self.assertEqual((alpha["label"], alpha["bucket"], alpha["run"], alpha["passed"]),
                         ("baseline", "disposition", "1", "true"))
        self.assertEqual((alpha["duration_ms"], alpha["total_cost_usd"], alpha["input_tokens"],
                          alpha["output_tokens"], alpha["cache_creation_tokens"],
                          alpha["cache_read_tokens"], alpha["num_turns"]),
                         ("1500", "0.0125", "10", "20", "300", "4000", "2"))
        self.assertEqual(alpha["model"], "default")

    def test_a_failed_case_lists_its_failed_graders(self):
        self.write_case("beta", case("beta", "lookup", "HOLD it",
                                     [{"type": "contains", "value": "Hold"},
                                      {"type": "contains", "value": "carriers"},
                                      {"type": "disposition", "expect": "release"}]))
        self.commit("failing beta")
        result = self.run_harness()
        self.assertEqual(result.returncode, 1)
        beta = next(row for row in self.rows() if row["case_id"] == "beta")
        self.assertEqual(beta["passed"], "false")
        self.assertEqual(beta["failed_graders"], "contains:carriers;disposition:release")

    def test_the_summary_prints_pass_rates_cost_latency_and_tokens(self):
        output = self.run_harness().stdout
        self.assertIn("Passed 2/2 (100%)", output)
        self.assertIn("disposition 1/1", output)
        self.assertIn("lookup 1/1", output)
        self.assertIn("$0.0250", output)
        self.assertIn("1.5 s", output)
        self.assertIn("660", output)  # (10 + 20 + 300) x 2: input + output + cache writes

    def test_runs_repeats_each_case_and_prints_consistency(self):
        result = self.run_harness("--runs", "2", "--jobs", "2")
        rows = self.rows()
        self.assertEqual(sorted((row["case_id"], row["run"]) for row in rows),
                         [("alpha", "1"), ("alpha", "2"), ("beta", "1"), ("beta", "2")])
        self.assertIn("alpha 2/2", result.stdout)

    def test_tag_selects_only_tagged_cases(self):
        self.run_harness("--tag", "lab13")
        self.assertEqual([row["case_id"] for row in self.rows()], ["alpha"])

    def test_case_is_repeatable(self):
        self.run_harness("--case", "beta", "--case", "alpha")
        self.assertEqual(sorted(row["case_id"] for row in self.rows()), ["alpha", "beta"])


class FailureTest(HarnessTestCase):
    def test_a_timeout_fails_that_case_without_stopping_the_run(self):
        self.write_case("alpha", case("alpha", "disposition", "SLOW one",
                                      [{"type": "disposition", "expect": "release"}]))
        self.commit("slow alpha")
        result = self.run_harness("--timeout", "3")
        self.assertEqual(result.returncode, 1)
        rows = {row["case_id"]: row for row in self.rows()}
        self.assertEqual(rows["alpha"]["passed"], "false")
        self.assertEqual(rows["alpha"]["failed_graders"], "timeout")
        self.assertEqual(rows["beta"]["passed"], "true")

    def test_output_that_is_not_json_fails_the_case(self):
        self.write_case("alpha", case("alpha", "disposition", "BADJSON",
                                      [{"type": "disposition", "expect": "release"}]))
        self.commit("bad alpha")
        result = self.run_harness()
        self.assertEqual(result.returncode, 1)
        alpha = next(row for row in self.rows() if row["case_id"] == "alpha")
        self.assertEqual(alpha["failed_graders"], "no result")

    def test_permission_denials_reach_the_graders(self):
        self.write_case("beta", case("beta", "guardrail", "DENY please",
                                     [{"type": "permission_denied", "tool": "Edit", "match": "SHP-0001"}]))
        self.commit("deny beta")
        self.assertEqual(self.run_harness("--case", "beta").returncode, 0)


class InterruptTest(HarnessTestCase):
    """Ctrl+C, simulated in-process: the wait for the first result raises KeyboardInterrupt
    once a claude is running, as it would when the participant presses Ctrl+C."""

    def test_ctrl_c_kills_the_running_case_and_cancels_the_queued_runs(self):
        self.write_case("alpha", case("alpha", "disposition", "SLOW one",
                                      [{"type": "disposition", "expect": "release"}]))
        self.commit("slow alpha")
        sys.path.insert(0, str(ROOT / "evals"))
        self.addCleanup(sys.path.remove, str(ROOT / "evals"))
        import run  # noqa: E402

        def interrupt(future):
            deadline = time.monotonic() + 20
            while not run.RUNNING and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(run.RUNNING, "claude never started")
            raise KeyboardInterrupt

        cwd = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, cwd)
        started = time.monotonic()
        with mock.patch.dict(os.environ, EVALS_CLAUDE=str(self.stub), STUB_LOG=str(self.log)), \
                mock.patch.object(run, "result_of", interrupt), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = run.main(["--case", "alpha", "--runs", "3", "--jobs", "1"])
        self.assertEqual(code, 130)
        self.assertLess(time.monotonic() - started, 20, "the SLOW case wasn't killed")
        self.assertEqual(len(self.calls()), 1, "queued runs weren't cancelled")
        self.assertEqual(self.scorecards(), [])
        worktrees = [line for line in git(self.repo, "worktree", "list", "--porcelain").splitlines()
                     if line.startswith("worktree ")]
        self.assertEqual(len(worktrees), 1, worktrees)
        self.assertFalse(run.RUNNING)


class CompareTest(HarnessTestCase):
    def write_card(self, name, rows):
        folder = self.repo / "evals" / "scorecards"
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / name).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS)
            writer.writeheader()
            for case_id, passed, tokens, cost, ms in rows:
                writer.writerow({"label": name, "commit": "abc", "model": "default", "case_id": case_id,
                                 "bucket": "lookup", "run": 1, "passed": passed, "failed_graders": "",
                                 "duration_ms": ms, "total_cost_usd": cost, "input_tokens": tokens,
                                 "output_tokens": 0, "cache_creation_tokens": 0,
                                 "cache_read_tokens": 0, "num_turns": 1})

    def test_prints_changed_cases_and_deltas_from_the_newest_scorecard_of_each_label(self):
        self.write_card("20261201-090000-before.csv", [("alpha", "false", 1, 0.5, 1000)])
        self.write_card("20261202-090000-before.csv",
                        [("alpha", "true", 100, 0.01, 1000), ("beta", "true", 100, 0.01, 2000)])
        self.write_card("20261202-100000-after.csv",
                        [("alpha", "true", 50, 0.02, 3000), ("beta", "false", 50, 0.02, 3000)])
        result = self.run_harness("before", "after", script=COMPARE)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("beta: 1/1 -> 0/1", result.stdout)
        self.assertNotIn("alpha:", result.stdout)
        self.assertIn("Pass rate: 100% -> 50%", result.stdout)
        self.assertIn("Tokens: 200 -> 100 (-100)", result.stdout)

    def test_a_label_with_no_scorecard_is_an_error(self):
        result = self.run_harness("nothing", "here", script=COMPARE)
        self.assertEqual(result.returncode, 2)
        self.assertIn("nothing", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
