"""pyGIMLi/BERT unified data format (``.data``, ``.ohm``, ``.dat``): measured readings, and
with a model response file the calculated values, i.e. the misfit of an inversion.

Layout::

    <number of electrodes>
    # x z            (or # x y z; tokens name the columns)
    <one row per electrode>
    <number of readings>
    # a b m n rhoa err ...
    <one row per reading>            electrodes are 1-based, 0 = absent (pole)
    [<number of topography points> ...]

Comment lines before the electrode count are passed over. The measured value is ``rhoa``,
else ``r * k``, else ``u / i * k``. A file with resistances (or voltage and current) and
no geometric factor ``k`` gets the factor of electrodes on flat ground,
``2 pi / (1/AM - 1/AN - 1/BM + 1/BN)``, said in the dataset's details; that holds only for
electrodes on one level, straight line, so with topography or any other layout such a
file is refused (pyGIMLi works the factor out numerically there). A file of travel times
(columns ``s g t``) is refused as such. Column units
(``err/%``, ``u/mV``, ``i/mA``) are applied; an unknown unit on a used column is an error.
Electrode x is taken as given (2D pyGIMLi files keep the elevation in y); a 3D layout is
refused; remote electrodes (far off the line) count as absent poles. The response (BERT
``response.vector``, a pyGIMLi saved response) has one calculated value per reading.

With the option ``value="ip"`` the readings' IP column is read in place of the apparent
resistivity: ``ip`` (pyGIMLi: apparent chargeability of time-domain data, phase of
frequency-domain data; the file says which only by a unit, ``ip/mrad`` or ``ip/mV/V``),
else ``ma`` (apparent chargeability) or ``phi`` (phase). The response file is then the IP
response, in the same unit. Without a unit the values are shown as "IP" with no unit.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from ..core.pseudo import remote_electrodes
from ..core.readings import Readings, check, readings_mesh
from .base import Reader, ReaderResult


def _decode(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _lines(text: str) -> list[str]:
    """Non-empty lines; the token lines (starting with #) are kept, the comment lines
    before the electrode count dropped."""
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s or (not out and s.startswith("#")):
            continue
        out.append(s)
    return out


def _flat_factor(pos: dict) -> np.ndarray:
    """Geometric factor of electrodes on flat ground (signed, as pyGIMLi's); an absent
    electrode is at infinity."""
    def inverse(e1, e2):
        d = np.abs(pos[e1] - pos[e2])
        return np.where(np.isfinite(d) & (d > 0), 1.0 / np.where(d > 0, d, 1.0), 0.0)
    total = inverse("a", "m") - inverse("a", "n") - inverse("b", "m") + inverse("b", "n")
    return 2.0 * np.pi / np.where(total != 0, total, np.nan)


def _count(line: str) -> int | None:
    head = line.split("#")[0].split()
    if len(head) >= 1:
        try:
            return int(float(head[0]))
        except ValueError:
            return None
    return None


def _tokens(line: str) -> list[tuple[str, str]]:
    """Column (name, unit) pairs: ``err/%`` is ("err", "%"), ``rhoa`` is ("rhoa", "")."""
    out = []
    for tok in line.lstrip("#").split():
        name, _sep, unit = tok.partition("/")
        out.append((name.lower(), unit.lower()))
    return out


#: unit factors to SI-like base units for the columns this reader uses; any other unit on
#: a used column is refused (never guessed)
UNITS = {"rhoa": {"": 1.0, "ohmm": 1.0, "ohm.m": 1.0, "ohm*m": 1.0},
         "r": {"": 1.0, "ohm": 1.0},
         "k": {"": 1.0, "m": 1.0},
         "err": {"": 1.0, "%": 0.01},
         "u": {"": 1.0, "v": 1.0, "mv": 1e-3, "uv": 1e-6},
         "i": {"": 1.0, "a": 1.0, "ma": 1e-3, "ua": 1e-6}}
#: IP columns, the first present counts: name -> (quantity, unit) when the token has no unit
IP_COLUMNS = {"ip": ("ip", ""), "ma": ("chargeability", ""), "phi": ("phase", "")}
#: an IP column's unit token -> (quantity, unit); values are kept as the file gives them
IP_UNITS = {"mrad": ("phase", "mrad"), "rad": ("phase", "rad"), "deg": ("phase", "deg"),
            "mv/v": ("chargeability", "mV/V"), "v/v": ("chargeability", "V/V"),
            "ms": ("chargeability", "ms"), "%": ("polarizability", "%")}


def _ip_column(tokens: list) -> tuple[int, str, str] | None:
    """(column index, quantity, unit) of the readings' IP column, or None."""
    for wanted, plain in IP_COLUMNS.items():
        for k, tok in enumerate(tokens):
            name, _sep, unit = tok.partition("/")
            if name.lower() == wanted:
                return (k, *IP_UNITS.get(unit.lower(), plain if not unit else (plain[0], unit)))
    return None


class BertDataReader(Reader):
    name = "bert_data"
    label = "pyGIMLi/BERT data (.data, .ohm) + response"

    def sniff(self, path: Path) -> bool:
        try:
            with open(path, "rb") as fh:
                head = fh.read(4096).decode("latin-1")
        except OSError:
            return False
        lines = _lines(head)
        if len(lines) < 3 or _count(lines[0]) is None or not lines[1].startswith("#"):
            return False
        if "x" not in [name for name, _u in _tokens(lines[1])]:
            return False
        n = _count(lines[0])
        return n is not None and n >= 2

    def read(self, path: Path, **options) -> ReaderResult:
        path = Path(path)
        lines = _lines(_decode(path))
        try:
            n_el = _count(lines[0])
            el_tok = [name for name, _u in _tokens(lines[1])]
            el = np.array([[float(v) for v in ln.split()[:len(el_tok)]]
                           for ln in lines[2:2 + n_el]])
            i = 2 + n_el
            n_d = _count(lines[i])
            raw_tok = lines[i + 1].lstrip("#").split()
            tok_units = [(name, "" if name in IP_COLUMNS else unit)     # ip/mV/V: one token
                         for name, unit in (t.lower().partition("/")[::2] for t in raw_tok)]
            tok = [name for name, _u in tok_units]
            rows = [ln.split()[:len(tok)] for ln in lines[i + 2:i + 2 + n_d]]
            data = np.array([[float(v) for v in r] for r in rows])
        except (IndexError, ValueError, TypeError):
            # the file's layout is not BERT's (counts, electrode block, data block): say so
            # in the user's terms, never with Python's own message
            raise ValueError(f"{path.name}: not a BERT/pyGIMLi data file (expected the "
                             "electrode count, the electrodes, the reading count and the "
                             "readings)") from None
        if n_el is None or n_d is None or len(el) != n_el or data.shape[0] != n_d:
            raise ValueError(f"{path.name}: the electrode or reading count does not match "
                             f"the rows that follow")
        if data.ndim != 2 or data.shape[1] != len(tok) or el.shape[1] != len(el_tok):
            raise ValueError(f"{path.name}: the column names ('# {lines[i + 1].lstrip('#')}') "
                             f"do not match the number of values per row")
        if len(set(tok)) != len(tok):
            raise ValueError(f"{path.name}: a column name appears twice in "
                             f"'# {lines[i + 1].lstrip('#').strip()}'")
        if {"s", "g"} <= set(tok) and "a" not in tok:
            raise ValueError(f"{path.name}: this file holds travel times (shots s, "
                             "geophones g), not ERT readings. Add the velocity model "
                             "made from it.")
        for need in ("a", "b", "m", "n"):
            if need not in tok:
                raise ValueError(f"{path.name}: no '{need}' column in '# {' '.join(tok)}'")
        col = {}
        for k, (name, unit) in enumerate(tok_units):
            factor = 1.0
            if name in UNITS:
                if unit not in UNITS[name]:
                    raise ValueError(f"{path.name}: unknown unit '{unit}' for column "
                                     f"'{name}' (known: {', '.join(u or '(none)' for u in UNITS[name])})")
                factor = UNITS[name][unit]
            col[name] = data[:, k] * factor
        x = el[:, el_tok.index("x")] if "x" in el_tok else el[:, 0]
        if "y" in el_tok and "z" in el_tok and np.ptp(el[:, el_tok.index("y")]) > 1e-9 \
                and np.ptp(el[:, el_tok.index("z")]) > 1e-9:
            raise ValueError(f"{path.name}: electrodes vary in both y and z (a 3D layout); "
                             f"a section needs a line: x along it, elevation in y or z")
        x = np.where(remote_electrodes(x), np.nan, x)       # remote poles count as absent
        idx = {t: col[t].astype(int) for t in "abmn"}
        bad = [t for t in "abmn" if (idx[t] < 0).any() or (idx[t] > n_el).any()]
        if bad:
            raise ValueError(f"{path.name}: electrode number out of range 1..{n_el} "
                             f"in column {', '.join(bad)}")
        pos = {t: np.where(idx[t] > 0, x[np.maximum(idx[t] - 1, 0)], np.nan) for t in "abmn"}
        if not (np.isfinite(pos["a"]) | np.isfinite(pos["b"])).all() or \
                not (np.isfinite(pos["m"]) | np.isfinite(pos["n"])).all():
            raise ValueError(f"{path.name}: a reading has no current or no potential "
                             f"electrode on the line")
        ip = _ip_column(raw_tok)
        want_ip = options.get("value") == "ip"
        quantity, unit = "resistivity", "ohm.m"
        note = ""
        resistance = col["r"] if "r" in col else (
            col["u"] / np.where(col["i"] != 0, col["i"], np.nan)
            if {"u", "i"} <= set(col) else None)
        if want_ip:
            if ip is None:
                raise ValueError(f"{path.name}: no IP values (a column ip, ma or phi) in "
                                 f"'# {' '.join(tok)}'")
            measured, quantity, unit = data[:, ip[0]], ip[1], ip[2]
        elif "rhoa" in col:
            measured = col["rhoa"]
        elif resistance is not None and "k" in col:
            measured = resistance * col["k"]
        elif resistance is not None:
            level = all(np.ptp(el[:, k]) <= 1e-9 for k, t in enumerate(el_tok) if t != "x")
            if not level:
                raise ValueError(
                    f"{path.name}: the file gives resistances and no apparent resistivity "
                    "(rhoa) or geometric factor (k), and its electrodes are not on one "
                    "level, straight line: the factor of such a layout is not worked out "
                    "here. Save the data from pyGIMLi with rhoa or k.")
            measured = resistance * _flat_factor(pos)
            note = ("apparent resistivity worked out from "
                    + ("r" if "r" in col else "u and i") + " for electrodes on flat ground")
        else:
            raise ValueError(f"{path.name}: no measured value (rhoa, or r, or u and i) in "
                             f"'# {' '.join(tok)}'")
        error = None if want_ip else col.get("err")      # err is the resistivity's error
        calculated = np.full(n_d, np.nan)
        response = options.get("response")
        if response:
            resp_path = Path(response)
            if not resp_path.is_absolute():
                resp_path = path.parent / resp_path
            try:
                calc = np.loadtxt(resp_path, ndmin=1, dtype=float)
            except (OSError, ValueError) as exc:
                raise ValueError(f"response file {resp_path.name}: {exc}")
            if calc.ndim > 1:
                raise ValueError(f"response file {resp_path.name} has several columns: "
                                 f"expected one calculated value per line")
            if len(calc) != n_d:
                raise ValueError(f"response file {resp_path.name} has {len(calc)} values for "
                                 f"{n_d} readings: not the response of this data file")
            calculated = calc
        readings = Readings(pos["a"], pos["b"], pos["m"], pos["n"], measured, calculated,
                            error=None if error is None else np.asarray(error, float),
                            has_calculated=bool(response), quantity=quantity, unit=unit)
        check(readings)
        shown = "misfit" if readings.has_calculated else "measured"
        mesh = readings_mesh(readings, shown)
        return ReaderResult(mesh, "depth", {
            "reader": self.name, "source_name": path.name,
            "kind": ("ip" if want_ip else "ert")
            + ("_misfit" if readings.has_calculated else "_measured"),
            "has_ip": ip is not None,
            "n_readings": int(n_d), "n_electrodes": int(n_el),
            "response": str(response) if response else "",
            "rms_percent": None if want_ip else readings.rms_percent(),
            "chi2": readings.chi2(),
            **({"rms": readings.rms(), "rms_unit": unit} if want_ip else {}),
            # the electrode block's x in file order, None for a remote pole
            "electrode_x": [None if np.isnan(v) else float(v) for v in x],
            **({"note": note} if note else {}),
        })
