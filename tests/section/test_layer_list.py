"""Layer list sizing: the controls of every row stay fully visible."""


def test_layer_rows_fit_without_horizontal_scrolling(qgis_app, store_with_model):
    from dataclasses import replace

    from qgis.PyQt.QtGui import QFont
    from qgis.PyQt.QtWidgets import QScrollArea

    from groundwork_geophysics.core.colors import ColorScale
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.section.layer_list import LayerList

    st, p, _ = store_with_model
    prov = SectionDataProvider(st)
    ds_id = st.datasets(p.id)[0].id
    prov.set_style(ds_id, replace(prov.style(ds_id),
                                  scale=ColorScale("Spectral_r", 15.1, 501.0, True)))
    ll = LayerList()
    ll.setFont(QFont("Segoe UI", 9))                 # the QGIS UI font on Windows
    try:
        layers = prov.layers(p.id)
        layers[0].dataset = replace(layers[0].dataset, name="P2 P2_model_it2.dat")
        ll.set_layers(prov, layers)
        ll.resize(ll.minimumWidth(), 200)
        ll.show()
        qgis_app.processEvents()
        [row] = ll._rows.values()
        scroll = ll.findChild(QScrollArea)
        assert not scroll.horizontalScrollBar().isVisible()
        for widget in (row.scale_button, row.opacity):
            assert widget.visibleRegion().boundingRect() == widget.rect(), widget
        # the name gets the room first: the summary may be cut, never below its least
        # (its colour swatch stays)
        assert row.scale_button.width() >= row.scale_button.minimumSizeHint().width()
    finally:
        ll.close()
        ll.deleteLater()
        qgis_app.processEvents()


def test_cut_layer_name_keeps_its_start_and_its_end(qgis_app):
    """Names on one line often share their start ("Line 3 model", "Line 3 misfit"): a cut
    name keeps both ends, so the rows stay told apart."""
    from groundwork_geophysics.section.layer_list import _ElidedCheck
    check = _ElidedCheck("Transect 3 resistivity model (robust inversion)")
    check.resize(150, 20)
    check.show()
    qgis_app.processEvents()
    try:
        shown = check.text()
        assert "…" in shown
        assert shown.startswith("Tran") and shown.endswith("ion)")
    finally:
        check.close()
        check.deleteLater()


def test_layer_list_widens_in_its_splitter_for_full_names(qgis_app, store_with_model):
    from dataclasses import replace

    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtGui import QFont
    from qgis.PyQt.QtWidgets import QSplitter, QWidget

    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.section.layer_list import LayerList

    st, p, _ = store_with_model
    prov = SectionDataProvider(st)
    splitter = QSplitter(Qt.Orientation.Horizontal)
    splitter.setFont(QFont("Segoe UI", 9))
    splitter.addWidget(QWidget())
    ll = LayerList()
    splitter.addWidget(ll)
    splitter.setStretchFactor(0, 1)
    splitter.resize(1400, 300)
    splitter.show()                                  # sizes fixed while the list is empty
    qgis_app.processEvents()
    try:
        layers = prov.layers(p.id)
        layers[0].dataset = replace(layers[0].dataset, name="P2 P2_model_it2.dat")
        ll.set_layers(prov, layers)
        for _ in range(3):                          # the rows are laid out after the list
            qgis_app.processEvents()
        [row] = ll._rows.values()
        from groundwork_geophysics.section.layer_list import MAX_FIT_WIDTH
        # the list stays at most MAX_FIT_WIDTH wide and the name is shown in full
        assert splitter.sizes()[1] <= MAX_FIT_WIDTH
        assert row.check.text() == "P2 P2_model_it2.dat"
        assert "P2 P2_model_it2.dat" in row.check.toolTip()
        assert splitter.sizes()[0] > 800                         # the section keeps the rest
    finally:
        splitter.close()
        splitter.deleteLater()
        qgis_app.processEvents()


