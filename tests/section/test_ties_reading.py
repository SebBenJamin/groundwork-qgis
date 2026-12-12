"""Ties to crossing profiles never wait for those profiles' models: a crossing profile not
read yet is tied without columns, its models are asked for, and the full tie comes once they
are in. Plates always read everything."""
import numpy as np

from groundwork_geophysics.core.model import Dataset, file_fingerprint, profile_from_stations


def _crossing(st, src):
    """A second profile crossing P1 (x 0..50 at y 0) at x 25, with its own model."""
    q, s = profile_from_stations("Q", "EPSG:25832",
                                 np.array([[25, -25, 101], [25, 25, 101.0]]))
    st.save_profile(q)
    st.save_station_set(s)
    mt, sha = file_fingerprint(src)
    st.save_dataset(Dataset("dQ", q.id, s.id, "ert_model", str(src), mt, sha, "r2_res_dat",
                            {"z_kind": "elevation"}, {}, name="Q model"))
    return q


def test_unread_crossing_profiles_are_tied_later(qgis_app, store_with_model):
    from groundwork_geophysics.section.data import SectionDataProvider, run_job
    st, p, src = store_with_model
    q = _crossing(st, src)
    provider = SectionDataProvider(st)
    asked = []
    provider.on_unread_ties = asked.extend
    [tie] = provider.ties(p.id)
    assert tie.other_id == q.id and tie.columns == [] and asked == [q.id]
    for job in provider.unread([q.id]):
        provider.take(job, run_job(job))
    [tie] = provider.ties(p.id)                     # the partial ties were not kept
    assert tie.columns


def test_plate_snapshots_read_crossings_fully(qgis_app, store_with_model):
    from groundwork_geophysics.core.plates import FrameLook, ModelLook
    from groundwork_geophysics.section.data import SectionDataProvider
    st, p, src = store_with_model
    _crossing(st, src)
    provider = SectionDataProvider(st)
    provider.on_unread_ties = lambda ids: None
    snap = provider.snapshot(p.id, look=FrameLook([ModelLook("d1")]))
    assert [len(t.columns) > 0 for t in snap.context.ties] == [True]


def _crossing_swath(st, tmp_path, src=None):
    """A swath of three radargrams crossing P1 at x 25 (the middle one shown), with a model
    of its own when ``src`` is given."""
    from swath_store import add_dzt, add_profile
    q, s = add_profile(st, "S", xy=((25.0, -25.0), (25.0, 25.0)), z=101.0)
    for k, (did, offset) in enumerate((("s1", -0.12), ("s2", None), ("s3", 0.12)), start=1):
        add_dzt(st, tmp_path, q, s, did, k, offset)
    if src is not None:
        mt, sha = file_fingerprint(src)
        st.save_dataset(Dataset("dS", q.id, s.id, "ert_model", str(src), mt, sha,
                                "r2_res_dat", {"z_kind": "elevation"}, {}, name="S model"))
    return q


def _counting_reads(provider):
    """The dataset ids ``provider`` reads (or takes from the remembered reads) from now on."""
    read = provider._read
    seen = []

    def counted(d, profile=None):
        seen.append(d.id)
        return read(d, profile)
    provider._read = counted
    return seen


def test_a_crossing_swath_of_radargrams_alone_is_tied_without_reading_it(qgis_app,
                                                                         store_with_model,
                                                                         tmp_path):
    from groundwork_geophysics.section.data import SectionDataProvider
    st, p, _src = store_with_model
    q = _crossing_swath(st, tmp_path)
    provider = SectionDataProvider(st)
    asked = []
    provider.on_unread_ties = asked.extend
    seen = _counting_reads(provider)
    [tie] = provider.ties(p.id)
    # a radargram gives no column: the swath is tied at once, nothing of it read or asked for
    assert tie.other_id == q.id and tie.columns == [] and asked == []
    provider.notify_changed()
    [tie] = provider.ties(p.id, defer=False)
    assert tie.other_id == q.id and tie.columns == []
    assert not [i for i in seen if i in ("s1", "s2", "s3")]


def test_a_crossing_swath_with_a_model_reads_its_shown_channel_only(qgis_app, store_with_model,
                                                                    tmp_path):
    from groundwork_geophysics.section.data import SectionDataProvider
    st, p, src = store_with_model
    q = _crossing_swath(st, tmp_path, src)
    provider = SectionDataProvider(st)
    seen = _counting_reads(provider)
    [tie] = provider.ties(p.id, defer=False)
    assert tie.other_id == q.id and len(tie.columns) == 1     # the model's
    # the colour limits of the swath are no business of a tie: its other channels stay unread
    assert "s2" in seen and "s1" not in seen and "s3" not in seen
