"""The files a reader reads beside a data file by a rule of its own (``Reader.companions``):
Package Project packs them, so each reader that reads such a file must name it."""
import shutil
from pathlib import Path

import numpy as np

from groundwork_geophysics import readers
from groundwork_geophysics.readers.base import FILE_OPTIONS

R2_RUN = Path(__file__).resolve().parents[1] / "fixtures" / "ert" / "r2_guelpe_t3"


def _names(paths) -> list:
    return sorted(Path(p).name for p in paths)


def test_a_resipy_misfit_names_its_electrodes_and_r2_out(tmp_path):
    for f in R2_RUN.iterdir():
        shutil.copy(f, tmp_path / f.name)
    err = tmp_path / "f001_err.dat"
    assert _names(readers.companions(err, "r2_err")) == ["R2.out", "electrodes.dat"]
    assert _names(readers.companions(err)) == ["R2.out", "electrodes.dat"]   # detected
    (tmp_path / "R2.out").unlink()
    assert _names(readers.companions(err, "r2_err")) == ["electrodes.dat"]
    # electrodes named in the options are read instead: an option file (FILE_OPTIONS)
    assert "electrodes" in FILE_OPTIONS
    assert readers.companions(err, "r2_err", {"electrodes": "pos.dat"}) == []


def test_a_refrapy_model_names_its_topography(tmp_path):
    model = tmp_path / "L1_xzv.txt"
    model.write_text("x z velocity converage standardized coverage sc_v\n0 0 300 1 1 300\n")
    assert readers.companions(model, "refrapy_xzv") == []
    (tmp_path / "L1_topography.txt").write_text("x z\n0 0\n10 0\n")
    assert _names(readers.companions(model, "refrapy_xzv")) == ["L1_topography.txt"]


def test_a_radar_line_names_the_other_file_of_its_pair(tmp_path):
    from gpr_files import write_impulseradar, write_pulseekko
    dt1 = write_pulseekko(tmp_path / "LINE01.DT1", np.zeros((4, 8), np.float32), 8.0,
                          bytes_per_point=4)
    hd = next(p for p in tmp_path.iterdir() if p.suffix.lower() == ".hd")
    assert readers.companions(dt1, "pulseekko") == [hd]
    assert readers.companions(hd, "pulseekko") == [dt1]     # either file of the line is read
    iprb = write_impulseradar(tmp_path / "ch1.iprb", np.zeros((4, 8), np.int16), 50.0)
    iprh = next(p for p in tmp_path.iterdir() if p.suffix.lower() == ".iprh")
    assert readers.companions(iprb, "impulseradar") == [iprh]
    assert readers.companions(iprh, "impulseradar") == [iprb]


def test_a_reader_without_companions_and_an_unknown_reader_name_none(tmp_path):
    shutil.copy(Path(__file__).resolve().parents[1] / "fixtures" / "ert" / "f001_res.dat",
                tmp_path / "f001_res.dat")
    (tmp_path / "electrodes.dat").write_text("0 0 0\n")
    assert readers.companions(tmp_path / "f001_res.dat") == []
    assert readers.companions(tmp_path / "f001_res.dat", "no such reader") == []
