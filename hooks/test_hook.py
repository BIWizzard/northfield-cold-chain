"""Run synthetic events through a hook and report each fixture's result."""

import argparse
from datetime import datetime
import functools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "hooks" / "fixtures"


# Each audit fixture starts with this record already in audit.jsonl, so a hook
# that overwrites the file instead of appending to it fails.
SEED_RECORD = {
    "timestamp": "2026-01-01T00:00:00Z", "event": "PostToolUse", "tool_name": "Seed",
    "tool_use_id": "seed", "summary": "an earlier record that must survive",
}
SEED_LINE = json.dumps(SEED_RECORD)

# The files in fixtures/secrets/ hold these names, never anything shaped like a
# credential. The harness puts a made-up value in place of each name.
FAKE_CREDENTIALS = {
    "{{AWS_KEY}}": "AKIA" + "EXAMPLE1" * 2,
    "{{ANTHROPIC_KEY}}": "sk-ant-" + "made-up-" * 4,
    "{{GITHUB_GHP}}": "ghp_" + "madeup" * 6,
    "{{GITHUB_GHO}}": "gho_" + "madeup" * 6,
    "{{PRIVATE_KEY}}": "-----BEGIN " + "RSA PRIVATE KEY-----",
    "{{PASSWORD}}": "password=" + "made-up-value",
}


def read_fixture(path):
    text = path.read_text(encoding="utf-8")
    for name, value in FAKE_CREDENTIALS.items():
        text = text.replace(name, value)
    return json.loads(text)


def git_env():
    """An environment where Git ignores this laptop's settings and any other repo."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    who = {f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER")
           for key, value in (("NAME", "Fixture"), ("EMAIL", "fixture@example.com"))}
    return env | who | {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


@functools.cache
def start_repo():
    """A temporary repo with one commit. Making it is slow, so each fixture copies it."""
    folder = tempfile.TemporaryDirectory(prefix="hook-test-", ignore_cleanup_errors=True)
    run_git(folder.name, "init", "--quiet", "--template=")
    run_git(folder.name, "commit", "--quiet", "--allow-empty", "--message", "Start")
    return folder  # the cache keeps it until the harness exits


def run_git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, env=git_env(), check=True, capture_output=True, timeout=30)


def make_repo(repo, fixture):
    """Make a repo with the fixture's staged and unstaged files."""
    shutil.copytree(start_repo().name, repo)
    for part in ("staged", "unstaged"):
        for name, text in fixture.get(part, {}).items():
            (repo / name).write_text(text, encoding="utf-8")
        if part == "staged" and part in fixture:
            run_git(repo, "add", ".")


def reason_result(fixture, stderr):
    """Return a failure reason, or an empty string if the hook gave the right reason."""
    if any(value.removeprefix("password=") in stderr for value in FAKE_CREDENTIALS.values()):
        return "the reason shows the credential"
    missing = [text for text in fixture.get("expect_reason", []) if text not in stderr]
    return f"the reason doesn't say {missing}" if missing else ""


def audit_result(project, event):
    """Return a failure reason, or an empty string for a valid appended record."""
    try:
        lines = (project / "audit.jsonl").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        return f"audit.jsonl unreadable or missing: {exc}"
    if not lines or lines[0] != SEED_LINE:
        return "audit.jsonl lost the record that was already there; append instead of overwriting"
    if len(lines) != 2:
        return f"expected one new line in audit.jsonl; found {len(lines) - 1}"
    try:
        record = json.loads(lines[1])
    except ValueError:
        return "audit.jsonl contains invalid JSON"
    fields = {"timestamp", "event", "tool_name", "tool_use_id", "summary"}
    if not isinstance(record, dict) or not fields.issubset(record):
        return "audit record is missing required fields"
    if record["event"] != event["hook_event_name"]:
        return "audit event does not match the event's hook_event_name"
    if record["tool_name"] != event["tool_name"] or record["tool_use_id"] != event["tool_use_id"]:
        return "audit tool_name or tool_use_id does not match the event"
    timestamp = record["timestamp"]
    try:
        if not isinstance(timestamp, str) or not timestamp.endswith("Z"):
            return "audit timestamp must be UTC ISO-8601 ending in Z"
        datetime.fromisoformat(timestamp[:-1] + "+00:00")
    except ValueError:
        return "audit timestamp is not ISO-8601"
    tool_input = event["tool_input"]
    full_summary = None
    if event["tool_name"] in ("Bash", "PowerShell"):
        full_summary = tool_input["command"]
    elif event["tool_name"] in ("Read", "Write", "Edit"):
        full_summary = tool_input["file_path"]
    summary = record["summary"]
    if not isinstance(summary, str) or not summary:
        return "audit summary must be a non-empty string"
    if len(summary) > 200 and summary != full_summary:
        return "audit summary exceeds 200 characters without matching the command or file path"
    return ""