def _named_list(qgis_app, store_with_model, name):
    """(splitter, list, row) of a list in a 1400 px splitter holding the model as ``name``."""
    from dataclasses import replace

    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtGui import QFont
    from qgis.PyQt.QtWidgets import QSplitter, QWidget

    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.section.layer_list import LayerList
    st, p, _ = store_with_model
    prov = SectionDataProvider(st)
    splitter = QSplitter(Qt.Orientation.Horizontal)
    splitter.setFont(QFont("Segoe UI", 9))
    splitter.addWidget(QWidget())
    ll = LayerList()
    splitter.addWidget(ll)
    splitter.setStretchFactor(0, 1)
    splitter.resize(1400, 300)
    splitter.show()
    qgis_app.processEvents()
    layers = prov.layers(p.id)
    layers[0].dataset = replace(layers[0].dataset, name=name)
    ll.set_layers(prov, layers)
    for _ in range(3):                              # the rows are laid out after the list
        qgis_app.processEvents()
    [row] = ll._rows.values()
    return splitter, ll, row


def test_a_22_character_name_is_shown_in_full_at_the_default_width(qgis_app, store_with_model):
    from groundwork_geophysics.section.layer_list import MAX_FIT_WIDTH, MAX_HINT_WIDTH
    splitter, ll, row = _named_list(qgis_app, store_with_model, "GPR5 270 MHz, NW to SE")
    try:
        assert ll.sizeHint().width() <= MAX_FIT_WIDTH
        assert row.check.text() == "GPR5 270 MHz, NW to SE"              # not cut
        assert row.scale_button.width() >= row.scale_button.minimumSizeHint().width()
        assert splitter.sizes()[1] == ll.sizeHint().width()
        short, _ll, _row = _named_list(qgis_app, store_with_model, "P1")
        try:
            assert short.sizes()[1] <= MAX_HINT_WIDTH                    # as narrow as before
        finally:
            short.close()
            short.deleteLater()
    finally:
        splitter.close()
        splitter.deleteLater()
        qgis_app.processEvents()


def test_very_long_names_stop_at_the_cap(qgis_app, store_with_model):
    from groundwork_geophysics.section.layer_list import MAX_FIT_WIDTH
    name = "Transect 3 resistivity model, robust inversion, iteration 12"    # 60 characters
    assert len(name) == 60
    splitter, ll, row = _named_list(qgis_app, store_with_model, name)
    try:
        assert ll.sizeHint().width() == MAX_FIT_WIDTH
        assert splitter.sizes()[1] == MAX_FIT_WIDTH
        assert "…" in row.check.text() and name in row.check.toolTip()
    finally:
        splitter.close()
        splitter.deleteLater()
        qgis_app.processEvents()


def _list_in_splitter(qgis_app, store_with_model):
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtGui import QFont
    from qgis.PyQt.QtWidgets import QSplitter, QWidget

    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.section.layer_list import LayerList

    st, p, _ = store_with_model
    prov = SectionDataProvider(st)
    splitter = QSplitter(Qt.Orientation.Horizontal)
    splitter.setFont(QFont("Segoe UI", 9))
    splitter.addWidget(QWidget())
    ll = LayerList()
    splitter.addWidget(ll)
    splitter.setStretchFactor(0, 1)
    splitter.setCollapsible(0, False)
    splitter.resize(1400, 300)
    splitter.show()
    qgis_app.processEvents()
    ll.set_layers(prov, prov.layers(p.id))
    qgis_app.processEvents()
    return splitter, ll, prov, p


def _rebuild(qgis_app, ll, prov, p):
    """A rebuild of the rows (as after adding a layer or switching profile)."""
    ll.set_layers(prov, [])
    qgis_app.processEvents()
    ll.set_layers(prov, prov.layers(p.id))
    qgis_app.processEvents()


