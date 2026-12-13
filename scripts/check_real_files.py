"""Try every data file under the given folders with the readers and say which are refused,
and why.

    python scripts/check_real_files.py <folder> [<folder> ...]

Run before a release over the real survey files at hand: a reader built on a few example
files easily turns out too narrow for the next real one. Prints the count per reader, the
refusals grouped by their reason and the files no reader recognises. Needs numpy only (no
QGIS); files over 150 MB are detected but not read.
"""
import collections
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from groundwork_geophysics import readers  # noqa: E402
from groundwork_geophysics.readers.segy_radar import channel_sources  # noqa: E402

ROOTS = [Path(p) for p in sys.argv[1:]]
EXT = {".dat", ".vtk", ".inv", ".z2d", ".data", ".ohm", ".sgy", ".segy", ".dzt", ".nx", ".dt1",
       ".xyz", ".mdl", ".res", ".txt", ".csv", ".vector", ".rd3", ".rad", ".dzx", ".gpr",
       ".iprb", ".dt", ".d00", ".mod2d", ".stg", ".tx0", ".bin", ".srt", ".sgt", ".vs", ".shm", ".tom", ".usf",
       ".mod", ".err", ".out"}
SKIP = ("pygimli_env", "whisper_env", "site-packages", "node_modules", ".git", "video")
rows = []
for root in ROOTS:
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP]
        for f in files:
            p = Path(d) / f
            if p.suffix.lower() not in EXT:
                continue
            try:
                size = p.stat().st_size
            except OSError:
                continue
            try:
                found = readers.detect(p)
            except Exception as exc:
                found = [f"DETECT CRASH {type(exc).__name__}"]
            status, why = "undetected", ""
            if found:
                if size > 150e6:
                    status, why = "skipped (large)", ""
                else:
                    t = time.time()
                    try:
                        # a SEG-Y file with every channel of a pass: its first channel
                        target = channel_sources(p)[0] if found[0] == "segy_radar" else p
                        readers.read(target)
                        status = "ok"
                    except ValueError as exc:
                        status, why = "refused", str(exc).replace(p.name, "<file>")[:230]
                    except Exception as exc:
                        status, why = "CRASH", f"{type(exc).__name__}: {exc}"[:230]
                    if time.time() - t > 20:
                        why += f" [slow {time.time() - t:.0f}s]"
            rows.append((str(root), p, found[0] if found else "", status, why))

by = collections.Counter((r[2] or "-", r[3]) for r in rows)
print("== counts (reader, status)")
for k, v in sorted(by.items()):
    print(f"  {k[0]:16s} {k[1]:16s} {v}")
print("== refused / crashed, grouped by reason")
groups = collections.defaultdict(list)
for root, p, reader, status, why in rows:
    if status in ("refused", "CRASH"):
        groups[(reader, status, why)].append(p)
for (reader, status, why), ps in sorted(groups.items(), key=lambda kv: -len(kv[1])):
    print(f"[{len(ps)}] {reader} {status}: {why}")
    for p in ps[:3]:
        print("      ", p)
print("== undetected, by extension and folder")
und = collections.Counter()
ex = {}
for root, p, reader, status, why in rows:
    if status == "undetected":
        key = (p.suffix.lower(), str(p.parent)[:90])
        und[key] += 1
        ex.setdefault(key, p.name)
for k, v in sorted(und.items(), key=lambda kv: (kv[0][0], -kv[1])):
    print(f"  {k[0]:8s} {v:4d}  {k[1]}  e.g. {ex[k]}")
