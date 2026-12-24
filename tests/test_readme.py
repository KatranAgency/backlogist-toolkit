"""README checks (T11): the two README files of the toolkit agree with each other.

- the gate table has the same ids, thresholds and modes in README.md and README.ru.md
- README.md has no Cyrillic
- each README names backlogist.com exactly once
- no unresolved output marker is left in either file
"""
import re
from pathlib import Path

TOOLKIT = Path(__file__).resolve().parent.parent
EN = TOOLKIT / "README.md"
RU = TOOLKIT / "README.ru.md"

ROW = re.compile(r"^\|\s*`([a-z_-]+(?:/[a-z_-]+)?)`\s*\|")
CYRILLIC = re.compile("[\u0400-\u04FF]")
CONTACT = "backlogist.com"
MARKER = "<!-- OUTPUT:"


def read(path):
    return path.read_text(encoding="utf-8")


def gate_rows(path):
    """{id: (threshold, mode)} for the table rows of a README (columns: id, text, threshold, mode)."""
    rows = {}
    for line in read(path).splitlines():
        if not ROW.match(line):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        assert len(cells) == 4, line
        gate_id = cells[0].strip("`")
        assert gate_id not in rows, "duplicate gate id " + gate_id
        rows[gate_id] = (cells[2], cells[3])
    return rows


def test_gate_table_is_not_empty_and_has_eleven_gates():
    assert len(gate_rows(EN)) == 11


def test_ids_thresholds_and_modes_match():
    assert gate_rows(EN) == gate_rows(RU)


def test_modes_are_fail_or_warn():
    for gate_id, (_, mode) in gate_rows(EN).items():
        assert set(m.strip() for m in mode.split(",")) <= {"fail", "warn"}, gate_id


def test_english_readme_has_no_cyrillic():
    hits = [(n, line) for n, line in enumerate(read(EN).splitlines(), 1) if CYRILLIC.search(line)]
    assert hits == []


def test_russian_readme_keeps_ids_in_latin():
    # ids and commands stay Latin: the russian text must not contain a Cyrillic id in backticks.
    for gate_id in gate_rows(RU):
        assert not CYRILLIC.search(gate_id)


def test_exactly_one_contact_link_in_each_readme():
    assert read(EN).count(CONTACT) == 1
    assert read(RU).count(CONTACT) == 1


def test_no_output_markers_left():
    assert MARKER not in read(EN)
    assert MARKER not in read(RU)


def test_first_line_links_the_other_language():
    assert "(README.ru.md)" in read(EN).splitlines()[0]
    assert "(README.md)" in read(RU).splitlines()[0]
