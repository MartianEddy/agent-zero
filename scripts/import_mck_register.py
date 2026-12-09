#!/usr/bin/env python
"""Turn the Media Council of Kenya "Media Houses Register" PDF into a CSV of candidates.

    python scripts/import_mck_register.py register.pdf [-o docs/product/mck-register-candidates.csv]

The CSV has the columns name, mck_number, category, domain, status. ``domain`` is always empty
and ``status`` always says a person must match the domain: the register lists no websites
(docs/product/media-council-integration.md, pain point 8), and a domain is never inferred from
a name. This script never reads or writes source_tiers.json or source_registry_meta.json, and
refuses an output path with either name.

The PDF is a table, and text extraction loses the columns, so parsing is defensive: a row is a
line that holds an MCK number (MCKMH plus digits); the name is the text before it on the same
line, or the line above when the name wraps. Anything that cannot be read is listed in the
report instead of being guessed. Check the counts against the section totals the PDF prints.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

STATUS = "CANDIDATE: domain to be matched by a person"
COLUMNS = ("name", "mck_number", "category", "domain", "status")
DEFAULT_OUTPUT = Path("docs/product/mck-register-candidates.csv")
FORBIDDEN_OUTPUT_NAMES = {"source_tiers.json", "source_registry_meta.json"}

_NUMBER = re.compile(r"\bMCK\s*MH\s*[-/]?\s*(\d{1,6})\b", re.IGNORECASE)
_SERIAL = re.compile(r"^\s*\d{1,4}[.)]?\s+")
_ADDRESS = re.compile(r"\bP\.?\s*O\.?\s*BOX\b|\bBOX\s+\d+|\b\d{5}\b|^\W*$", re.IGNORECASE)
_HEADINGS = (
    (re.compile(r"multi-?\s*media", re.I), "Multimedia enterprise"),
    (re.compile(r"television|\btv\b", re.I), "TV station"),
    (re.compile(r"radio", re.I), "Radio station"),
    (re.compile(r"communications?\s+agenc", re.I), "Communications agency"),
    (re.compile(r"production\s+house", re.I), "Production house"),
    (re.compile(r"print", re.I), "Print media house"),
    (re.compile(r"foreign", re.I), "Foreign media house"),
    (re.compile(r"digital", re.I), "Digital media platform"),
)
_TABLE_HEAD = re.compile(
    r"\b(postal\s+address|mck\s+(?:no|number)|register(?:ed)?\s+20\d\d)\b", re.I
)
_HEADING_WORDS = re.compile(r"\b(stations?|houses?|enterprises?|agenc\w+|platforms?|media)\b", re.I)


@dataclass
class ParseResult:
    rows: list[dict[str, str]] = field(default_factory=list)
    unparsed: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    # MCK numbers whose name was joined from two lines; a person should check them.
    joined: list[str] = field(default_factory=list)
    expected: dict[str, int] = field(default_factory=dict)


def _heading(line: str) -> tuple[str, int | None] | None:
    if _NUMBER.search(line) or len(line) > 80 or not _HEADING_WORDS.search(line):
        return None
    for pattern, category in _HEADINGS:
        if pattern.search(line):
            count = re.search(r"\b(\d{1,4})\b", line)
            return category, int(count.group(1)) if count else None
    return None


def _clean(text: str) -> str:
    text = _SERIAL.sub("", text.strip())
    return re.sub(r"\s+", " ", text).strip(" ,;:|-\u2013\t")


def parse_register_text(pages: list[str]) -> ParseResult:
    result = ParseResult()
    seen: set[str] = set()
    category = ""
    previous = ""
    for page in pages:
        for raw in page.splitlines():
            line = raw.strip()
            if not line:
                continue
            heading = _heading(line)
            if heading:
                category = heading[0]
                if heading[1] is not None:
                    result.expected[category] = heading[1]
                previous = ""
                continue
            matches = list(_NUMBER.finditer(line))
            if not matches:
                if _TABLE_HEAD.search(line):
                    previous = ""
                elif re.search(r"[A-Za-z]{3}", line) and not _ADDRESS.search(line):
                    previous = _clean(line)  # may be the first line of a wrapped name
                else:
                    previous = ""
                continue
            if len(matches) > 1:
                result.unparsed.append(line)  # two rows merged into one line
                previous = ""
                continue
            match = matches[0]
            name = _clean(line[: match.start()])
            number = f"MCKMH{match.group(1)}"
            fragment = len(name.split()) <= 3
            if previous and (
                len(name) < 3
                or name[:1].islower()
                or (fragment and len(previous.split()) >= 3 and not re.search(r"[\d,]", previous))
            ):
                name = _clean(previous + " " + name)  # a wrapped name
                result.joined.append(number)
            previous = ""
            if len(name) < 3 or not re.search(r"[A-Za-z]{2}", name):
                result.unparsed.append(line)
                continue
            if number in seen:
                result.duplicates.append(number)
                continue
            seen.add(number)
            result.rows.append(
                {
                    "name": name,
                    "mck_number": number,
                    "category": category or "UNKNOWN",
                    "domain": "",
                    "status": STATUS,
                }
            )
    return result


def extract_pages(pdf_path: Path) -> list[str]:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    pages = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception as error:  # a damaged page must not stop the others
            print(f"warning: could not read a page: {error}", file=sys.stderr)
            pages.append("")
    return pages


def _safe_cell(value: str) -> str:
    # A spreadsheet would run a cell that starts with these as a formula.
    return "'" + value if value[:1] in {"=", "+", "-", "@"} else value


def write_csv(rows: list[dict[str, str]], output: Path) -> None:
    if output.name in FORBIDDEN_OUTPUT_NAMES:
        raise SystemExit(f"refusing to write {output.name}: candidates never go into the registry")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "name": _safe_cell(row["name"])})


def report(result: ParseResult) -> str:
    lines = [f"Parsed {len(result.rows)} candidates."]
    counts = Counter(row["category"] for row in result.rows)
    for category, found in sorted(counts.items()):
        expected = result.expected.get(category)
        note = "" if expected is None else f" (heading says {expected})"
        mismatch = " <-- check" if expected is not None and expected != found else ""
        lines.append(f"  {category}: {found}{note}{mismatch}")
    if result.duplicates:
        lines.append(
            f"{len(result.duplicates)} repeated MCK number(s) skipped: "
            + ", ".join(sorted(set(result.duplicates)))
        )
    if result.joined:
        lines.append(
            f"{len(result.joined)} name(s) were joined from two lines; check them: "
            + ", ".join(result.joined)
        )
    lines.append(f"{len(result.unparsed)} line(s) with an MCK number could not be parsed:")
    lines.extend(f"  - {line[:160]}" for line in result.unparsed)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("pdf", type=Path, help="the Media Houses Register PDF")
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    if not args.pdf.is_file():
        print(f"error: {args.pdf} is not a file", file=sys.stderr)
        return 2
    result = parse_register_text(extract_pages(args.pdf))
    write_csv(result.rows, args.output)
    print(report(result))
    print(f"Wrote {args.output}. Domains are empty on purpose: a person matches each one.")
    return 0 if result.rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