def test_collapsed_layer_list_stays_collapsed_on_rebuild(qgis_app, store_with_model):
    splitter, ll, prov, p = _list_in_splitter(qgis_app, store_with_model)
    try:
        assert splitter.sizes()[1] > 0
        splitter.setSizes([1400, 0])                 # dragged all the way to the right
        ll.sized_by_user = True                      # what the panel sets on splitterMoved
        qgis_app.processEvents()
        _rebuild(qgis_app, ll, prov, p)
        assert splitter.sizes()[1] == 0
    finally:
        splitter.close()
        splitter.deleteLater()
        qgis_app.processEvents()


def test_narrowed_layer_list_keeps_its_width_on_rebuild(qgis_app, store_with_model):
    splitter, ll, prov, p = _list_in_splitter(qgis_app, store_with_model)
    try:
        total = sum(splitter.sizes())
        narrow = ll.minimumWidth()
        splitter.setSizes([total - narrow, narrow])
        ll.sized_by_user = True
        qgis_app.processEvents()
        before = splitter.sizes()[1]
        _rebuild(qgis_app, ll, prov, p)
        assert splitter.sizes()[1] == before
    finally:
        splitter.close()
        splitter.deleteLater()
        qgis_app.processEvents()


def test_untouched_layer_list_still_grows_to_fit(qgis_app, store_with_model):
    splitter, ll, prov, p = _list_in_splitter(qgis_app, store_with_model)
    try:
        total = sum(splitter.sizes())
        splitter.setSizes([total - ll.minimumWidth(), ll.minimumWidth()])   # not by the user
        qgis_app.processEvents()
        _rebuild(qgis_app, ll, prov, p)
        assert splitter.sizes()[1] >= ll.sizeHint().width()
    finally:
        splitter.close()
        splitter.deleteLater()
        qgis_app.processEvents()


def _radar_row(qgis_app, store_with_model, width):
    """A layer list ``width`` wide with one radargram-like row: an antenna in the name and
    the longest look summary."""
    from dataclasses import replace

    from qgis.PyQt.QtGui import QFont

    from groundwork_geophysics.core.colors import ColorScale
    from groundwork_geophysics.core.trace_section import DisplayGain
    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.section.layer_list import LayerList

    st, p, _ = store_with_model
    prov = SectionDataProvider(st)
    ds_id = st.datasets(p.id)[0].id
    prov.set_style(ds_id, replace(
        prov.style(ds_id), scale=ColorScale("gray", -1.0, 1.0, False), clip_percent=98.0,
        max_depth=8.0, gain=DisplayGain(agc_window=20e-9, band_low=50e6, band_high=200e6,
                                        background="all")))
    layers = prov.layers(p.id)
    layers[0].dataset = replace(layers[0].dataset, name="GPR11 270 MHz, E to W")
    layers[0].traces = object()                  # drawn as a trace section: the look summary
    ll = LayerList()
    ll.setFont(QFont("Segoe UI", 9))
    ll.set_layers(prov, layers)
    ll.resize(width, 200)
    ll.show()
    for _ in range(2):                           # the row shares its room, then lays out
        qgis_app.processEvents()
    [row] = ll._rows.values()
    return ll, row


def test_the_name_keeps_its_room_beside_a_long_look_summary(qgis_app, store_with_model):
    from groundwork_geophysics.section.layer_list import MAX_HINT_WIDTH
    ll, row = _radar_row(qgis_app, store_with_model, MAX_HINT_WIDTH)
    try:
        full = row.scale_button.full_text()
        assert full == "clip 98 % · band-pass · background · AGC · to 8 m"
        assert row.check.text() == "GPR11 270 MHz, E to W"          # the name in full
        shown = row.scale_button.text()
        assert shown != full and shown.endswith("…") and full.startswith(shown[:-1])
        assert full in row.scale_button.toolTip()                    # the whole look
        assert row.scale_button.width() >= row.scale_button.minimumSizeHint().width()
    finally:
        ll.close()
        ll.deleteLater()
        qgis_app.processEvents()


