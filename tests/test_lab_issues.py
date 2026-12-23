"""Tests for the Lab 21 issues in setup/issues/lab-21/. The notes must match data/reference/."""

from collections import Counter
import contextlib
import csv
import importlib.util
import io
from pathlib import Path
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "data" / "reference"
LAB_21 = ["01-car-04.md", "02-car-02.md", "03-car-06.md", "04-ln-03.md", "05-ln-04.md", "06-ln-06.md"]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


team_fork = load("team_fork", ROOT / "setup" / "team_fork.py")


def topic_id(name):
    """`01-car-04.md` is about CAR-04."""
    return Path(name).stem.partition("-")[2].upper()


def rows(name):
    with (REFERENCE / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def tally(counts):
    return ", ".join(f"{key} {count}" for key, count in sorted(counts.items()))


def top(counts):
    """Every key with the highest count, ties included."""
    return [key for key, count in counts.items() if count == max(counts.values())]


class Lab21FactsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.carriers = {row["carrier_id"]: row["name"] for row in rows("carriers.csv")}
        cls.lanes = {row["lane_id"]: row for row in rows("lanes.csv")}
        cls.shipments = rows("shipments.csv")

    def issue(self, name):
        """An issue's topic ID, title, and body."""
        return topic_id(name), *team_fork.read_issue(team_fork.ISSUES / "lab-21" / name)

    def topic_shipments(self, topic):
        return [row for row in self.shipments if topic in (row["carrier_id"], row["lane_id"])]

    def expected_notes(self, topic):
        shipments = self.topic_shipments(topic)
        dates = [row["ship_date"] for row in shipments]
        lines = [f"- {len(shipments)} shipments, first ship date {min(dates)}, last {max(dates)}",
                 f"- by product: {tally(Counter(row['product_category'] for row in shipments))}"]
        if topic in self.carriers:
            counts = Counter(row["lane_id"] for row in shipments)
            lines += [f"- carrier ID: {topic}", f"- name: {self.carriers[topic]}", f"- by lane: {tally(counts)}"]
            for lane in map(self.lanes.get, top(counts)):
                lines.append(f"- {lane['lane_id']} goes from {lane['origin']} to {lane['destination']}, "
                             f"{lane['transit_hours']} hours in transit")
        else:
            lane = self.lanes[topic]
            counts = Counter(row["carrier_id"] for row in shipments)
            lines += [f"- lane ID: {topic}", f"- origin: {lane['origin']}", f"- destination: {lane['destination']}",
                      f"- transit time: {lane['transit_hours']} hours", f"- by carrier: {tally(counts)}"]
            lines += [f"- {carrier} is {self.carriers[carrier]}" for carrier in top(counts)]
        return lines

    def test_the_six_topics(self):
        self.assertEqual([path.name for path in team_fork.issue_files("lab-21")], LAB_21)

    def test_every_note_matches_the_reference_data(self):
        for name in LAB_21:
            with self.subTest(name):
                topic, _, body = self.issue(name)
                notes = [line for line in body.partition("## Source notes")[2].splitlines() if line.strip()]
                self.assertEqual(notes[:1], ["These notes come from the files in `data/reference/`."])
                self.assertEqual(sorted(notes[1:]), sorted(self.expected_notes(topic)))

    def test_title_and_path_match_the_topic(self):
        for name in LAB_21:
            with self.subTest(name):
                topic, title, body = self.issue(name)
                kind = "carrier" if topic in self.carriers else "lane"
                subject = self.carriers.get(topic, topic)
                self.assertEqual(title, f"[Lab 21] Write the {kind} document for {subject} from the source notes")
                self.assertIn(f"`knowledge/{kind}s/{topic.lower()}.md`", body)
                for text in ("w3-team", "knowledge/index.md", ".github/pull_request_template.md"):
                    self.assertIn(text, body)

    def test_no_shipment_id_is_counted_twice(self):
        counts = Counter(row["shipment_id"] for row in self.shipments)
        for name in LAB_21:
            with self.subTest(name):
                ids = [row["shipment_id"] for row in self.topic_shipments(topic_id(name))]
                self.assertEqual([shipment for shipment in ids if counts[shipment] > 1], [])


class Lab21PostingTest(unittest.TestCase):
    def test_setup_script_posts_all_six(self):
        posted = []

        def run(args, input=None):
            if args[:3] == ["gh", "issue", "list"]:
                return "[]"
            self.assertEqual(args[:3], ["gh", "issue", "create"])
            posted.append((args[args.index("--title") + 1], input))
            return f"https://github.com/owner/repo/issues/{len(posted)}\n"

        with mock.patch.object(team_fork, "run", run), contextlib.redirect_stdout(io.StringIO()):
            urls = team_fork.add_issues("owner/repo", "Lab 21", team_fork.issue_files("lab-21"))
        self.assertEqual(urls, [f"https://github.com/owner/repo/issues/{number}" for number in range(1, 7)])
        self.assertEqual(len({title for title, _ in posted}), 6)
        for title, body in posted:
            with self.subTest(title):
                self.assertTrue(title.startswith("[Lab 21] "))
                self.assertTrue(body)


class Lab21FilesTest(unittest.TestCase):
    TEMPLATE = ROOT / ".github" / "pull_request_template.md"

    def test_template_has_the_issue_line_and_three_sections(self):
        text = self.TEMPLATE.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("Closes #"))
        headings = [line for line in text.splitlines() if line.startswith("## ")]
        self.assertEqual(headings, ["## What changed", "## Source", "## How I checked it"])

    def test_readme_lists_the_setup_folder(self):
        self.assertIn("| `setup/` |", (ROOT / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
