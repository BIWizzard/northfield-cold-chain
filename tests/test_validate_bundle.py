"""Tests for tools/validate_bundle.py, on small bundles in a temporary folder."""

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("id", "type", "title", "owner", "updated", "related")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


validate_bundle = load("validate_bundle", ROOT / "tools" / "validate_bundle.py")


def document(body="", **changes):
    """A document with full frontmatter. Set a field to None to leave its line out."""
    fields = {"id": "X-1", "type": "lane", "title": "A made-up lane", "owner": "Test desk",
              "updated": "2026-01-02", "related": "[]", **changes}
    lines = [f"{key}: {value}" for key, value in fields.items() if value is not None]
    return "\n".join(["---", *lines, "---", "", "# A made-up lane", "", body, ""])


class BundleTestCase(unittest.TestCase):
    """Builds a clean bundle: an index and two documents, X-1 and X-2."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.bundle = self.root / "knowledge"
        self.write("index.md", "# Index\n\n- [X-1](lanes/a.md)\n- [X-2](lanes/b.md)\n")
        self.a = self.write("lanes/a.md", document())
        self.b = self.write("lanes/b.md", document(id="X-2"))

    def write(self, name, text):
        path = self.bundle / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path


class ValidateBundleTest(BundleTestCase):
    def check(self, expected, only=None):
        self.assertEqual(validate_bundle.problems(self.bundle, only), expected)

    def test_clean_bundle(self):
        self.write("two words.txt", "Some text.\n")
        self.write("lanes/a.md", document("\n".join([
            "See [X-2](b.md), [a part of it](b.md#part), and [the same one](b.md \"A title\").",
            "Also [a text file](../two%20words.txt), [a site](https://example.com/none.md), and [above](#top).",
            "Write a link as `[text](nowhere.md)`.",
            "",
            "```",
            "[text](nowhere.md)",
            "```",
        ])))
        self.check([])

    def test_missing_frontmatter(self):
        cases = {"no block": "# A made-up lane\n", "no closing line": "---\nid: X-1\ntype: lane\n\n# A made-up lane\n"}
        for name, text in cases.items():
            with self.subTest(name):
                self.write("lanes/a.md", text)
                self.check(["knowledge/lanes/a.md: no frontmatter"])

    def test_missing_field(self):
        for field in FIELDS:
            for value in (None, ""):
                with self.subTest(field, value=value):
                    self.write("lanes/a.md", document(**{field: value}))
                    self.check([f"knowledge/lanes/a.md: missing {field}"])

    def test_related_forms(self):
        for value in ("[]", "[X-2]", "\n  - X-2\n  - X-3", "\n- X-2"):
            with self.subTest(value):
                self.write("lanes/a.md", document(related=value))
                self.check([])

    def test_unknown_type(self):
        self.write("lanes/a.md", document(type="route"))
        self.check(["knowledge/lanes/a.md: type route is not one of "
                    "sop, carrier, lane, product, data-dictionary, glossary"])

    def test_sop_needs_a_status(self):
        for status in (None, "old"):
            with self.subTest(status):
                self.write("lanes/a.md", document(type="sop", status=status))
                self.check(["knowledge/lanes/a.md: status must be current or superseded"])
        for status in ("current", "superseded"):
            with self.subTest(status):
                self.write("lanes/a.md", document(type="sop", status=status))
                self.check([])

    def test_broken_link(self):
        self.write("index.md", "[one](lanes/none.md)\n")
        self.write("lanes/a.md", document("[two](none.md) and [three](gone.md#part)"))
        self.check(["knowledge/index.md: broken link lanes/none.md",
                    "knowledge/lanes/a.md: broken link none.md",
                    "knowledge/lanes/a.md: broken link gone.md#part"])

    def test_index_and_readme_need_no_frontmatter(self):
        self.write("README.md", "# A bundle\n")
        self.check([])
        self.write("lanes/README.md", "# Lanes\n")
        self.check(["knowledge/lanes/README.md: no frontmatter"])

    def test_duplicate_id(self):
        for value in ("X-1", '"X-1"'):
            with self.subTest(value):
                self.write("lanes/b.md", document(id=value))
                self.check(["knowledge/lanes/a.md: id X-1 is also in knowledge/lanes/b.md"])
        with self.subTest("no id"):
            self.write("lanes/a.md", document(id=None))
            self.write("lanes/b.md", document(id=None))
            self.check(["knowledge/lanes/a.md: missing id", "knowledge/lanes/b.md: missing id"])

    def test_only_the_given_files(self):
        self.write("lanes/a.md", document(title=None))
        self.write("lanes/b.md", document(id="X-2", owner=None))
        self.check(["knowledge/lanes/b.md: missing owner"], only={self.b})
        self.write("lanes/b.md", document())
        self.check(["knowledge/lanes/a.md: id X-1 is also in knowledge/lanes/b.md"], only={self.b})

    def test_duplicate_id_in_other_files_is_left_out(self):
        self.write("lanes/b.md", document())
        other = self.write("lanes/c.md", document(id="X-3"))
        self.check([], only={other})

    def test_byte_order_mark_and_windows_line_endings(self):
        self.a.write_bytes(b"\xef\xbb\xbf" + document("[X-2](b.md)").replace("\n", "\r\n").encode("utf-8"))
        self.check([])


class CommandTest(BundleTestCase):
    def run_main(self, *paths, bundle=None):
        """The exit code and the printed lines."""
        output = io.StringIO()
        with mock.patch.object(validate_bundle, "BUNDLE", bundle or self.bundle), contextlib.redirect_stdout(output):
            code = validate_bundle.main([str(path) for path in paths])
        return code, output.getvalue().splitlines()

    def test_clean_exits_0(self):
        self.assertEqual(self.run_main(), (0, ["OK: 3 files checked"]))

    def test_problems_exit_1(self):
        self.write("lanes/a.md", document("[one](none.md)", title=None))
        self.assertEqual(self.run_main(), (1, ["knowledge/lanes/a.md: missing title",
                                               "knowledge/lanes/a.md: broken link none.md"]))

    def test_one_path(self):
        self.write("lanes/a.md", document(title=None))
        for name, bundle in (("plain", self.bundle), ("unresolved bundle", self.bundle / "lanes" / "..")):
            with self.subTest(name):
                self.assertEqual(self.run_main(self.b, bundle=bundle), (0, ["OK: 1 files checked"]))
                self.assertEqual(self.run_main(self.a, bundle=bundle), (1, ["knowledge/lanes/a.md: missing title"]))

    def test_bad_path_exits_2(self):
        outside = self.root / "outside.md"
        outside.write_text(document(), encoding="utf-8")
        cases = {"missing": self.bundle / "none.md", "outside": outside, "folder": self.bundle / "lanes",
                 "not .md": self.write("notes.txt", "Some text.\n")}
        for name, path in cases.items():
            with self.subTest(name), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as stopped:
                    self.run_main(path)
                self.assertEqual(stopped.exception.code, 2)

    def test_output_is_ascii(self):
        self.write("lanes/a.md", document("[one](caf\u00e9.md) and [two](none.md)"))
        self.assertEqual(self.run_main(), (1, ["knowledge/lanes/a.md: broken link caf?.md",
                                               "knowledge/lanes/a.md: broken link none.md"]))


class SopLimitsTest(unittest.TestCase):
    def test_sop_01_matches_thresholds(self):
        limits = json.loads((ROOT / "data" / "sop" / "thresholds.json").read_text(encoding="utf-8"))["categories"]
        lines = (ROOT / "knowledge" / "sop" / "sop-01.md").read_text(encoding="utf-8").splitlines()
        for category, limit in limits.items():
            with self.subTest(category):
                if limit["min_c"] is None:
                    allowed = f"{limit['max_c']} C or colder (no lower bound)"
                else:
                    allowed = f"{limit['min_c']} C to {limit['max_c']} C"
                row = f"| {category.capitalize()} | {allowed} | {limit['max_minutes_out_of_range']} minutes |"
                self.assertIn(row, lines)


if __name__ == "__main__":
    unittest.main()
