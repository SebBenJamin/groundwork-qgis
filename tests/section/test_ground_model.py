"""A model-based hunt for the paths reviews keep finding: many seeded random sequences of
drawing, editing, deleting, undo / redo, ground changes (inside and outside the pieces, 2 cm
and 50 cm), heights lost and regained (unchanged or corrected), Follow the New Ground Line,
Keep Elevations, Reference Height…, Freeze, Start from This Version and save-and-reopen,
driven through the panel's own controller. A small reference model tracks, for every pick,
its depth below the ground it was last drawn on or confirmed against.

After every step: (1) no stored elevation changed unless the step was an edit of that pick,
Follow, Reference Height… or the automatic settle, each by exactly what it says; (2) undo and
redo put back every pick and what is remembered exactly; (3) frozen versions never change;
(4) where nothing is left to decide, each pick's depth below the current ground is the
model's (within the 5 cm the note allows, twice, and rounding); (5) nothing raises.

``GW_GROUND_SEQUENCES`` sets the number of sequences (default 6 of 40 steps, about 30 s;
a long hunt of 300 runs in parts with ``GW_GROUND_FIRST``)."""
import copy
import os
import random
from dataclasses import replace

import numpy as np
import pytest
from test_ground_changed import _sounding, _Source

from groundwork_geophysics.section.topography import (INTERP_GROUND, KEPT_LOCAL,
                                                      LOCAL_PIECE_IDS, REAL_KINDS)

CRS = "EPSG:25832"
SEQUENCES = int(os.environ.get("GW_GROUND_SEQUENCES", "6"))
#: the first seed (a long hunt is run in parts)
FIRST = int(os.environ.get("GW_GROUND_FIRST", "0"))
STEPS = 40
#: metres: a pick's depth below the current ground may differ from the model's by the 5 cm
#: the note allows on each of two lines (the remembered one and the one it was drawn on) and
#: the centimetre of the remembered record
TOL = 0.12
EXACT = 1e-6
SOUNDINGS = (20.0, 60.0, 90.0)


class Failure(AssertionError):
    pass


