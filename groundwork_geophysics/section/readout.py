"""Text of the section panel's cursor readout. QGIS-free."""
from __future__ import annotations

from ..core.numbers import fmt, fmt_sig

SEP = " · "
UNIT_LABELS = {"ohm.m": "Ω·m", "ohm-m": "Ω·m", "ohmm": "Ω·m", "ohm m": "Ω·m"}


def unit_label(unit: str) -> str:
    return UNIT_LABELS.get((unit or "").strip().lower(), unit or "")


def format_value(value: float) -> str:
    """No decimals from 100 up, one from 1 up, three significant digits below 1 (so a
    small value never shows as 0.0); zero is "0.0"."""
    size = abs(value)
    if size >= 100:
        return f"{fmt(value, 0)}"
    if size >= 1 or size == 0:
        return f"{fmt(value, 1)}"
    return fmt_sig(value, 3)


BEYOND = "beyond stations"


def format_readout(s: float, z: float | None = None, depth: float | None = None,
                   xy=None, hits=(), beyond: bool = False, extra=(),
                   xy_decimals: int = 1) -> str:
    """``s = 123.4 m · z = 61.2 m · depth = 3.8 m · X 432105.2 Y 5851234.9 · P1 model: 27.3 Ω·m``.
    Parts whose input is ``None`` are left out; ``hits`` are ``identify`` dicts (a trace
    section's: ``Line 1: 0.42 · trace 123 · 245.0 ms · 183.8 m below time zero``; no time
    for a depth section, whose depth is "below depth zero"; a radargram's: ``Radar: 312 · trace
    1234 · 45.2 ns · 2.26 m below the ground``, the time counted from its time zero). ``beyond``
    (s outside the station coverage) appends `` · beyond stations``. ``extra`` (context lines)
    follow on a second line, joined by `` · ``. X and Y are given to ``xy_decimals`` (1; 2 on
    a channel of an array radar, whose neighbours run centimetres apart: never finer)."""
    parts = [f"s = {fmt(s, 1)} m"]
    if z is not None:
        parts.append(f"z = {fmt(z, 1)} m")
    # a radargram hung on the ground says its depth below the ground itself, to the
    # centimetre: the depth is said once
    radar_depth = any((hit.get("trace") or {}).get("radar") and
                      (hit.get("trace") or {}).get("ground") for hit in hits)
    if depth is not None and not radar_depth:
        parts.append(f"depth = {fmt(depth, 1)} m")
    if xy is not None:
        decimals = min(int(xy_decimals), 2)
        parts.append(f"X {fmt(xy[0], decimals)} Y {fmt(xy[1], decimals)}")
    for hit in hits:
        unit = unit_label(hit.get("unit", ""))
        text = f"{hit['name']}: {format_value(hit['value'])}" + (f" {unit}" if unit else "")
        trace = hit.get("trace")
        if trace and trace.get("radar"):           # a radargram: ns after time zero, cm depths
            text += f"{SEP}trace {trace['number']}"
            if trace.get("time") is not None:
                ns = (trace["time"] - (trace.get("time_zero") or 0.0)) * 1e9
                text += f"{SEP}{fmt(ns, 1)} ns"
            below = "the ground" if trace.get("ground") else "time zero"
            text += f"{SEP}{fmt(trace['depth'], 2)} m below {below}"
        elif trace:                                # a trace section: trace, time, depth
            text += f"{SEP}trace {trace['number']}"
            timed = trace.get("time") is not None
            if timed:
                text += f"{SEP}{fmt(trace['time'] * 1000.0, 1)} ms"
            text += f"{SEP}{fmt(trace['depth'], 1)} m below {'time' if timed else 'depth'} zero"
        reading = hit.get("reading")
        if reading:
            abmn = " ".join(f"{k.upper()} {fmt(reading[k], 1)}" for k in "abmn"
                            if reading[k] == reading[k])          # skip absent poles (NaN)
            vals = f"meas {format_value(reading['measured'])}"
            if reading["calculated"] == reading["calculated"]:
                vals += f" · calc {format_value(reading['calculated'])}"
            unit = unit_label(reading.get("unit", "ohm.m"))
            text += f" ({abmn} · {vals}{' ' + unit if unit else ''})"
        parts.append(text)
    if beyond:
        parts.append(BEYOND)
    text = SEP.join(parts)
    return text + "\n" + SEP.join(extra) if extra else text