def test_a_wide_list_shows_name_and_summary_in_full(qgis_app, store_with_model):
    ll, row = _radar_row(qgis_app, store_with_model, 700)
    try:
        assert row.check.text() == "GPR11 270 MHz, E to W"
        assert row.scale_button.text() == row.scale_button.full_text()
        assert row.scale_button.full_text() not in row.scale_button.toolTip()
    finally:
        ll.close()
        ll.deleteLater()
        qgis_app.processEvents()


def test_a_narrow_list_cuts_the_name_in_the_middle_last(qgis_app, store_with_model):
    ll, row = _radar_row(qgis_app, store_with_model, 100)     # held at its least width
    try:
        assert row.scale_button.width() == row.scale_button.minimumSizeHint().width()
        name = row.check.text()
        assert "…" in name and name.startswith("GPR") and name.endswith("W")
        assert "GPR11 270 MHz, E to W" in row.check.toolTip()
        for widget in (row.scale_button, row.opacity):
            assert widget.visibleRegion().boundingRect() == widget.rect(), widget
    finally:
        ll.close()
        ll.deleteLater()
        qgis_app.processEvents()


def test_the_fill_button_sits_under_the_rows_and_moves_nothing(qgis_app, store_with_model):
    """Fill Between Soundings appears right under the rows (or the empty text): the list's
    size, its rows and the empty text keep their places; it does not widen the list."""
    from qgis.PyQt.QtGui import QFont

    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.section.layer_list import NO_DATASETS_COLUMNS, LayerList

    st, p, _ = store_with_model
    prov = SectionDataProvider(st)
    ll = LayerList()
    ll.setFont(QFont("Segoe UI", 9))
    try:
        for layers in (prov.layers(p.id), []):
            ll.set_layers(prov, layers)
            if not layers:
                ll.set_columns_shown(True)
                assert ll._empty.text() == NO_DATASETS_COLUMNS
            ll.set_fill_offers([])
            ll.resize(ll.minimumWidth(), 200)
            ll.show()
            qgis_app.processEvents()
            before = (ll.size(), ll.minimumWidth(), ll._empty.geometry(),
                      [r.geometry() for r in ll._rows.values()])
            ll.set_fill_offers([("pts", "TEM soundings")])
            qgis_app.processEvents()
            assert ll.fill_button.isVisible()
            assert (ll.size(), ll.minimumWidth(), ll._empty.geometry(),
                    [r.geometry() for r in ll._rows.values()]) == before
            below = max([r.geometry().bottom() for r in ll._rows.values()], default=-1)
            assert ll._fill_box.geometry().top() > below
            if not layers:                           # the empty text stays above it
                top = ll._fill_box.mapTo(ll, ll._fill_box.rect().topLeft()).y()
                assert top > ll._empty.geometry().bottom()
            ll.set_fill_offers([])
            qgis_app.processEvents()
            assert not ll.fill_button.isVisible()
    finally:
        ll.close()
        ll.deleteLater()
        qgis_app.processEvents()


