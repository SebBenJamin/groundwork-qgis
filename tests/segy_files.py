"""Small SEG-Y files for the tests, written with segyio (never by hand).

Only the ASCII text header is patched in afterwards: segyio always writes the text header in
EBCDIC, and some real files (Innomar exports) carry it in ASCII."""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np

#: set (by scripts/test.ps1) when a missing segyio must fail the run instead of skipping
REQUIRE_SEGYIO = "GW_REQUIRE_SEGYIO"


def require_segyio():
    """The segyio module. Without it: a skip, or, when ``GW_REQUIRE_SEGYIO`` is set, a
    failure (so that the SEG-Y tests never pass as skipped). Works at module level and in a
    test."""
    import pytest
    try:
        import segyio
    except ImportError as exc:
        if os.environ.get(REQUIRE_SEGYIO):
            pytest.fail(f"segyio is needed for these tests ({exc}); install it into .testlibs "
                        "as scripts/test.ps1 says.", pytrace=False)
        pytest.skip("segyio is not installed", allow_module_level=True)
    return segyio

_FIELDS = {"cdp": ("CDP_X", "CDP_Y"), "source": ("SourceX", "SourceY"),
           "group": ("GroupX", "GroupY")}


def _text_lines(text: str) -> bytes:
    """``text`` as 40 lines of 80 characters (ASCII bytes), padded with spaces."""
    lines = (text or "").split("\n")[:40]
    lines += [""] * (40 - len(lines))
    return "".join(line[:80].ljust(80) for line in lines).encode("ascii")


def write_segy(path, amplitudes, dt_us=1000, fmt=1, endian="big", delay_ms=0, cdp=None, xy=None,
               xy_field="source", scalar=1, offsets=None, text=None, ascii_text=False,
               units=None, inline=None, crossline=None, extra=None) -> Path:
    """Write ``amplitudes`` (traces x samples) as a SEG-Y file and return its path.

    ``xy`` (n, 2) are the header numbers of ``xy_field`` as stored (before ``scalar``);
    ``units`` is the coordinate-units code, ``inline`` / ``crossline`` the 3D numbers per trace;
    ``extra``: other trace header fields by their segyio name, one number per trace or one for
    all."""
    import segyio
    path = Path(path)
    a = np.asarray(amplitudes)
    n, ns = a.shape
    spec = segyio.spec()
    spec.format = int(fmt)
    spec.samples = list(range(ns))
    spec.tracecount = n
    spec.endian = endian
    dtype = {1: np.float32, 5: np.float32, 2: np.int32, 3: np.int16, 8: np.int8}[int(fmt)]
    with segyio.create(str(path), spec) as f:
        # create() works the interval out from the samples; the exact number is set here
        f.bin.update({segyio.BinField.Interval: int(dt_us),
                      segyio.BinField.IntervalOriginal: int(dt_us)})
        if text is not None and not ascii_text:
            f.text[0] = _text_lines(text)
        for i in range(n):
            h = {segyio.TraceField.TRACE_SEQUENCE_LINE: i + 1,
                 segyio.TraceField.TRACE_SAMPLE_COUNT: ns,
                 segyio.TraceField.TRACE_SAMPLE_INTERVAL: int(dt_us),
                 segyio.TraceField.DelayRecordingTime: int(delay_ms),
                 segyio.TraceField.SourceGroupScalar: int(scalar)}
            if cdp is not None:
                h[segyio.TraceField.CDP] = int(cdp[i])
            if offsets is not None:
                h[segyio.TraceField.offset] = int(offsets[i])
            if xy is not None:
                fx, fy = _FIELDS[xy_field]
                h[getattr(segyio.TraceField, fx)] = int(xy[i][0])
                h[getattr(segyio.TraceField, fy)] = int(xy[i][1])
            if units is not None:
                h[segyio.TraceField.CoordinateUnits] = int(units)
            if inline is not None:
                h[segyio.TraceField.INLINE_3D] = int(inline[i])
            if crossline is not None:
                h[segyio.TraceField.CROSSLINE_3D] = int(crossline[i])
            for name, values in (extra or {}).items():
                h[getattr(segyio.TraceField, name)] = int(np.ravel(values)[i]
                                                          if np.ndim(values) else values)
            f.header[i] = h
            f.trace[i] = np.ascontiguousarray(a[i], dtype=dtype)
    if text is not None and ascii_text:
        with path.open("r+b") as fh:
            fh.write(_text_lines(text))
    return path


