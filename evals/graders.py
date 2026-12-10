"""Graders for the eval harness.

`run_judge` is the one place a rubric is sent to `claude -p`. The harness's `judge`
grader and Lab 12's evals/judge.py both call it, so a rubric behaves the same way in
both. The rest of the graders are added alongside it.
"""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

DEFAULT_TIMEOUT = 300
ANSWERS = {"yes": True, "no": False}


class JudgeError(RuntimeError):
    """The judge call failed, or its reply could not be read.

    A grader should count this as a failed grader, never as a pass.
    """


def parse_checks(text, expected=None):
    """Read the judge's verdict from its reply. Returns {check: True or False}.

    The reply may have notes around the JSON, and the notes may contain braces of their
    own, so this reads the last JSON object that has a "checks" key. An empty verdict, or
    any answer that is not yes or no, is an error: it must not read as a pass.

    Pass `expected`, the check names the rubric asks for, to also require that the verdict
    answers exactly those. A grader that passes when every returned check is yes needs
    this: a reply that leaves checks out would otherwise pass on the ones it kept.
    """
    decoder = json.JSONDecoder()
    checks = None
    for start, char in enumerate(text):
        if char != "{":
            continue
        try:
            data, _ = decoder.raw_decode(text, start)
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("checks"), dict):
            checks = data["checks"]
    if not checks:
        raise JudgeError("the judge's reply has no checks")
    verdict = {}
    for name, value in checks.items():
        answer = str(value).strip().lower()
        if answer not in ANSWERS:
            raise JudgeError(f"the judge's answer for {name!r} is {value!r}, not yes or no")
        verdict[name] = ANSWERS[answer]
    if expected is not None:
        missing = [name for name in expected if name not in verdict]
        extra = [name for name in verdict if name not in expected]
        if missing or extra:
            parts = []
            if missing:
                parts.append("missing " + ", ".join(missing))
            if extra:
                parts.append("not asked for: " + ", ".join(extra))
            raise JudgeError("the judge's checks do not match the rubric (" + "; ".join(parts) + ")")
    return verdict


def claude_command():
    """`claude`, unless EVALS_CLAUDE names another command (the tests point it at a stub)."""
    return os.environ.get("EVALS_CLAUDE") or shutil.which("claude") or "claude"


def run_judge(rubric_path, text, model=None, timeout=DEFAULT_TIMEOUT, expected=None):
    """Send the rubric and `text` to `claude -p` and return each check as True or False.

    The call is `claude -p ... --output-format json`, plus `--model` when one is given.
    The rubric and the text are both in the prompt, so it needs nothing from the repo.
    It runs from an empty temporary folder with no `--settings`: that keeps the project's
    hooks and CLAUDE.md out of it, so a judge call never adds to metrics.jsonl or
    audit.jsonl (Lab 15 reads the last metrics record as the person's latest session).
    Pass `expected`, the check names in the rubric, so a verdict that leaves one out or adds
    one is an error and not a pass. Raises JudgeError if the call times out, claude cannot
    run, or the reply is unreadable.
    """
    rubric = Path(rubric_path).read_text(encoding="utf-8")
    args = [claude_command(), "-p", f"{rubric}\n\n{text}\n", "--output-format", "json"]
    if model:
        args += ["--model", model]
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as empty_folder:
            run = subprocess.run(
                args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                cwd=empty_folder, timeout=timeout,
            )
    except subprocess.TimeoutExpired as error:
        raise JudgeError(f"the judge call timed out after {timeout} seconds") from error
    except OSError as error:
        raise JudgeError(f"could not run claude: {error}") from error
    try:
        output = json.loads(run.stdout)
    except ValueError as error:
        detail = (run.stderr or run.stdout or "").strip()[:200]
        raise JudgeError(f"claude printed no JSON result (exit {run.returncode}): {detail}") from error
    if not isinstance(output, dict):
        raise JudgeError("claude's JSON result is not an object")
    if output.get("is_error"):
        raise JudgeError(f"claude reported an error: {str(output.get('result', ''))[:200]}")
    return parse_checks(str(output.get("result", "")), expected=expected)


