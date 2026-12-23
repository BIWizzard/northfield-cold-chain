"""Check the documents in knowledge/ for missing frontmatter, broken links, and duplicate IDs.

    python tools/validate_bundle.py                         # every document
    python tools/validate_bundle.py knowledge/lanes/x.md    # only the ones you name

Exits 0 when there are no problems, 1 when there are, and 2 when a path isn't a document
in the bundle.
"""

import argparse
from pathlib import Path
import re
import sys
from urllib.parse import unquote

BUNDLE = Path(__file__).resolve().parents[1] / "knowledge"
FIELDS = ("id", "type", "title", "owner", "updated", "related")
TYPES = ("sop", "carrier", "lane", "product", "data-dictionary", "glossary")
STATUSES = ("current", "superseded")
NO_FRONTMATTER = ("README.md", "index.md")

# A fence with no closing line runs to the end of the file, as it does on GitHub.
FENCED_CODE = re.compile(r"^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?(?:^[ \t]*\1[`~]*[ \t]*$|\Z)", re.DOTALL | re.MULTILINE)
INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)")
LINK = re.compile(r"""\]\(\s*([^)\s]+)(?:\s+(?:"[^"]*"|'[^']*'))?\s*\)""")
SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")


def frontmatter(text: str) -> dict[str, str] | None:
    """The fields in a document's frontmatter, or None if it has no complete block."""
    lines = text.splitlines()
    if lines[:1] != ["---"] or "---" not in lines[1:]:
        return None
    fields: dict[str, str] = {}
    key = None
    for line in lines[1:lines.index("---", 1)]:
        if line.startswith((" ", "-")):
            if key is not None:
                fields[key] = f"{fields[key]} {line.strip()}".strip()
        elif ":" in line:
            key, _, value = line.partition(":")
            key = key.strip()
            fields[key] = value.strip().strip("\"'")
    return fields


def broken_links(path: Path, text: str) -> list[str]:
    """Each link target in the document, as written, that doesn't exist."""
    text = INLINE_CODE.sub("", FENCED_CODE.sub("", text))
    broken = []
    for target in LINK.findall(text):
        if target.startswith("#") or SCHEME.match(target):
            continue
        if not (path.parent / unquote(target.partition("#")[0])).exists():
            broken.append(target)
    return broken


def documents(bundle: Path) -> list[Path]:
    return sorted(path for path in bundle.rglob("*.md") if path.is_file())


def field_problems(fields: dict[str, str] | None) -> list[str]:
    """What is wrong with one document's frontmatter."""
    if fields is None:
        return ["no frontmatter"]
    found = [f"missing {field}" for field in FIELDS if not fields.get(field)]
    kind = fields.get("type")
    if kind and kind not in TYPES:
        found.append(f"type {kind} is not one of {', '.join(TYPES)}")
    if kind == "sop" and fields.get("status") not in STATUSES:
        found.append(f"status must be {' or '.join(STATUSES)}")
    return found


def problems(bundle: Path, only: set[Path] | None = None) -> list[str]:
    """One line for each problem in the files in `only`, or in every file when it is None."""
    scope = None if only is None else {path.resolve() for path in only}
    found = []
    owners: dict[str, list[str]] = {}
    in_scope = set()
    for path in documents(bundle):
        name = path.relative_to(bundle.parent).as_posix()
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        needs_fields = path.parent != bundle or path.name not in NO_FRONTMATTER
        fields = frontmatter(text)
        if needs_fields and fields and fields.get("id"):
            owners.setdefault(fields["id"], []).append(name)
        if scope is not None and path.resolve() not in scope:
            continue
        in_scope.add(name)
        if needs_fields:
            found += [f"{name}: {problem}" for problem in field_problems(fields)]
        found += [f"{name}: broken link {target}" for target in broken_links(path, text)]
    # IDs are compared across the whole bundle, so a new document can't reuse an old ID.
    for id_, names in owners.items():
        if len(names) > 1 and in_scope.intersection(names):
            found.append(f"{names[0]}: id {id_} is also in {', '.join(names[1:])}")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="*", type=Path, help="documents to check; all of them if you name none")
    options = parser.parse_args(argv)
    bundle = BUNDLE.resolve()
    only = {path.resolve() for path in options.paths}
    for path in options.paths:
        full = path.resolve()
        if not (full.is_file() and full.suffix == ".md" and full.is_relative_to(bundle)):
            parser.error(f"{path} is not a .md file in {bundle.name}/")
    found = problems(bundle, only or None)
    for line in found:
        # A document can hold characters that a Windows terminal can't print.
        print(line.encode("ascii", "replace").decode("ascii"))
    if found:
        return 1
    print(f"OK: {len(only or documents(bundle))} files checked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