#: the text header line MultichannelGPR writes (its files say no more)
MCGPR_TEXT = " " * 40 + "created with MultichannelGPR: writesegy.m"


def radar_traces(n: int, ns: int, arrival: int = 8, seed: int = 0) -> np.ndarray:
    """``n`` radar traces of ``ns`` samples: quiet, then a direct wave at sample ``arrival``
    and a weaker reflection below it."""
    rng = np.random.default_rng(seed)
    t = np.arange(ns, dtype=np.float64)
    wave = np.exp(-0.5 * ((t - arrival) / 1.5) ** 2) * np.sin(0.9 * (t - arrival))
    deep = 0.3 * np.exp(-0.5 * ((t - ns * 0.6) / 2.0) ** 2) * np.sin(0.9 * t)
    a = 1000.0 * (wave + deep)[None, :] + rng.normal(0.0, 2.0, (n, ns))
    return a.astype(np.float32)


def write_channel_file(path, track_xy, ns=64, dt=967, text=MCGPR_TEXT, side_dt_ns=None,
                       elevation_cm=None, distances=True, seed=0) -> Path:
    """One channel of an array as MultichannelGPR writes it: IEEE floats, the sample interval
    ``dt`` in tenths of a picosecond in the microsecond field, source and group X/Y in cm with
    the coordinate scalar -2 (an exponent of ten), the distance along the line in CDP X (cm),
    elevations in cm (scalar -2). ``track_xy`` (n, 2) in metres; ``side_dt_ns``: the interval
    the text file of the same name beside it states (None: no such file)."""
    xy = np.round(np.asarray(track_xy, float) * 100.0).astype(np.int64)
    n = len(xy)
    extra = {"GroupX": xy[:, 0], "GroupY": xy[:, 1], "ElevationScalar": -2}
    if distances:
        along = np.r_[0.0, np.cumsum(np.hypot(*np.diff(np.asarray(track_xy, float), axis=0).T))]
        extra["CDP_X"] = np.round(along * 100.0).astype(np.int64)
    if elevation_cm is not None:
        extra["SourceSurfaceElevation"] = elevation_cm
        extra["ReceiverGroupElevation"] = elevation_cm
    p = write_segy(path, radar_traces(n, ns, seed=seed), dt_us=dt, fmt=5, xy=xy,
                   xy_field="source", scalar=-2, text=text, extra=extra)
    if side_dt_ns is not None:
        Path(path).with_suffix(".txt").write_text(
            f"dt {side_dt_ns} ns\nns {ns}\nntraces {n}\n", encoding="ascii")
    return p


KONTUR_TEXT = ("C 1 Created: Kontur Examiner\nC 2 Volume: X-lines: {scans}, In-lines {channels}\n"
               "C 3 CRS: EPSG:{epsg}, scale factor 0.01\nC 4\n"
               "C11 Sample intervals (e.g. 117 and 3217) are given in picoseconds\n"
               "C39 SEG Y REV1\nC40 END TEXTUAL HEADER")


def write_pass_file(path, tracks_xy, ns=64, dt=97, epsg=25832, scan_major=False,
                    ascii_text=True) -> Path:
    """Every channel of a pass in one file, as Kontur Examiner writes it: in-line = channel
    (1, 2, …), cross-line = scan, CDP and source X/Y in cm (scalar -100), the sample interval
    in picoseconds as the text header says. ``tracks_xy``: one (scans, 2) track in metres per
    channel. Channel after channel, or scan after scan with ``scan_major``."""
    tracks = [np.asarray(t, float) for t in tracks_xy]
    scans = len(tracks[0])
    order = [(c, s) for s in range(scans) for c in range(len(tracks))] if scan_major else \
        [(c, s) for c in range(len(tracks)) for s in range(scans)]
    xy = np.array([np.round(tracks[c][s] * 100.0) for c, s in order], dtype=np.int64)
    a = np.vstack([radar_traces(scans, ns, seed=c)[s] * (c + 1) for c, s in order])
    text = KONTUR_TEXT.format(scans=scans, channels=len(tracks), epsg=epsg)
    return write_segy(path, a, dt_us=dt, fmt=5, xy=xy, xy_field="cdp", scalar=-100,
                      text=text, ascii_text=ascii_text,
                      inline=[c + 1 for c, _s in order], crossline=[s + 1 for _c, s in order],
                      extra={"SourceX": xy[:, 0], "SourceY": xy[:, 1]})