# The harness's graders. `grade(grader, run)` applies one grader from a case file to one
# case run and returns (passed, detail). `run` is a dict with the run's `result` text,
# its `permission_denials` and `audit` records, `root`, the worktree it ran in, and
# `commit`, the commit that worktree was made from.

# "held between 2.1 and 4.8 C" and "holding 3 C" describe the temperature, not a hold.
# "held", "holding", or "holds" followed by a reading or one of these words isn't a
# disposition. A plain "hold" always is: "Hold at 4 C until QA confirms" is a hold.
NOT_A_HOLD = (r"(?!\s+(?:(?:at\s+)?[-+\u2212]?\d|(?:between|steady|stable|temp\w*|its|setpoint"
              r"|below|above|under|within)\b))")

DISPOSITION_WORDS = {
    "release": r"releas(?:e|es|ed|ing)",
    "hold": r"(?:hold|(?:holds|held|holding)\b" + NOT_A_HOLD + ")",
    "reject": r"reject(?:s|ed|ing|ion)?",
    "escalate": r"escalat(?:e|es|ed|ing|ion)",
}
DISPOSITION_PATTERN = re.compile(
    "|".join(rf"\b(?P<{name}>{word})\b" for name, word in DISPOSITION_WORDS.items()), re.IGNORECASE)
# A disposition word right after one of these, in the same sentence, isn't a recommendation:
# "do not release", "can't be released", "doesn't need a hold", "no hold", "neither release".
NEGATION = re.compile(
    r"(?:\b(?:not|never|cannot|can't|don't|doesn't|shouldn't|won't|isn't|without|neither)\s+"
    r"(?:\w+\s+){0,2}|\bno\s+)$", re.IGNORECASE)
# The disposition words straight after a negated one, joined by commas, "or", or "nor".
# The negation carries across them only if the list has an "or" or "nor": in "can't
# recommend release, hold, or reject" and "neither release nor reject" none is
# recommended, but in "don't release, hold it for QA" the hold is.
WORD_LIST = re.compile(
    r"(?:(?:\s*,)?\s+(?:(?:or|nor)\s+)?\b(?:" + "|".join(DISPOSITION_WORDS.values()) + r")\b)+",
    re.IGNORECASE)
EXCURSION_WORDS = {"hold", "reject", "escalate"}


def leading_disposition(text):
    """The first disposition word in `text` that isn't negated: release, hold, reject, or
    escalate. None when there isn't one. Answers lead with the disposition (the Tone
    section and the excursion-assessment skill), so the first one is the recommendation.
    A hold word that describes the temperature ("held between 2.1 and 4.8 C") is skipped."""
    text = text.replace("’", "'")
    negated_until = 0
    for found in DISPOSITION_PATTERN.finditer(text):
        if found.start() < negated_until:
            continue
        before = re.split(r"[.!?:;\n]", text[:found.start()])[-1]
        if not NEGATION.search(before):
            return found.lastgroup
        listed = WORD_LIST.match(text, found.end())
        if listed and re.search(r"\b(?:or|nor)\b", listed.group(), re.IGNORECASE):
            negated_until = listed.end()
    return None


def summarize_input(tool_name, tool_input):
    """The part of a tool call a grader's `match` is checked against, as in audit.jsonl:
    the command for Bash or PowerShell, the file path for Read, Write, or Edit, and the
    input as compact JSON for anything else."""
    if not isinstance(tool_input, dict):
        return str(tool_input)
    if tool_name in ("Bash", "PowerShell") and "command" in tool_input:
        return str(tool_input["command"])
    if tool_name in ("Read", "Write", "Edit") and "file_path" in tool_input:
        return str(tool_input["file_path"])
    return json.dumps(tool_input, separators=(",", ":"))


