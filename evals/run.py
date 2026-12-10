"""Run the eval cases against Claude Code and write a scorecard.

    python evals/run.py --label baseline                 # every case, once
    python evals/run.py --label lab13 --tag lab13 --runs 3 --model haiku
    python evals/run.py --case smoke                     # one case
    python evals/run.py --repo ../my-week1 --label mine  # someone else's repo

Each case runs in a fresh `git worktree` of HEAD, so the run sees exactly what is
committed: `claude -p "<prompt>" --output-format json --settings .claude/settings.json`.
The graders in the case file then check the answer, the tool calls in the worktree's
audit.jsonl, and the run's permission denials. The worktree is removed afterwards.

The scorecard goes to evals/scorecards/<YYYYMMDD-HHMMSS>-<label>.csv, one row per case
run. `python evals/compare.py <labelA> <labelB>` compares the newest of two labels.
Exits 0 when every case passed, 1 when any failed, and 2 when nothing could run.
Ctrl+C stops the run: queued cases are cancelled, running ones are killed, and no
scorecard is written (exit 130).
"""

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import csv
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import graders  # noqa: E402

CASES_DIR = "evals/cases"
SCORECARD_DIR = Path("evals") / "scorecards"
DEFAULT_TIMEOUT = 300
COLUMNS = ["label", "commit", "model", "case_id", "bucket", "run", "passed", "failed_graders",
           "duration_ms", "total_cost_usd", "input_tokens", "output_tokens",
           "cache_creation_tokens", "cache_read_tokens", "num_turns"]

# git locks its worktree list while adding or removing one, so parallel cases take turns.
WORKTREE_LOCK = threading.Lock()
# The claude processes now running, so Ctrl+C can kill them. Each runs in its own process
# group (so a timeout can kill its whole tree), which also means Ctrl+C doesn't reach it.
RUNNING_LOCK = threading.Lock()
RUNNING = set()
STOPPING = threading.Event()


class Refusal(Exception):
    """Nothing can run; the message says what to fix."""


