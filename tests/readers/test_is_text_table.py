"""Whether a file can be a text table is told by its content, not its name."""
from pathlib import Path

import pytest

from groundwork_geophysics.readers.texttable import is_text_table

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.mark.parametrize("text", [
    "x z rho\n1 2 3\n4 5 6\n",
    "x;z;rho\n1,5;2,5;3,5\n4,5;5,5;6,5\n",
    "1.5, 2.5, 3.0\n4.5, 5.5, 6.0\n",
    "# header\nx\tz\tv\n0\t-1\t100\n1\t-1\t110\n",
])
def test_tables_of_numbers_are_text_tables(tmp_path, text):
    p = tmp_path / "t.bin"                      # the name says nothing
    p.write_text(text, encoding="utf-8")
    assert is_text_table(p)


@pytest.mark.parametrize("raw", [
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR",
    bytes((i * 37) % 256 for i in range(4000)),
    b"Just words,\nno numbers at all.\n",
    b"1 2 3\n",                                 # one row is no table
    b"",
])
def test_pictures_binaries_and_prose_are_not(tmp_path, raw):
    p = tmp_path / "t.dat"
    p.write_bytes(raw)
    assert not is_text_table(p)


def test_every_text_fixture_read_as_a_table_still_is():
    from groundwork_geophysics.readers.texttable import guess_options, read_table
    for p in (FIXTURES / "wild").glob("*"):
        if not p.is_file():
            continue
        try:
            t = read_table(p, guess_options(p), max_rows=50)
        except Exception:
            continue
        if t.n_rows >= 2 and sum(t.is_numeric(c) for c in range(t.n_columns)) >= 3:
            assert is_text_table(p), p.name
