"""Small radar files for the tests, written in the layouts the readers read (the layouts are
described once, in the docstrings of ``readers.gssi_dzt`` and ``readers.pulseekko``)."""
from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

_LIGHT_M_PER_NS = 0.299792458


def write_dzt(path, amplitudes, range_ns, scans_per_metre=50.0, bits=16, dielectric=None,
              antenna="270MHz", channels=1, position_ns=0.0) -> Path:
    """Write ``amplitudes`` (scans x samples, signed values) as a GSSI .dzt file with one
    1,024-byte header per channel; every channel holds the same scans."""
    path = Path(path)
    a = np.asarray(amplitudes)
    n, ns = a.shape
    head = bytearray(1024)
    struct.pack_into("<HHHHh", head, 0, 0x00FF, 1024, ns, bits, 0)
    struct.pack_into("<5f", head, 10, 64.0, scans_per_metre, 0.5, position_ns, range_ns)
    struct.pack_into("<H", head, 52, channels)
    eps = 0.0 if dielectric is None else float(dielectric)
    depth = range_ns * _LIGHT_M_PER_NS / np.sqrt(eps) / 2 if eps >= 1 else 0.0
    struct.pack_into("<3f", head, 54, eps, 0.0, depth)
    head[98:98 + 14] = antenna.encode("ascii")[:14].ljust(14, b"\0")
    if bits == 8:
        data = (a.astype(np.int16) + 128).astype("<u1")
    elif bits == 16:
        data = (a.astype(np.int32) + 32768).astype("<u2")
    elif bits == 32:
        data = a.astype("<i4")
    else:
        data = np.zeros((n, ns * bits // 8), np.uint8)
    data = np.repeat(data, channels, axis=0) if channels > 1 else data
    with path.open("wb") as fh:
        fh.write(bytes(head) * channels)
        fh.write(np.ascontiguousarray(data).tobytes())
    return path


def write_pulseekko(path_dt1, amplitudes, window_ns, step_m=0.1, timezero_point=None, start=0.0,
                    frequency=250.0, positions=None, trace_window_ns=None, bytes_per_point=2,
                    header_bytes=None, hd_data_type=None, gps=None, rx_x=None, tx_x=None,
                    time_of_day=None, time_zero_word=0.0, hd_separation=None) -> Path:
    """Write ``amplitudes`` (traces x points) as a pulseEKKO line: the ``.dt1``
    (``path_dt1``) and the ``.hd`` of the same name (upper case suffix when the .dt1's is).
    ``positions`` overrides the trace headers' positions (default start + i × step);
    ``trace_window_ns`` the window written in the trace headers (default ``window_ns``).

    The layouts of an array radar's files: ``bytes_per_point`` 4 writes the samples as float32
    (``header_bytes``: the number of bytes per point the trace headers state, default the real
    one; ``hd_data_type``: the header file's DATA TYPE, e.g. "I*2" as the real ones say);
    ``gps``: (traces, 2 or 3) longitude, latitude (, height) as float64 in each trace header
    (NaN rows are written as zeros: no fix); ``rx_x`` / ``tx_x``: the receiver's and the
    transmitter's place across the array (m); ``time_of_day``: seconds after midnight of the
    first trace (then 0.1 s on each); ``time_zero_word``: the header word that is a count in
    these files; ``hd_separation``: ANTENNA SEPARATION of the header file."""
    path = Path(path_dt1)
    a = np.asarray(amplitudes)
    n, pts = a.shape
    pos = start + np.arange(n) * step_m if positions is None else np.asarray(positions, float)
    sample_type = "<f4" if bytes_per_point == 4 else "<i2"
    fixes = None if gps is None else np.nan_to_num(np.asarray(gps, float))
    with path.open("wb") as fh:
        for i in range(n):
            words = np.zeros(32, "<f4")
            words[[0, 1, 2, 5, 6, 7]] = (i + 1, pos[i], pts,
                                         bytes_per_point if header_bytes is None else header_bytes,
                                         window_ns if trace_window_ns is None else trace_window_ns,
                                         16)
            words[20] = time_zero_word
            if rx_x is not None:
                words[14], words[17] = rx_x, tx_x
            if time_of_day is not None:
                words[23] = time_of_day + 0.1 * i
            head = bytearray(words.tobytes())
            head[100:128] = b" " * 28
            if fixes is not None:
                row = np.zeros(3)
                row[:fixes.shape[1]] = fixes[i]
                head[32:56] = row.astype("<f8").tobytes()
            fh.write(bytes(head))
            fh.write(a[i].astype(sample_type).tobytes())
    lines = ["1234", "Data written for a test", "2026-11-26",
             f"NUMBER OF TRACES   = {n}", f"NUMBER OF PTS/TRC  = {pts}"]
    if timezero_point is not None:
        lines.append(f"TIMEZERO AT POINT  = {timezero_point}")
    lines += [f"TOTAL TIME WINDOW  = {window_ns:.3f}", f"STARTING POSITION  = {start:.4f}",
              f"FINAL POSITION     = {start + (n - 1) * step_m:.4f}",
              f"STEP SIZE USED     = {step_m:.4f}", "POSITION UNITS     = m",
              f"NOMINAL FREQUENCY  = {frequency:.2f}",
              f"ANTENNA SEPARATION = {0.38 if hd_separation is None else hd_separation:.4f}",
              "SURVEY MODE        = Reflection"]
    if hd_data_type is not None:
        lines.append(f"DATA TYPE          = {hd_data_type}")
    hd = path.with_suffix(".HD" if path.suffix.isupper() else ".hd")
    hd.write_text("\r\n".join(lines) + "\r\n", encoding="ascii")
    return path


def write_nx(path, amplitudes, range_ns, scans_per_unit=400.0, units="m", dielectric=10.0,
             position_s=-2e-9, channels=1, bits=32, antenna="NX15", marks=(), count=None,
             numbers=None) -> Path:
    """Write ``amplitudes`` (scans x samples) as a GSSI Flex NX file: a zip of JSON parts,
    one message per scan with the scan as base64 of little-endian float32 (the layout is
    described in ``readers.gssi_nx``). ``count``: the scan count the properties claim;
    ``numbers``: the scan numbers, in the order the scans are written."""
    import base64
    import json
    import zipfile
    path = Path(path)
    a = np.asarray(amplitudes, dtype="<f4")
    n, ns = a.shape
    head = {"class": "GStorageAssetPropertiesMsg", "Version": "1.0",
            "TotalMsgCount": f"{n if count is None else count:020d}"}
    props = {"class": "GStorageFilePropertiesMsg", "System": antenna, "AntennaType": antenna,
             "NumberOfChannels": channels, "ChannelZeroPosition": position_s,
             "Dielectric": dielectric, "BitsPerSample": bits, "SamplesPerScan": ns,
             "ScansPerUnit": scans_per_unit, "SystemUnits": units, "ChannelZeroRange": range_ns}
    numbers = list(range(n)) if numbers is None else list(numbers)
    scans = [{"Message": {"class": "GRadarDataMessageArray", "messages": [
        {"class": "GPosition3DMsg", "Matrix": []},
        {"class": "GRadarDataMsg", "scanNumber": numbers[i],
         "scanData": base64.b64encode(a[i].tobytes()).decode("ascii")}]}} for i in range(n)]
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"{path.stem}-META.json", json.dumps([head]))
        z.writestr(f"{path.stem}-PROPERTIES.json", json.dumps([head, {"Message": props}]))
        z.writestr(f"{path.stem}-RADARDATA.json", json.dumps([head] + scans))
        if marks:
            z.writestr(f"{path.stem}-MARKS.json", json.dumps([head, {"Message": {
                "class": "GStorageFileMarksMsg", "DistanceMarkers": [],
                "UserMarks": [{"Name": name, "Position": position, "TravelTime": time}
                              for name, position, time in marks]}}]))
    return path


def write_impulseradar(path_iprb, amplitudes, window_ns, zero_level=None, interval=0.04,
                       antenna="450 MHz", channels=8, trig="wheel", last_trace=None,
                       extra_keys=True, ch_x_offset=None) -> Path:
    """Write ``amplitudes`` (traces x samples, int16 values) as an ImpulseRadar channel: the
    ``.iprb`` (``path_iprb``) and the ``.iprh`` of the same name (upper case suffix when the
    .iprb's is), a text header with a byte order mark (the layout is described in
    ``readers.impulseradar``). ``last_trace``: the trace count the header claims;
    ``ch_x_offset``: the channel's CH_X_OFFSET (m)."""
    path = Path(path_iprb)
    a = np.asarray(amplitudes)
    n, ns = a.shape
    path.write_bytes(a.astype("<i2").tobytes())
    lines = ["HEADER VERSION:10", "DATA VERSION:16", "DATE:2024-08-15", "START TIME:10:13:50"]
    if antenna:
        lines.append(f"ANTENNA:{antenna}")
    lines += [f"SAMPLES:{ns}", f"TIMEWINDOW:{window_ns:.3f}",
              f"LAST TRACE:{n if last_trace is None else last_trace}", f"TRIG SOURCE:{trig}"]
    if interval is not None:
        lines.append(f"DISTANCE INTERVAL:{interval}")
    if zero_level is not None:
        lines.append(f"ZERO LEVEL:{zero_level}")
    if channels is not None:
        lines.append(f"CHANNELS:{channels}")
    if ch_x_offset is not None:
        lines += [f"CH_X_OFFSET:{ch_x_offset}", "CH_Y_OFFSET:0"]
    if extra_keys:
        lines += ["SOIL VELOCITY:100", "SOMETHING NEW:abc"]
    head = path.with_suffix(".IPRH" if path.suffix.isupper() else ".iprh")
    head.write_bytes(b"\xef\xbb\xbf" + "\r\n".join(lines).encode("ascii") + b"\r\n")
    return path


def write_ids_dt(path, amplitudes, window_s=90e-9, spacing=0.05, processed=False,
                 start_time_s=0.0, filters=(), blank_v0=False, count=None, tail=b"",
                 odd_tag_at=None, channel=1, offset=None) -> Path:
    """Write ``amplitudes`` (traces x 512, int16 values) as an IDS GeoRadar file: blocks of
    1,028 bytes (tag of 4 bytes, payload of 1,024), the header blocks and then one block
    tagged ``R`` per trace; ``processed`` gives the longer header of the survey software's
    copies, with one ``FO`` block per name in ``filters``. ``count``: the trace count the H
    block claims; ``tail``: bytes after the last block; ``odd_tag_at``: the trace whose block
    gets another tag; ``channel``: the channel the block AC1 states; ``offset``: the position
    across the array (m) that the block ATR gives the channel's antennas, 6 cm either side of
    it, none when not given (the layout is described in ``readers.ids_dt``)."""
    path = Path(path)
    a = np.asarray(amplitudes)
    n, ns = a.shape
    assert ns == 512
    numbers = "".join(f"{v:16.6E}" for v in (200.0, 1e8, window_s, window_s, 200.0, window_s,
                                              spacing, spacing, spacing, 0.0087890625))

    def block(tag, payload=b""):
        return tag.ljust(4, b"\0") + payload.ljust(1024, b"\0")[:1024]

    def text(value):
        return block_text(f"{value:15.7E}")

    def block_text(s):
        return s.encode("ascii").ljust(1024, b" ")

    suffix = "0" if processed else ""
    v0 = struct.pack("<i", 1028) + (b"" if blank_v0 else numbers.encode("ascii"))
    heads = [block(b"V0" + suffix.encode(), v0), block(b"FX" + suffix.encode(), text(0.0))]
    heads.append(block(b"FC" + suffix.encode(), text(3.0517578e-4)))
    heads.append(block(b"FT" + suffix.encode(), text(start_time_s)))
    if processed:
        heads += [block(b"FO0", block_text(" " + name)) for name in filters]
    else:
        heads += [block(b"GI", block_text("0")), block(b"AA", block_text("STREAM"))]
    heads.append(block(b"AC1", struct.pack("<4i", 1, channel, 1, channel)))
    if offset is not None:
        tx, rx = offset - 0.06, offset + 0.06
        heads.append(block(b"ATR", block_text(
            f"{tx:13.6E}    {0.0:13.6E}    {270.0:13.6E}  200   "
            f"{rx:13.6E}    {0.0:13.6E}    {270.0:13.6E}  200")))
    ints = struct.pack("<11i", 1028, n if count is None else count, 512,
                       n if count is None else count, 512, -1, 1, 1, -1, -1, 0)
    heads.append(block(b"H00" if processed else b"H", ints + numbers.encode("ascii")))
    with path.open("wb") as fh:
        fh.write(b"".join(heads))
        for i in range(n):
            fh.write(block(b"X" if i == odd_tag_at else b"R", a[i].astype("<i2").tobytes()))
        fh.write(tail)
    return path