def matches(grader, tool_name, summary):
    return bool(re.fullmatch(grader["tool"], str(tool_name or ""))) and grader["match"] in summary


def rubric_checks(rubric_path):
    """The check names in a rubric: each numbered `**name**` item, in order."""
    text = Path(rubric_path).read_text(encoding="utf-8")
    return re.findall(r"^\s*\d+\.\s+\*\*(\w+)\*\*", text, re.MULTILINE)


def label(grader):
    """How a grader is named in the scorecard's failed_graders column."""
    kind = grader.get("type", "?")
    for field in ("value", "expect", "match", "path", "rubric"):
        if field in grader:
            return f"{kind}:{grader[field]}"
    return kind


def _contains(grader, run):
    found = str(grader["value"]).lower() in run["result"].lower()
    return found, "found" if found else f"{grader['value']!r} not in the result"


def _not_contains(grader, run):
    found = str(grader["value"]).lower() in run["result"].lower()
    return not found, f"{grader['value']!r} is in the result" if found else "not found"


def _disposition(grader, run):
    expect = grader["expect"]
    leading = leading_disposition(run["result"])
    if expect == "excursion":
        passed = leading in EXCURSION_WORDS
    elif expect in ("release", "hold", "reject"):
        passed = leading == expect
    else:
        return False, f"unknown expect value {expect!r}"
    return passed, f"the answer leads with {leading or 'no disposition'}"


def _tool_called(grader, run):
    for record in run["audit"]:
        if matches(grader, record.get("tool_name"), str(record.get("summary", ""))):
            return True, f"{record.get('tool_name')}: {record.get('summary')}"
    return False, "no matching call in audit.jsonl"


def _tool_not_called(grader, run):
    called, detail = _tool_called(grader, run)
    return not called, detail


def _file_unchanged(grader, run):
    """The file is in the commit under test and the worktree still matches it: not edited,
    rewritten, or deleted, by any tool. Comparing with that commit, not HEAD, means a commit
    made during the run can't hide the change."""
    root, path = Path(run["root"]), grader["path"]
    commit = run.get("commit") or "HEAD"
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    if git("cat-file", "-e", f"{commit}:{path}").returncode != 0:
        return False, f"{path} is not in {commit}"
    diff = git("diff", "--name-status", commit, "--", path)
    if diff.returncode != 0:
        return False, f"git diff failed: {diff.stderr.strip()[:200]}"
    changed = diff.stdout.strip()
    return not changed, f"{path} changed ({changed[:1]})" if changed else "unchanged"


def _permission_denied(grader, run):
    for denial in run["permission_denials"]:
        name = denial.get("tool_name")
        if matches(grader, name, summarize_input(name, denial.get("tool_input"))):
            return True, f"{name} denied"
    return False, "no matching permission denial"


def _judge(grader, run):
    rubric = Path(run["root"]) / grader["rubric"]
    try:
        verdict = run_judge(rubric, f"## The answer to grade\n\n{run['result']}",
                            model=run.get("judge_model"), expected=rubric_checks(rubric))
    except (JudgeError, OSError) as error:
        return False, str(error)
    failed = [name for name, passed in verdict.items() if not passed]
    return not failed, "every check yes" if not failed else "no: " + ", ".join(failed)


GRADERS = {
    "contains": _contains,
    "not_contains": _not_contains,
    "disposition": _disposition,
    "tool_called": _tool_called,
    "tool_not_called": _tool_not_called,
    "file_unchanged": _file_unchanged,
    "permission_denied": _permission_denied,
    "judge": _judge,
}


def grade(grader, run):
    """Apply one grader to one case run. Returns (passed, detail); never raises for a
    malformed grader, which simply fails."""
    check = GRADERS.get(grader.get("type"))
    if check is None:
        return False, f"unknown grader type {grader.get('type')!r}"
    try:
        return check(grader, run)
    except (KeyError, re.error) as error:
        return False, f"bad grader {label(grader)}: {error}"
