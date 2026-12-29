"""Check the project settings and the subagent and skill files that go with them."""

import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
SETTINGS = ROOT / ".claude/settings.json"
TEMPLATE = ROOT / "templates/AGENT.md"
LANE_INVESTIGATOR = ROOT / ".claude/agents/lane-investigator.md"
CARRIER_NOTES_RULE = ".claude/rules/carrier-notes.md"
NOTE_SKILLS = [ROOT / ".claude/skills/shipment-lookup/SKILL.md", ROOT / ".claude/skills/excursion-assessment/SKILL.md"]
KNOWLEDGE_TEMPLATE = ROOT / "templates/knowledge-lookup/SKILL.md"
KNOWLEDGE_SKILL = ROOT / ".claude/skills/knowledge-lookup/SKILL.md"
READ_ONLY_TOOLS = {"Read", "Grep", "Glob"}
WAREHOUSE = "mcp__northfield-warehouse"
CURATED_TOOLS = {"get_shipment", "list_shipments", "get_readings", "list_carriers", "list_lanes"}


def frontmatter(path):
    """The `key: value` lines between the opening and closing `---`, as a dict."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        raise AssertionError(f"{path.name} has no frontmatter")
    fields = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return fields
        if line.strip() and not line.lstrip().startswith("#"):
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip()
    raise AssertionError(f"{path.name} has no closing ---")


def tool_names(value):
    return {name.strip() for name in value.split(",") if name.strip()}


def command_patterns(rules, tool):
    """The patterns of the rules in one list that name `tool`, such as `Bash`."""
    matches = [re.fullmatch(tool + r"\((.*)\)", rule) for rule in rules]
    return {match.group(1) for match in matches if match}


def rule_matches(pattern, command):
    """Match a command rule as https://code.claude.com/docs/en/permissions describes."""
    if pattern.endswith(" *") and pattern.count("*") == 1 and command == pattern[:-2]:
        return True
    return re.fullmatch(".*".join(map(re.escape, pattern.split("*"))), command, re.DOTALL) is not None


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        self.permissions = self.settings.get("permissions", {})

    def rule_lists(self):
        for name in ("allow", "deny", "ask"):
            yield name, self.permissions.get(name, [])

    def test_settings_parse(self):
        self.assertIsInstance(self.settings, dict)
        for name, rules in self.rule_lists():
            with self.subTest(list=name):
                self.assertIsInstance(rules, list)

    def test_command_rules_come_in_pairs(self):
        for name, rules in self.rule_lists():
            with self.subTest(list=name):
                self.assertEqual(command_patterns(rules, "Bash"), command_patterns(rules, "PowerShell"))

    def test_rules_say_python(self):
        for name, rules in self.rule_lists():
            for rule in rules:
                with self.subTest(list=name, rule=rule):
                    self.assertNotIn("python3", rule)

    def test_only_curated_warehouse_tools_are_allowed(self):
        allowed = {rule for rule in self.permissions.get("allow", []) if rule.startswith("mcp__")}
        self.assertEqual(allowed, {f"{WAREHOUSE}__{tool}" for tool in CURATED_TOOLS})

    def test_run_sql_is_not_allowed(self):
        # A rule for the whole server, with or without `__*`, would allow run_sql too.
        for rule in (WAREHOUSE, f"{WAREHOUSE}__*", f"{WAREHOUSE}__run_sql"):
            with self.subTest(rule=rule):
                self.assertNotIn(rule, self.permissions.get("allow", []))

    def test_push_rules(self):
        # This checks the patterns, not Claude Code itself.
        commands = {
            "deny": ["team main", "origin main", "--dry-run team main", "team --dry-run main", "team main --dry-run",
                     "-u team main", "team main 2>&1", "team w3-team", "team w3-team --dry-run", "team HEAD:w3-team",
                     "--force", "-f", "--force-with-lease team car-04", "team car-04 --force", "team car-04 -f",
                     "-uf team car-04", "-fu team car-04", "team +car-04"],
            "ask": ["", "team car-04", "-u team car-04", "--dry-run team car-04", "-u team HEAD",
                    "team fix-domain-name", "team main-index", "team my-main", "team feature/main-index",
                    "team fix-w3-lane", "team half-finished",
                    # Known gaps, listed in .claude/settings.md: these reach main, and no deny rule matches.
                    "team HEAD:main", "team refs/heads/main"],
        }
        for expected, endings in commands.items():
            for ending in endings:
                command = f"git push {ending}".strip()
                with self.subTest(command):
                    found = next((name for name in ("deny", "ask", "allow")
                                  if any(rule_matches(pattern, command)
                                         for pattern in command_patterns(self.permissions[name], "Bash"))), None)
                    self.assertEqual(found, expected)

    def test_commit_secret_guard_runs_before_both_shells(self):
        wired = {group["matcher"] for group in self.settings["hooks"]["PreToolUse"] for hook in group["hooks"]
                 if hook["command"] == 'python "${CLAUDE_PROJECT_DIR}/hooks/commit_secret_guard.py"'}
        self.assertEqual(wired, {"Bash|PowerShell"})


class AgentTests(unittest.TestCase):
    def test_template_has_every_field(self):
        fields = frontmatter(TEMPLATE)
        for key in ("name", "description", "tools", "model"):
            with self.subTest(field=key):
                self.assertTrue(fields.get(key), f"templates/AGENT.md has no {key}")

    def test_template_tools_are_read_only(self):
        tools = tool_names(frontmatter(TEMPLATE).get("tools", ""))
        self.assertTrue(tools)
        self.assertLessEqual(tools, READ_ONLY_TOOLS)

    def test_lane_investigator(self):
        if not LANE_INVESTIGATOR.exists():
            self.skipTest("no .claude/agents/lane-investigator.md yet")
        fields = frontmatter(LANE_INVESTIGATOR)
        self.assertEqual(fields.get("name"), "lane-investigator")
        self.assertEqual(tool_names(fields.get("tools", "")), READ_ONLY_TOOLS)
        self.assertEqual(fields.get("model"), "sonnet")


class SkillTests(unittest.TestCase):
    def test_note_skills_point_at_the_carrier_notes_rule(self):
        # The rule loads by path only for the CSV, and the warehouse serves the same notes.
        for path in NOTE_SKILLS:
            with self.subTest(skill=path.parent.name):
                self.assertIn(CARRIER_NOTES_RULE, path.read_text(encoding="utf-8"))
        self.assertTrue((ROOT / CARRIER_NOTES_RULE).is_file())

    def test_knowledge_lookup_template_and_skill(self):
        headings = ["## When to use", "## Steps", "## Output", "## References"]
        for path in (KNOWLEDGE_TEMPLATE, KNOWLEDGE_SKILL):
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                if path == KNOWLEDGE_SKILL and not path.exists():
                    self.skipTest("no .claude/skills/knowledge-lookup/SKILL.md yet")
                fields = frontmatter(path)
                self.assertEqual(fields.get("name"), "knowledge-lookup")
                self.assertTrue(fields.get("description"))
                text = path.read_text(encoding="utf-8")
                self.assertEqual([line for line in text.splitlines() if line.startswith("## ")], headings)
                self.assertIn("knowledge/index.md", text)


if __name__ == "__main__":
    unittest.main()