def run_fixture(hook_name, hook_path, fixture, project):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(project.resolve()))
    event = fixture["event"]
    expected_exit = 0 if hook_name == "audit_log" else fixture["expect_exit"]
    expected = f"exit {expected_exit}"
    if hook_name == "audit_log":
        expected += " and one valid audit record appended"
        (project / "audit.jsonl").write_text(SEED_LINE + "\n", encoding="utf-8")
    if hook_name == "commit_secret_guard":
        env = git_env() | {"CLAUDE_PROJECT_DIR": env["CLAUDE_PROJECT_DIR"]}
        make_repo(project / "repo", fixture)
        event = dict(event, cwd=str(project / fixture.get("folder", "repo")))
    try:
        completed = subprocess.run(
            [sys.executable, str(hook_path)], input=json.dumps(event),
            text=True, capture_output=True, env=env, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        stderr = repr(getattr(exc, "stderr", None))
        return False, f"expected {expected}; could not run hook: {exc}; stderr: {stderr}"
    problems = []
    if completed.returncode != expected_exit:
        problems.append(f"exit {completed.returncode}")
    if hook_name == "audit_log":
        problem = audit_result(project, fixture["event"])
        if problem:
            problems.append(problem)
    if hook_name == "commit_secret_guard":
        problem = reason_result(fixture, completed.stderr)
        if problem:
            problems.append(problem)
    if problems:
        stderr = repr(completed.stderr.strip()) if completed.stderr.strip() else "(empty)"
        return False, f"expected {expected}; actual {'; '.join(problems)}; stderr: {stderr}"
    return True, ""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hook", choices=("claim_guard", "audit_log", "sql_guard", "commit_secret_guard"))
    args = parser.parse_args(argv)
    hook_dir = FIXTURES / {"sql_guard": "sql", "commit_secret_guard": "secrets"}.get(args.hook, args.hook)
    # Fixtures in plumbing/ already pass before Lab 7; they guard against regressions.
    # The other hooks have no plumbing/ folder, so their fixtures print without headings.
    groups = [("Lab 7 fixtures", sorted(hook_dir.glob("*.json"))),
              ("Plumbing fixtures (already pass; keep them passing)",
               sorted((hook_dir / "plumbing").glob("*.json")))]
    fixture_paths = [path for _, paths in groups for path in paths]
    if not fixture_paths:
        print(f"FAIL {args.hook}: expected fixtures; found none")
        print("0 passed, 1 failed")
        return 1
    show_headings = all(paths for _, paths in groups)
    passed = 0
    for heading, paths in groups:
        if show_headings:
            print(f"== {heading} ==")
        for fixture_path in paths:
            fixture = read_fixture(fixture_path)
            hook_path = ROOT / "hooks" / f"{args.hook}.py"
            if args.hook in ("audit_log", "commit_secret_guard"):
                with tempfile.TemporaryDirectory(prefix="hook-test-") as directory:
                    success, detail = run_fixture(args.hook, hook_path, fixture, Path(directory))
            else:
                success, detail = run_fixture(args.hook, hook_path, fixture, FIXTURES / "project")
            passed += success
            status = "PASS" if success else "FAIL"
            print(f"{status} {fixture['name']}" + (f": {detail}" if detail else ""))
    failed = len(fixture_paths) - passed
    print(f"{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