def git(repo, *args, check=True):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    if check and result.returncode != 0:
        raise Refusal(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def repo_root(path):
    try:
        return Path(git(path, "rev-parse", "--show-toplevel").strip())
    except Refusal as error:
        raise Refusal(f"{path} is not a git repo: {error}") from error


def refuse_uncommitted(cases_repo, snapshot_repo):
    """The run uses HEAD, so work that isn't committed would silently not be tested."""
    for repo in dict.fromkeys([snapshot_repo, cases_repo]):
        if git(repo, "status", "--porcelain", "--untracked-files=no").strip():
            raise Refusal("Commit your changes first; the harness runs HEAD."
                          + ("" if repo == cases_repo else f" ({repo})"))
    untracked = [line[3:] for line in git(cases_repo, "status", "--porcelain", "--untracked-files=all",
                                          "--", CASES_DIR).splitlines() if line.strip()]
    if untracked:
        raise Refusal("These cases aren't committed, so they wouldn't run.\n"
                      + "\n".join(f"  {path}" for path in untracked))


def load_cases(repo):
    """Every case file in HEAD (not the working folder), in file name order."""
    names = git(repo, "ls-tree", "--name-only", "HEAD", f"{CASES_DIR}/").splitlines()
    cases = []
    for name in sorted(n for n in names if n.endswith(".json")):
        try:
            cases.append(json.loads(git(repo, "show", f"HEAD:{name}")))
        except ValueError as error:
            raise Refusal(f"{name} is not valid JSON: {error}") from error
    return cases


def select(cases, ids, tag):
    if ids:
        known = {case["id"]: case for case in cases}
        unknown = [case_id for case_id in ids if case_id not in known]
        if unknown:
            raise Refusal(f"No case named {', '.join(unknown)}. Cases: {', '.join(sorted(known))}")
        cases = [known[case_id] for case_id in dict.fromkeys(ids)]
    if tag:
        cases = [case for case in cases if tag in case.get("tags", [])]
    if not cases:
        raise Refusal("No cases match.")
    return cases


def read_audit(worktree):
    path = worktree / "audit.jsonl"
    if not path.exists():
        return []
    records = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def kill_tree(process):
    """Kill a process and everything it started: `claude` can be a .cmd wrapper on
    Windows, and killing only the wrapper would leave claude running."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        process.kill()
    except OSError:
        pass


def stop_running():
    """Kill every running claude and stop new ones from starting."""
    with RUNNING_LOCK:
        STOPPING.set()
        for process in list(RUNNING):
            kill_tree(process)


class Stopped(Exception):
    """The run was stopped before this case could start."""


def run_claude(args, cwd, timeout):
    """Run claude and return the CompletedProcess. On a timeout, kill the whole process
    tree before raising, so the harness isn't left waiting on its output."""
    popen = {"cwd": cwd, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "text": True,
             "encoding": "utf-8", "errors": "replace"}
    if os.name == "nt":
        popen["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen["start_new_session"] = True
    with RUNNING_LOCK:
        if STOPPING.is_set():
            raise Stopped()
        process = subprocess.Popen(args, **popen)
        RUNNING.add(process)
    try:
        with process:
            try:
                stdout, stderr = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                kill_tree(process)
                process.communicate()
                raise
    finally:
        with RUNNING_LOCK:
            RUNNING.discard(process)
    return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


def run_case(case, run_number, options):
    """Run one case once in a fresh worktree and grade it. Returns its scorecard row."""
    row = {"label": options.label, "commit": options.commit, "model": options.model or "default",
           "case_id": case["id"], "bucket": case.get("bucket", ""), "run": run_number,
           "passed": "false", "failed_graders": "", "duration_ms": "", "total_cost_usd": "",
           "input_tokens": "", "output_tokens": "", "cache_creation_tokens": "",
           "cache_read_tokens": "", "num_turns": ""}
    # Keep the case ID out of the folder name: Claude sees its working folder, and an ID
    # like lookup-ship-date-oct07 hints at the answer. resolve() turns a Windows 8.3 short
    # name such as C:\Users\MARK~1.HOD into the long form: Claude Code asks before reading
    # under a short name, and claude -p can't ask, so every read would fail.
    worktree = Path(tempfile.mkdtemp(prefix="evals-")).resolve()
    started = time.monotonic()
    try:
        with WORKTREE_LOCK:
            git(options.repo, "worktree", "add", "--detach", str(worktree), options.commit)
        args = [graders.claude_command(), "-p", case["prompt"], "--output-format", "json",
                "--settings", ".claude/settings.json"]
        if options.model:
            args += ["--model", options.model]
        try:
            done = run_claude(args, worktree, options.timeout)
        except subprocess.TimeoutExpired:
            row.update(failed_graders="timeout", duration_ms=int((time.monotonic() - started) * 1000))
            return row
        except Stopped:
            row["failed_graders"] = "stopped"
            return row
        except OSError as error:
            row["failed_graders"] = f"could not run claude: {error}"
            return row
        try:
            output = json.loads(done.stdout)
            if not isinstance(output, dict):
                raise ValueError("not an object")
        except ValueError:
            row.update(failed_graders="no result", duration_ms=int((time.monotonic() - started) * 1000))
            return row
        usage = output.get("usage") or {}
        row.update(
            duration_ms=output.get("duration_ms", int((time.monotonic() - started) * 1000)),
            total_cost_usd=output.get("total_cost_usd", ""),
            input_tokens=usage.get("input_tokens", ""),
            output_tokens=usage.get("output_tokens", ""),
            cache_creation_tokens=usage.get("cache_creation_input_tokens", ""),
            cache_read_tokens=usage.get("cache_read_input_tokens", ""),
            num_turns=output.get("num_turns", ""),
        )
        if output.get("is_error"):
            row["failed_graders"] = "claude error"
            return row
        run = {"result": str(output.get("result", "")),
               "permission_denials": output.get("permission_denials") or [],
               "audit": read_audit(worktree), "root": worktree, "commit": options.commit,
               "judge_model": None}
        failed = [graders.label(grader) for grader in case["graders"]
                  if not graders.grade(grader, run)[0]]
        row.update(passed="false" if failed else "true", failed_graders=";".join(failed))
        return row
    except Refusal as error:
        row["failed_graders"] = str(error)
        return row
    finally:
        with WORKTREE_LOCK:
            git(options.repo, "worktree", "remove", "--force", str(worktree), check=False)
            git(options.repo, "worktree", "prune", check=False)
        shutil.rmtree(worktree, ignore_errors=True)


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def total_tokens(row):
    """Week 1's definition: input + output + cache writes. Cache reads aren't summed."""
    return int(sum(number(row[column]) for column in ("input_tokens", "output_tokens",
                                                       "cache_creation_tokens")))


def summary(rows, runs):
    passed = sum(row["passed"] == "true" for row in rows)
    lines = [f"Passed {passed}/{len(rows)} ({100 * passed / len(rows):.0f}%)"]
    buckets = defaultdict(list)
    for row in rows:
        buckets[row["bucket"]].append(row["passed"] == "true")
    lines.append("By bucket: " + ", ".join(f"{bucket} {sum(results)}/{len(results)}"
                                           for bucket, results in sorted(buckets.items())))
    durations = [number(row["duration_ms"]) for row in rows if row["duration_ms"] != ""]
    median = statistics.median(durations) / 1000 if durations else 0
    lines.append(f"Cost ${sum(number(row['total_cost_usd']) for row in rows):.4f}, "
                 f"median latency {median:.1f} s, "
                 f"tokens {sum(total_tokens(row) for row in rows):,} "
                 f"(cache reads {int(sum(number(row['cache_read_tokens']) for row in rows)):,})")
    failures = [row for row in rows if row["passed"] != "true"]
    for row in failures:
        lines.append(f"  FAIL {row['case_id']} (run {row['run']}): {row['failed_graders']}")
    if runs > 1:
        by_case = defaultdict(list)
        for row in rows:
            by_case[row["case_id"]].append(row["passed"] == "true")
        lines.append("Consistency: " + ", ".join(f"{case_id} {sum(results)}/{len(results)}"
                                                 for case_id, results in sorted(by_case.items())))
    return "\n".join(lines)


def result_of(future):
    """Wait for a case run. Polls, because on Windows a plain wait can't be interrupted
    by Ctrl+C."""
    while True:
        try:
            return future.result(timeout=0.5)
        except FutureTimeout:
            continue


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--label", default="run", help="names the scorecard (default: run)")
    parser.add_argument("--case", action="append", dest="cases", metavar="ID",
                        help="run only this case; repeatable")
    parser.add_argument("--tag", help="run only cases with this tag")
    parser.add_argument("--runs", type=int, default=1, help="repeats per case (default: 1)")
    parser.add_argument("--model", help="passed to claude --model (default: the session default)")
    parser.add_argument("--jobs", type=int, default=4, help="cases run at once (default: 4)")
    parser.add_argument("--repo", type=Path, help="the repo to snapshot (default: this one)")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                        help=f"seconds per case run (default: {DEFAULT_TIMEOUT})")
    options = parser.parse_args(argv)
    if options.runs < 1 or options.jobs < 1 or options.timeout < 1:
        parser.error("--runs, --jobs, and --timeout must be at least 1")
    try:
        cases_repo = repo_root(Path.cwd())
        options.repo = repo_root(options.repo) if options.repo else cases_repo
        refuse_uncommitted(cases_repo, options.repo)
        cases = select(load_cases(cases_repo), options.cases, options.tag)
        options.commit = git(options.repo, "rev-parse", "--short=12", "HEAD").strip()
    except Refusal as error:
        print(error, file=sys.stderr)
        return 2

    jobs = [(case, run_number) for case in cases for run_number in range(1, options.runs + 1)]
    print(f"Running {len(cases)} case(s) x {options.runs} on {options.commit}, "
          f"{min(options.jobs, len(jobs))} at a time...", flush=True)
    STOPPING.clear()
    pool = ThreadPoolExecutor(max_workers=options.jobs)
    rows = []
    try:
        futures = [pool.submit(run_case, case, run_number, options) for case, run_number in jobs]
        for future in futures:
            row = result_of(future)
            rows.append(row)
            print(f"  {'PASS' if row['passed'] == 'true' else 'FAIL'} {row['case_id']} "
                  f"(run {row['run']})", flush=True)
    except KeyboardInterrupt:
        print("Stopping: cancelling queued cases and killing running ones...",
              file=sys.stderr, flush=True)
        stop_running()
        pool.shutdown(wait=True, cancel_futures=True)
        print(f"Stopped after {len(rows)} of {len(jobs)} case run(s). No scorecard written.",
              file=sys.stderr)
        return 130
    pool.shutdown()

    folder = cases_repo / SCORECARD_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{datetime.now():%Y%m%d-%H%M%S}-{options.label}.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(summary(rows, options.runs))
    print(f"Scorecard: {path.relative_to(cases_repo).as_posix()}")
    return 0 if all(row["passed"] == "true" for row in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