class World:
    """One profile on its own store, the panel on it, the reference model beside it."""

    def __init__(self, dock, path, rng, policy):
        from groundwork_geophysics.core.model import profile_from_polyline
        from groundwork_geophysics.store.gpkg_store import ProjectStore
        self.dock, self.path, self.rng, self.policy = dock, path, rng, policy
        st = ProjectStore.create(path, CRS)
        self.profile = profile_from_polyline("G", CRS, np.array([[0.0, 0.0], [100.0, 0.0]]))
        st.save_profile(self.profile)
        st.ensure_interpretation()
        self.pid = self.profile.id
        self.tops = [213.0, 214.0, 212.5]
        self.heights = True
        self.source = _Source(self._points())
        self.names = 0
        self.commands = 0                       # Follow / Keep steps the wrapper recorded
        self.model = {}                         # name -> {"s", "d", "frame"}
        self.frozen = {}                        # version id -> (pieces, grounds, model)
        self.attach(st)
        self.hist = [(self.snap(), {})]
        self.log = []

    # -- the panel -----------------------------------------------------------------------
    def _points(self):
        return [_sounding(s, z) for s, z in zip(SOUNDINGS, self.tops)]

    def attach(self, st):
        from groundwork_geophysics.section.data import SectionDataProvider
        from groundwork_geophysics.section.profile_source import (register_source,
                                                                  unregister_source)
        old = getattr(self, "_registered", None)
        provider = SectionDataProvider(st)
        provider.context_source = self.source
        self._registered = register_source(provider)
        self.dock.set_provider(provider, self._registered)
        if old is not None:
            unregister_source(old)
        self.st, self.prov = st, provider
        ctl = self.ctl = self.dock.interp
        ctl.form_factory = self._form
        ctl.notify = lambda text: None
        ctl.ask_ground = self._ask
        self.dock.open_profile(self.pid)
        self._wrap()

    def _wrap(self):
        """Follow and Keep (also when answered in the question box) tell the model."""
        ctl = self.ctl
        if getattr(ctl, "_model_wrapped", None) is self:
            return
        cls = type(ctl)
        ctl.follow_ground = lambda: self._command(cls.follow_ground.__get__(ctl), "follow")
        ctl.keep_elevations = lambda: self._command(cls.keep_elevations.__get__(ctl), "keep")
        ctl.undo.clear = self._clear_hook(ctl.undo)
        ctl._model_wrapped = self

    def _clear_hook(self, undo):
        from groundwork_geophysics.section.interp_undo import InterpUndo

        def clear():
            InterpUndo.clear(undo)
            self.cleared = True
        return clear

    def _form(self, feature, _suggestions, _names):
        self.names += 1
        feature.name = f"P{self.names}"
        return feature

    def _ask(self, _change):
        answer = self.policy if self.policy != "mixed" else self.rng.choice(
            ["follow", "keep", "keep", None])
        self.log.append(f"  asked: {answer}")
        return answer

    # -- reading what is stored ------------------------------------------------------------
    def pieces(self, version=None):
        version = version or self.st.current_version().id
        names = {f.id: f.name for f in self.st.features(version)}
        return {names.get(p.feature_id, p.id): p for p in self.st.pieces(version, self.pid)}

    def state(self):
        return self.prov.interp_state(self.pid)

    def snap(self):
        """What is stored: each pick (by name: id, vertices) and what is remembered."""
        return ({n: (p.id, [tuple(v) for v in p.vertices]) for n, p in self.pieces().items()},
                self.state())

    def surface(self):
        return self.prov.surface(self.pid)

    def real(self):
        s = self.surface()
        return s is not None and s.kind in REAL_KINDS

    # -- the model -------------------------------------------------------------------------
    def mark(self):
        return self.ctl.undo.stack.index(), self.commands

    def pushed(self, mark) -> bool:
        """Whether the step itself pushed onto the undo stack (beside a Follow or Keep it
        asked for, which the wrapper recorded)."""
        index, commands = mark
        return self.ctl.undo.stack.index() - index - (self.commands - commands) > 0

    def record_push(self):
        i = self.ctl.undo.stack.index()
        del self.hist[i:]
        self.hist.append((self.snap(), copy.deepcopy(self.model)))

    def _command(self, method, kind):
        before, stack = self.snap(), self.ctl.undo.stack
        n0 = stack.index()
        surface, ground = self.surface(), self.prov.interp_ground(self.pid)
        result = method()
        if stack.index() == n0:                 # nothing done (nothing to decide, failed)
            self.expect_unchanged(before, f"{kind} that did nothing")
            return result
        self.log.append(f"  -> {kind}")
        after = self.snap()
        marked = set(before[1][LOCAL_PIECE_IDS] or ())
        for name, (pid, verts) in before[0].items():
            new = after[0][name][1]
            if pid in marked or kind == "keep":
                if new != verts:
                    raise Failure(f"{kind} moved {name}: {verts} -> {new}")
                if kind == "keep" and surface.kind in REAL_KINDS:
                    self.model[name]["d"] = self.depth_of(new, surface.line)
                continue
            want = [float(np.interp(s, *surface.line) - (np.interp(s, *ground) - z))
                    for s, z in verts]
            if not np.allclose([z for _s, z in new], want, atol=EXACT):
                raise Failure(f"follow moved {name} to {new}, not {want}")
            if surface.kind not in REAL_KINDS:
                self.model[name]["frame"] = "local"
        self.commands += 1
        self.record_push()
        return result

    @staticmethod
    def depth_of(verts, line):
        return [float(np.interp(s, *line) - z) for s, z in verts]

    def expect_unchanged(self, before, why):
        now = self.snap()
        if now != before:
            raise Failure(f"{why} changed what is stored:\n{before}\n{now}")

    def check(self):
        """(3) frozen versions, (4) depths where nothing is left to decide, and one more:
        a pick stored at elevations always has a remembered ground."""
        for vid, (pieces, grounds, _model) in self.frozen.items():
            now = {n: [tuple(v) for v in p.vertices] for n, p in self.pieces(vid).items()}
            if now != pieces or self.st.frozen_grounds(vid) != grounds:
                raise Failure(f"frozen version {vid} changed")
        snap = self.snap()
        marked = set(snap[1][LOCAL_PIECE_IDS] or ())
        unmarked = [n for n, (pid, _v) in snap[0].items() if pid not in marked]
        if unmarked and snap[1][INTERP_GROUND] is None:
            raise Failure(f"{unmarked} stored at elevations but no ground is remembered")
        if set(snap[0]) != set(self.model):
            raise Failure(f"stored picks {sorted(snap[0])}, the model {sorted(self.model)}")
        for name, (pid, _v) in snap[0].items():
            frame = "local" if pid in marked else "elev"
            if self.model[name]["frame"] != frame:
                raise Failure(f"{name} is {frame}, the model says {self.model[name]['frame']}")
        surface = self.surface()
        if self.prov.ground_change(self.pid) is not None:
            return
        local = surface.kind not in REAL_KINDS
        for name, (pid, verts) in snap[0].items():
            m = self.model[name]
            if local and m["frame"] == "elev":
                continue                        # kept while without heights
            d = self.depth_of(verts, surface.line)
            off = max(abs(a - b) for a, b in zip(d, m["d"]))
            if off > TOL:
                raise Failure(f"{name}: depth below the ground {d}, the model {m['d']} "
                              f"(off by {off:.3f} m)")

    # -- the steps ---------------------------------------------------------------------------
    def refresh(self, why):
        """What the panel does after a change of the ground: refresh (and settle)."""
        before, ground = self.snap(), self.prov.interp_ground(self.pid)
        old_local = self._local_line()
        waited = bool(before[1][LOCAL_PIECE_IDS] or before[1][KEPT_LOCAL])
        self.cleared = False
        self.prov.notify_changed()
        self.dock._refresh_now()
        after = self.snap()
        if after == before:
            if self.cleared:
                self.hist = [(after, copy.deepcopy(self.model))]
            return
        if not (waited and self.real()):
            raise Failure(f"{why} changed what is stored:\n{before}\n{after}")
        onto = ground if ground is not None else self.surface().line
        marked = set(before[1][LOCAL_PIECE_IDS] or ())
        for name, (pid, verts) in before[0].items():
            new = after[0][name][1]
            if pid not in marked:
                if new != verts:
                    raise Failure(f"the settle moved {name}, stored at elevations")
                continue
            want = [float(np.interp(s, *onto) - (np.interp(s, *old_local) - z))
                    for s, z in verts]
            if not np.allclose([z for _s, z in new], want, atol=EXACT):
                raise Failure(f"the settle put {name} at {new}, not {want}")
            self.model[name]["frame"] = "elev"
        if not self.cleared:
            raise Failure("the settle kept the undo steps")
        self.hist = [(after, copy.deepcopy(self.model))]

    def _local_line(self):
        built = self.prov._build(self.pid)
        return self.prov._local_kind_surface(built.profile, built.datasets,
                                             self.prov._placed_of(built)).line

    def step(self):
        ops = [("draw", 6), ("edit", 2), ("delete", 1), ("undo", 3), ("redo", 2),
               ("change", 4), ("lose", 1), ("regain", 1), ("follow", 1), ("keep", 1),
               ("reference", 1), ("freeze", 1), ("start", 1), ("reopen", 1)]
        op = self.rng.choices([o for o, _w in ops], [w for _o, w in ops])[0]
        with self.st.reading():                 # reads share one open file, as in a pass
            getattr(self, "op_" + op)()
        with self.st.reading():
            self.check()

    def op_draw(self):
        rng = self.rng
        a = rng.uniform(2.0, 85.0)
        s = sorted({round(a + rng.uniform(0, 12), 2) for _ in range(rng.choice([2, 3]))} | {
            round(a, 2)})
        surface = self.surface()
        depth = rng.uniform(3.0, 9.0)
        pts = [(x, round(float(np.interp(x, *surface.line)) - depth, 2)) for x in s]
        self.log.append(f"draw {pts} ({'real' if self.real() else 'local'})")
        local = surface.kind not in REAL_KINDS
        mark = self.mark()
        self.ctl._finished("line", pts)
        if not self.pushed(mark):               # cancelled, or only Follow / Keep
            return
        surface = self.surface()                # Follow may have run: drawn on the ground now
        name = f"P{self.names}"
        piece = self.pieces()[name]
        if piece.vertices != [tuple(p) for p in pts]:
            raise Failure(f"{name} stored as {piece.vertices}, drawn {pts}")
        self.model[name] = {"d": self.depth_of(piece.vertices, surface.line),
                            "frame": "local" if local else "elev"}
        self.record_push()

    def _pick(self):
        pieces = self.pieces()
        return None if not pieces else self.rng.choice(sorted(pieces.items()))

    def op_edit(self):
        hit = self._pick()
        if hit is None:
            return
        name, piece = hit
        new = replace(piece, vertices=[(s, round(z - 1.0, 2)) for s, z in piece.vertices])
        self.log.append(f"edit {name}")
        mark = self.mark()
        self.ctl.replace_piece(piece, new)
        if not self.pushed(mark):
            return
        stored = self.pieces()[name]
        if stored.vertices != new.vertices:
            raise Failure(f"edit stored {stored.vertices}, not {new.vertices}")
        surface = self.surface()
        self.model[name]["d"] = self.depth_of(stored.vertices, surface.line)
        self.record_push()

    def op_delete(self):
        hit = self._pick()
        if hit is None:
            return
        name, piece = hit
        self.log.append(f"delete {name}")
        self.ctl.delete_piece(piece)
        if name in self.pieces():
            raise Failure(f"{name} not deleted")
        self.model.pop(name)
        self.record_push()

    def _undo_redo(self, which):
        stack = self.ctl.undo.stack
        can = stack.canUndo() if which == "undo" else stack.canRedo()
        if not can:
            return
        self.log.append(f"{which} ({stack.text(stack.index() - (which == 'undo'))})")
        getattr(stack, which)()
        snap, model = self.hist[stack.index()]
        now = self.snap()
        if now != snap:
            raise Failure(f"{which} did not put back what was there:\n{snap}\n{now}")
        self.model = copy.deepcopy(model)

    def op_undo(self):
        self._undo_redo("undo")

    def op_redo(self):
        self._undo_redo("redo")

    def op_change(self):
        i = self.rng.randrange(len(SOUNDINGS))
        dz = self.rng.choice([0.02, -0.02, 0.5, -0.5])
        self.tops[i] = round(self.tops[i] + dz, 2)
        self.log.append(f"change sounding {SOUNDINGS[i]} by {dz} "
                        f"({'heights' if self.heights else 'while lost'})")
        if self.heights:
            self.source.points = self._points()
            self.refresh("a ground change")

    def op_lose(self):
        if not self.heights:
            return
        self.log.append("lose heights")
        self.heights = False
        self.source.points = []
        self.refresh("losing the heights")

    def op_regain(self):
        if self.heights:
            return
        if self.rng.random() < 0.5:
            i = self.rng.randrange(len(SOUNDINGS))
            self.tops[i] = round(self.tops[i] + 0.5, 2)
        self.log.append(f"regain heights {self.tops}")
        self.heights = True
        self.source.points = self._points()
        self.refresh("heights returning")

    def op_follow(self):
        self.log.append("Follow the New Ground Line")
        self.ctl.follow_ground()

    def op_keep(self):
        self.log.append("Keep Elevations")
        self.ctl.keep_elevations()

    def op_reference(self):
        rng = self.rng
        ref = None if rng.random() < 0.3 else (round(rng.uniform(0, 100), 2),
                                                round(rng.uniform(10, 60), 2))
        self.log.append(f"reference height {ref}")
        before, mark = self.snap(), self.mark()
        line0 = self._local_line()
        self.cleared = False
        self.dock.set_reference_height(*(ref or (None, None)))
        after = self.snap()
        if not self.pushed(mark) and not self.cleared:
            self.expect_unchanged(before, "a reference height that was no step")
            return
        line1 = self._local_line()
        dz = float(np.interp(50.0, *line1) - np.interp(50.0, *line0))
        if self.real():
            dz = 0.0
        marked = set(before[1][LOCAL_PIECE_IDS] or ())
        for name, (pid, verts) in before[0].items():
            new = after[0][name][1]
            want = [(s, z + dz) for s, z in verts] if pid in marked else verts
            if not np.allclose(np.asarray(new, float), np.asarray(want, float), atol=EXACT,
                               rtol=0):
                raise Failure(f"reference height moved {name} to {new}, not {want}")
        if after[1] != before[1]:
            raise Failure(f"reference height changed what is remembered: {after[1]}")
        if self.cleared:
            self.hist = [(after, copy.deepcopy(self.model))]
        else:
            self.record_push()

    def op_freeze(self):
        vb = self.ctl.versions
        vb.ask_name = lambda title: f"F{len(self.frozen)}"
        self.log.append("freeze")
        before = self.snap()
        vb.freeze()
        self.expect_unchanged(before, "freeze")
        new = [v for v in self.st.versions() if v.frozen and v.id not in self.frozen]
        [v] = new
        frozen = self.pieces(v.id)
        rec = self.st.frozen_grounds(v.id)
        names = {p.id: n for n, p in frozen.items()}
        marked = {names[i] for i in (rec.get(self.pid, {}).get("marked") or [])}
        live = set(before[1][LOCAL_PIECE_IDS] or ())
        if marked != {n for n, (pid, _v) in before[0].items() if pid in live}:
            raise Failure("the frozen version's marks are not the live ones")
        self.frozen[v.id] = ({n: [tuple(x) for x in p.vertices] for n, p in frozen.items()},
                             rec, copy.deepcopy(self.model))
        self.hist = [(self.snap(), copy.deepcopy(self.model))]

    def op_start(self):
        if not self.frozen:
            return
        vid = self.rng.choice(sorted(self.frozen))
        vb = self.ctl.versions
        self.log.append(f"start from {vid[:6]}")
        vb.refresh()
        vb.combo.setCurrentIndex(vb.combo.findData(vid))
        vb.ask_restore = lambda: "replace"
        shift = self._local_line()[1][0]        # the flat local line: its shift
        vb.start_from()
        pieces, rec, model = self.frozen[vid]
        snap = self.snap()
        kept = rec.get(self.pid) or {}
        fnames = {p.id: n for n, p in self.pieces(vid).items()}
        depth = {fnames[i] for i in kept.get("marked") or ()}
        dz = shift - (kept.get("shift") or 0.0)
        want = {n: [(s, z + dz) for s, z in v] if n in depth else v for n, v in pieces.items()}
        got = {n: v for n, (_i, v) in snap[0].items()}
        if set(got) != set(want) or any(not np.allclose(got[n], want[n], atol=EXACT, rtol=0)
                                        for n in got):
            raise Failure(f"Start from This Version brought back {got}, not {want}")
        names = {i: n for n, (i, _v) in snap[0].items()}
        want = rec.get(self.pid)
        state = snap[1]
        got = {"ground": state[INTERP_GROUND],
               "marked": sorted(names[i] for i in state[LOCAL_PIECE_IDS] or ()),
               "kept": bool(state[KEPT_LOCAL])}
        if want is not None:
            fnames = {p.id: n for n, p in self.pieces(vid).items()}
            want = {"ground": want["ground"], "kept": want["kept"],
                    "marked": sorted(fnames[i] for i in want["marked"])}
            if got != want:
                raise Failure(f"Start from This Version remembers {got}, frozen {want}")
        self.model = copy.deepcopy(model)
        self.hist = [(snap, copy.deepcopy(self.model))]
        self.refresh("the refresh after Start from This Version")   # as the panel's timer

    def op_reopen(self):
        from groundwork_geophysics.store.gpkg_store import ProjectStore
        self.log.append("save and reopen")
        before = self.snap()
        self.attach(ProjectStore.open(self.path))
        self.expect_unchanged(before, "reopening")
        self.hist = [(self.snap(), copy.deepcopy(self.model))]


def _shortened(log):
    return "\n".join(log[-25:])


@pytest.fixture
def quiet(monkeypatch):
    """The map's interpretation layers are not part of what is checked: not loaded."""
    from groundwork_geophysics.ui import interp_layers
    monkeypatch.setattr(interp_layers, "add_interp_layers", lambda *a, **k: None)
    monkeypatch.setattr(interp_layers, "reload_interp_layers", lambda *a, **k: None)


def test_random_sequences_never_move_a_pick_wrongly(tmp_path, make_dock, quiet):
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    seed_dock = ProjectStore.create(tmp_path / "start.gpkg", CRS)
    dock = make_dock(seed_dock)
    for seq in range(FIRST, FIRST + SEQUENCES):
        rng = random.Random(seq)
        policy = ("follow", "mixed")[seq % 2]
        world = World(dock, tmp_path / f"m{seq}.gpkg", rng, policy)
        for n in range(STEPS):
            try:
                world.step()
            except Exception as exc:
                raise AssertionError(f"sequence {seq} ({policy}), step {n}: {exc}\n"
                                     f"{_shortened(world.log)}") from exc
