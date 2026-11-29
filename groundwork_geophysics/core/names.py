"""Names compared as a user means them (no QGIS/Qt): case, blanks and punctuation ignored, and
a file name taken for the name it starts with ("L2-40-1_Project56_SMOOTH_inv" is "L2-40-1").
Used to match LAS files to boreholes and soundings to the points of a layer."""
from __future__ import annotations


def plain_name(text) -> str:
    """``text`` casefolded, with everything but letters and digits dropped."""
    return "".join(ch for ch in str(text or "").casefold() if ch.isalnum())


def name_index(candidates) -> dict[str, list[int]]:
    """The candidates' indices by their ``plain_name`` (an empty plain name is left out)."""
    out: dict[str, list[int]] = {}
    for i, c in enumerate(candidates):
        key = plain_name(c)
        if key:
            out.setdefault(key, []).append(i)
    return out


def longest_prefix(text, index: dict[str, list[int]], whole_number: bool = False) -> list[int]:
    """The candidates (indices from ``name_index``) whose plain name is the longest one
    ``text`` starts with; ``whole_number``: a name ending in a digit does not fit a text that
    goes on with a digit ("SEV1" is not the start of "SEV10")."""
    s = plain_name(text)
    keys = [k for k in index if s.startswith(k)
            and not (whole_number and k[-1].isdigit() and s[len(k):len(k) + 1].isdigit())]
    if not keys:
        return []
    longest = max(len(k) for k in keys)
    return [i for k in keys if len(k) == longest for i in index[k]]
