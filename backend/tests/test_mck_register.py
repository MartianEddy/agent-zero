"""The register importer, tested on synthetic text and a synthetic PDF (never the real file)."""

import csv
import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "import_mck_register.py"
spec = importlib.util.spec_from_file_location("import_mck_register", SCRIPT)
imp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = imp
spec.loader.exec_module(imp)

SAMPLE = """
Media Houses Register 2026
TELEVISION STATIONS (3)
No. Name MCK Number Category Postal Address Town
1 Example Television Ltd MCKMH0001 TV P.O. Box 100 Nairobi
2 Another Channel Limited MCKMH 0002 TV P.O. Box 200 Mombasa
3 Wrapped Name Of A Very Long
Broadcasting Company MCKMH0003 TV P.O. Box 5 Kisumu
RADIO STATIONS (2)
4 Sample FM MCKMH0101 Radio P.O. Box 7 Nakuru
5 Sample FM MCKMH0101 Radio P.O. Box 7 Nakuru
6 MCKMH0102 Radio P.O. Box 8 Meru
Print Media Houses 1
7 The Daily Example MCKMH0201 Print 00100 Nairobi
=SUM(A1) Weird Name MCKMH0202 Print
A MCKMH0301 B MCKMH0302 merged line
"""


def parse():
    return imp.parse_register_text([SAMPLE])


def test_parses_names_numbers_and_categories():
    rows = {r["mck_number"]: r for r in parse().rows}
    assert rows["MCKMH0001"]["name"] == "Example Television Ltd"
    assert rows["MCKMH0001"]["category"] == "TV station"
    assert rows["MCKMH0002"]["name"] == "Another Channel Limited"  # "MCKMH 0002" spacing
    assert rows["MCKMH0101"]["category"] == "Radio station"
    assert rows["MCKMH0201"]["category"] == "Print media house"


def test_wrapped_name_is_joined():
    rows = {r["mck_number"]: r for r in parse().rows}
    assert rows["MCKMH0003"]["name"] == "Wrapped Name Of A Very Long Broadcasting Company"


def test_joined_names_are_reported_for_checking():
    result = parse()
    assert result.joined == ["MCKMH0003"]
    assert "joined from two lines" in imp.report(result)
    assert "MCKMH0003" in imp.report(result)


def test_duplicates_and_unparsed_are_reported_not_guessed():
    result = parse()
    assert result.duplicates == ["MCKMH0101"]
    assert sum(r["mck_number"] == "MCKMH0101" for r in result.rows) == 1
    assert any("MCKMH0102" in line for line in result.unparsed)  # no name
    assert any("MCKMH0301" in line for line in result.unparsed)  # two rows on one line
    assert "MCKMH0102" not in {r["mck_number"] for r in result.rows}


def test_domain_is_always_empty_and_status_fixed():
    for row in parse().rows:
        assert row["domain"] == ""
        assert row["status"] == "CANDIDATE: domain to be matched by a person"


def test_heading_counts_are_compared_in_report():
    text = imp.report(parse())
    assert "TV station: 3 (heading says 3)" in text
    assert "Radio station: 1 (heading says 2) <-- check" in text
    assert "could not be parsed" in text


def test_csv_columns_and_formula_cells_neutralised(tmp_path):
    out = tmp_path / "out.csv"
    imp.write_csv(parse().rows, out)
    with out.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == ["name", "mck_number", "category", "domain", "status"]
        rows = list(reader)
    assert len(rows) == len(parse().rows)
    weird = next(r for r in rows if r["mck_number"] == "MCKMH0202")
    assert not weird["name"].startswith("=")


@pytest.mark.parametrize("name", ["source_tiers.json", "source_registry_meta.json"])
def test_refuses_to_write_registry_files(tmp_path, name):
    with pytest.raises(SystemExit):
        imp.write_csv([], tmp_path / name)


def _escape(text):
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(lines):
    """A one-page PDF with the given text lines (Helvetica), enough for pypdf to read."""
    content = (
        "BT /F1 10 Tf 12 TL 40 780 Td "
        + " ".join("(" + _escape(line) + ") Tj T*" for line in lines)
        + " ET"
    )
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return out


def test_end_to_end_on_a_synthetic_pdf(tmp_path, capsys):
    pdf = tmp_path / "register.pdf"
    pdf.write_bytes(
        make_pdf(
            [
                "TELEVISION STATIONS (2)",
                "1 Example Television Ltd MCKMH0001 TV P.O. Box 100 Nairobi",
                "2 Another Channel Limited MCKMH0002 TV P.O. Box 200 Mombasa",
            ]
        )
    )
    out = tmp_path / "candidates.csv"
    assert imp.main([str(pdf), "-o", str(out)]) == 0
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert [r["mck_number"] for r in rows] == ["MCKMH0001", "MCKMH0002"]
    assert rows[0]["name"] == "Example Television Ltd"
    assert "Parsed 2 candidates" in capsys.readouterr().out


def test_missing_file_is_an_error(tmp_path):
    assert imp.main([str(tmp_path / "nope.pdf"), "-o", str(tmp_path / "x.csv")]) == 2


def test_script_never_touches_registry_files():
    source = SCRIPT.read_text()
    assert "open(" not in source.replace("output.open", "")  # only the CSV is opened
    assert "write_text" not in source
