"""The Open Mining Format writer, checked with the official ``omf`` library (in .testlibs;
the tests are skipped without it)."""
import numpy as np
import pytest

omf = pytest.importorskip("omf")


def _scene():
    from groundwork_geophysics.export.scene import (LINES, ON_VERTICES, POINTS, SURFACE,
                                                    Element, Scene, Values)
    ramp = np.c_[np.linspace(0, 255, 8), np.zeros(8), np.linspace(255, 0, 8)].astype(int)
    stations = Element(POINTS, "Stations P1", "Stations",
                       [[0, 0, 100], [5, 0, 100.5], [10, 0, 101]],
                       values=[Values("number", np.array([1.0, 2, 3]), ON_VERTICES),
                               Values("name", on=ON_VERTICES, texts=["E1", "E2", "E1"])])
    soundings = Element(LINES, "Soundings", "Soundings",
                        [[1, 1, 100], [1, 1, 95], [1, 1, 80]], [[0, 1], [1, 2]],
                        values=[Values("resistivity", np.array([10.0, 1000.0]), unit="ohm.m",
                                       colours=ramp, limits=(10.0, 1000.0), log=True)],
                        colour=(200, 30, 30), description="TEM")
    model = Element(SURFACE, "P1: model", "Models",
                    [[0, 0, 100], [10, 0, 100], [10, 0, 90], [0, 0, 90]],
                    [[0, 1, 2], [0, 2, 3]],
                    values=[Values("velocity", np.array([800.0, np.nan]), unit="m/s",
                                   colours=ramp, limits=(500.0, 3000.0))])
    empty = Element(POINTS, "Nothing", "Stations", np.empty((0, 3)))
    return Scene("Site", "EPSG:25832", "ETRS89 / UTM zone 32N",
                 [stations, soundings, model, empty], ["P2 has no real heights."],
                 "Groundwork 0.0")


def test_the_official_reader_reads_what_is_written(tmp_path):
    from groundwork_geophysics.export.omf import write_omf
    path = tmp_path / "site.omf"
    assert write_omf(_scene(), path, author="someone") == 3      # the empty one left out
    assert path.read_bytes()[4:14] == b"OMF-v0.9.0"
    project = omf.OMFReader(str(path)).get_project()
    assert project.validate()
    assert project.name == "Site" and project.units == "m" and project.author == "someone"
    assert "EPSG:25832 (ETRS89 / UTM zone 32N)" in project.description
    assert "P2 has no real heights." in project.description
    points, lines, surface = project.elements
    assert isinstance(points, omf.PointSetElement) and points.name == "Stations P1"
    assert np.allclose(points.geometry.vertices.array, [[0, 0, 100], [5, 0, 100.5],
                                                        [10, 0, 101]])
    number, name = points.data
    assert number.location == "vertices" and list(number.array.array) == [1.0, 2.0, 3.0]
    assert isinstance(name, omf.MappedData) and list(name.array.array) == [0, 1, 0]
    assert list(name.legends[0].values.array) == ["E1", "E2"]
    assert isinstance(lines, omf.LineSetElement) and tuple(lines.color) == (200, 30, 30)
    assert lines.description == "TEM"
    assert np.array_equal(lines.geometry.segments.array, [[0, 1], [1, 2]])
    logged, raw = lines.data
    assert logged.name == "log10 resistivity (ohm.m)" and logged.location == "segments"
    assert np.allclose(logged.array.array, [1.0, 3.0])
    assert list(logged.colormap.limits) == [1.0, 3.0] and len(logged.colormap.gradient.array) == 128
    assert tuple(logged.colormap.gradient.array[0]) == (0, 0, 255)
    assert raw.name == "resistivity (ohm.m)" and list(raw.array.array) == [10.0, 1000.0]
    assert isinstance(surface, omf.SurfaceElement)
    assert np.array_equal(surface.geometry.triangles.array, [[0, 1, 2], [0, 2, 3]])
    [velocity] = surface.data
    assert velocity.location == "faces" and velocity.array.array[0] == 800.0
    assert np.isnan(velocity.array.array[1]) and list(velocity.colormap.limits) == [500.0, 3000.0]


def test_a_broken_element_is_refused(tmp_path):
    from groundwork_geophysics.export.omf import write_omf
    from groundwork_geophysics.export.scene import SURFACE, Element, Scene, Values
    bad = Element(SURFACE, "bad", "Models", [[0, 0, 0], [1, 0, 0], [1, 0, 1]], [[0, 1, 2]],
                  values=[Values("v", np.array([1.0, 2.0]))])
    with pytest.raises(ValueError, match="2 values for 1 cells"):
        write_omf(Scene("x", "EPSG:25832", elements=[bad]), tmp_path / "x.omf")