def test_the_fill_button_stays_in_view_under_many_rows(qgis_app, store_with_model):
    """Item 15: with 12 rows in a short list the rows scroll, Fill Between Soundings stays
    in view under them (outside the scrolled area); hidden, it takes no room."""
    from dataclasses import replace

    from qgis.PyQt.QtCore import QRect
    from qgis.PyQt.QtGui import QFont

    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.section.layer_list import LayerList

    st, p, _ = store_with_model
    prov = SectionDataProvider(st)
    [one] = prov.layers(p.id)
    layers = [replace(one, dataset=replace(one.dataset, id=f"d{i}", name=f"Model {i}"))
              for i in range(12)]
    ll = LayerList()
    ll.setFont(QFont("Segoe UI", 9))
    try:
        ll.set_layers(prov, layers)
        ll.set_fill_offers([("pts", "TEM soundings")])
        ll.resize(ll.minimumWidth(), 300)
        ll.show()
        qgis_app.processEvents()
        assert len(ll._rows) == 12 and ll._scroll.verticalScrollBar().isVisible()
        button = QRect(ll.fill_button.mapTo(ll, ll.fill_button.rect().topLeft()),
                       ll.fill_button.size())
        assert ll.rect().contains(button), (button, ll.rect())
        assert not ll._scroll.isAncestorOf(ll.fill_button)
        assert ll.fill_button.visibleRegion().boundingRect() == ll.fill_button.rect()
        ll.set_fill_offers([])
        qgis_app.processEvents()
        assert not ll.fill_button.isVisible()
        assert ll._scroll.geometry().bottom() >= button.top()           # the room is the list's
        ll.set_layers(prov, layers[:2])            # a few rows: right under the last one
        ll.set_fill_offers([("pts", "TEM soundings")])
        qgis_app.processEvents()
        last = list(ll._rows.values())[-1]
        under = last.mapTo(ll, last.rect().bottomLeft()).y()
        top = ll.fill_button.mapTo(ll, ll.fill_button.rect().topLeft()).y()
        assert 0 < top - under <= 12, (under, top)
    finally:
        ll.close()
        ll.deleteLater()
        qgis_app.processEvents()


def _twelve_rows(qgis_app, store_with_model, height=300):
    from dataclasses import replace

    from qgis.PyQt.QtGui import QFont

    from groundwork_geophysics.section.data import SectionDataProvider
    from groundwork_geophysics.section.layer_list import LayerList

    st, p, _ = store_with_model
    prov = SectionDataProvider(st)
    [one] = prov.layers(p.id)
    layers = [replace(one, dataset=replace(one.dataset, id=f"d{i}", name=f"Model {i}"))
              for i in range(12)]
    ll = LayerList()
    ll.setFont(QFont("Segoe UI", 9))
    ll.set_layers(prov, layers)
    ll.resize(ll.minimumWidth(), height)
    ll.show()
    qgis_app.processEvents()
    return ll, prov, layers


def _on_screen(ll):
    """Where each row stands in the list (what the user sees), top first."""
    from qgis.PyQt.QtCore import QPoint
    return [r.mapTo(ll, QPoint(0, 0)).y() for r in ll._rows.values()]


def test_showing_the_fill_button_never_moves_a_row_on_screen(qgis_app, store_with_model):
    """Review: on-screen positions, at the top, in the middle and at the very bottom of the
    scrolled rows. Showing the button moves nothing; hiding it moves nothing either, except
    at the very bottom, where the rows may come down by at most the button's height (the
    room it gives back; a hidden button takes none)."""
    ll, _prov, _layers = _twelve_rows(qgis_app, store_with_model)
    bar = ll._scroll.verticalScrollBar()
    try:
        ll.set_fill_offers([])
        qgis_app.processEvents()
        assert bar.maximum() > 0
        for where in ("top", "middle", "bottom"):
            value = {"top": 0, "middle": bar.maximum() // 2, "bottom": bar.maximum()}[where]
            bar.setValue(value)
            qgis_app.processEvents()
            before = _on_screen(ll)
            ll.set_fill_offers([("pts", "TEM soundings")])
            qgis_app.processEvents()
            assert _on_screen(ll) == before, where                  # showing: never
            if where == "bottom":
                bar.setValue(bar.maximum())                         # still at the very end
                qgis_app.processEvents()
            shown = _on_screen(ll)
            height = ll._fill_box.height()
            ll.set_fill_offers([])
            qgis_app.processEvents()
            after = _on_screen(ll)
            if where == "bottom":
                shifts = {a - b for a, b in zip(after, shown)}
                assert len(shifts) == 1 and 0 <= shifts.pop() <= height, (shown, after)
            else:
                assert after == shown, where                        # hiding: nothing moves
    finally:
        ll.close()
        ll.deleteLater()
        qgis_app.processEvents()
