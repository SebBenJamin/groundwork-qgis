"""A model-based hunt for the paths reviews keep finding, driven through the panel's own
controller, provider and store: seeded sequences of drawing (with and without heights),
editing, deleting, undo / redo, ground changes (3 cm and 50 cm, inside and beyond the
picks), heights lost and regained (unchanged or corrected), Follow the New Ground Line, Keep
Elevations, Reference Height…, Freeze, Start from This Version, save-and-reopen, a moved
profile line and a store error injected into a write. The ground comes from soundings, an
elevation model (DEM) or stations; some profiles have a local-height model (their surface
without heights); some stores start as older builds wrote them (the profile-wide flag, a
version frozen without a record).

The reference model does not read what the product remembers. It keeps its own remembered
ground line (exact, unrounded) and, per pick, its expected stored vertices and whether they
are elevations or depths below the local surface, and moves them by the rules of decision A
and its rulings: a save with nothing to decide takes the current ground only beyond the
stretch of the picks at elevations (R4); Follow re-hangs those from the remembered line onto
the current one; Keep confirms the current one (or, without heights, rests the question);
the settle hangs the depth picks onto the remembered line where picks at elevations hang on
it and onto the current ground elsewhere (M-1); Reference Height… moves depth picks only; a
moved line takes the picks and the remembered line along (I-1).

After every step: every stored pick is where the model says (exactly when nothing moved it;
within ``TOL`` when Follow or the settle re-hung it), its listing and the Keep flag are the
model's, the remembered line is the model's within ``TOL`` everywhere, the note says the
same as the model wherever the change is not within ``TOL`` of the 5 cm threshold, undo and
redo give the exact earlier state, frozen versions never change, and nothing raises. A store
error changes nothing; a failed undo or redo leaves no step on the stack.

Every sequence opens with a guided part (a drift, a note, heights lost and back, Follow, a
line move, a failed redo), then goes on at random. ``test_the_hunt_catches_known_faults``
shows the default run catching three faults brought back by monkeypatch.

``GW_GROUND_SEQUENCES`` sets the number of sequences (default 8 of 30 steps, under a minute
here); ``GW_GROUND_FIRST`` the first seed (a long hunt runs in parts)."""
import copy
import os
import random
import shutil
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from test_ground_changed import _sounding

from groundwork_geophysics.core.context import ContextItems
from groundwork_geophysics.section.topography import (INTERP_GROUND, KEPT_LOCAL,
                                                      LOCAL_PIECE_IDS, REAL_KINDS)

CRS = "EPSG:25832"
SEQUENCES = int(os.environ.get("GW_GROUND_SEQUENCES", "8"))
FIRST = int(os.environ.get("GW_GROUND_FIRST", "0"))
STEPS = int(os.environ.get("GW_GROUND_STEPS", "32"))
#: metres. The product keeps its remembered line to the centimetre and thinned within 1 cm
#: vertically (``topography.ground_record``); the model keeps the exact line. Comparing the
#: two lines, and a pick re-hung from either, can therefore differ by the thinning (1 cm) plus
#: the rounding of a value where two lines meet (0.5 cm). Nothing else is allowed to differ.
TOL = 0.015
NOTE_M = 0.05
SOUNDINGS = (20.0, 60.0, 90.0)
#: steps of the guided opening
OPENING = 21
KINDS = ("soundings", "dem", "stations", "soundings")
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "ert" / "f001_res.dat"


#: what the run reached (printed with GW_GROUND_STATS=1)
STATS = __import__("collections").Counter()


class Failure(AssertionError):
    pass


def _at(line, s):
    return np.interp(s, np.asarray(line[0], float), np.asarray(line[1], float))


def model_splice(ground, current, stretch):
    """R4 in the model, exact: the current line beyond ``stretch`` (meeting within 1 cm), the
    remembered one inside it."""
    cs, cz = (np.asarray(a, float) for a in current)
    if ground is None or stretch is None:
        return cs.copy(), cz.copy()
    gs, gz = (np.asarray(a, float) for a in ground)
    a, b = stretch
    lo, hi = a - 0.01, b + 0.01
    inner = [a] + [v for v in gs if a < v < b] + ([b] if b > a else [])
    s = [*cs[cs < lo], lo, *inner, hi, *cs[cs > hi]]
    z = [*cz[cs < lo], _at(current, lo), *_at(ground, inner), _at(current, hi), *cz[cs > hi]]
    return np.asarray(s, float), np.asarray(z, float)


def lines_differ(a, b, length):
    s = np.unique(np.concatenate([np.asarray(a[0], float), np.asarray(b[0], float),
                                  np.linspace(0.0, length, 201)]))
    return float(np.max(np.abs(_at(a, s) - _at(b, s))))


class Source:
    """The project's context for the profile: soundings or a DEM, at the line's distances."""

    def __init__(self):
        self.points, self.dem = [], None

    def __call__(self, profile):
        from groundwork_geophysics.core.context_settings import SoundingSetting
        return ContextItems(points=list(self.points), dem=self.dem,
                            sounding_views={0: SoundingSetting("pts", method="ves",
                                                               log_layer_id="tbl")})


class World:
    """One profile on its own store, the panel on it, the reference model beside it."""

    def __init__(self, dock, folder, seq, policy):
        from groundwork_geophysics.core.model import profile_from_polyline
        from groundwork_geophysics.store.gpkg_store import ProjectStore
        self.dock, self.rng, self.policy = dock, random.Random(seq), policy
        self.kind = KINDS[seq % len(KINDS)]
        self.local_model = seq % 4 == 3            # its surface without heights: a model top
        self.older = (None, None, "flag", "frozen")[(seq // 2) % 4]
        folder.mkdir()
        self.path = folder / "w.gpkg"
        st = ProjectStore.create(self.path, CRS)
        profile = profile_from_polyline("G", CRS, np.array([[0.0, 0.0], [100.0, 0.0]]))
        st.save_profile(profile)
        st.ensure_interpretation()
        self.pid, self.st = profile.id, st
        self.x0, self.x1 = 0.0, 100.0                # map x of the line's start and end
        self.tops = [213.0, 214.0, 212.5]
        self.heights = self.older is None           # older stores start without heights
        self.source = Source()
        self.station_set = None
        if self.local_model:
            self._add_local_model(folder)
        self.names = 0
        self.log = []
        self.commands = 0
        self.frozen = {}                            # version id -> (pieces, record, model)
        self.M = {"picks": {}, "G": None, "K": False}
        self._push_ground()
        if self.older is not None:
            self._older_store()
        self.attach(st)
        self.check()
        self.hist = [(self.snap(), copy.deepcopy(self.M))]

    # -- the ground the product sees ---------------------------------------------------------
    def _add_local_model(self, folder):
        from groundwork_geophysics.core.model import Dataset, file_fingerprint
        src = folder / "m.dat"
        shutil.copy(FIXTURE, src)
        mt, sha = file_fingerprint(str(src))
        self.st.save_dataset(Dataset("lm", self.pid, "", "ert_model", str(src), mt, sha,
                                     "r2_res_dat", {"z_kind": "local"}, {}, name="local"))

    @property
    def way(self):
        return 1.0 if self.x1 >= self.x0 else -1.0

    def s_of(self, x):
        """The chainage of map x on the line as it is now."""
        return (np.asarray(x, float) - self.x0) * self.way

    def _push_ground(self):
        s_top = self.s_of(SOUNDINGS)
        order = np.argsort(s_top)
        on = self.heights
        if self.kind == "soundings":
            self.source.points = sorted(
                [_sounding(float(s), z) for s, z in zip(s_top, self.tops)],
                key=lambda q: q.s) if on else []
        elif self.kind == "dem":
            # sloping 0.1 m/m beyond the outer soundings, so a shortened line cuts slope
            grid = np.linspace(0.0, self.length, 23)
            x = self.x0 + self.way * grid
            z = (np.interp(grid, s_top[order], np.asarray(self.tops)[order])
                 + 0.1 * np.clip(x - SOUNDINGS[-1], 0.0, None)
                 - 0.1 * np.clip(SOUNDINGS[0] - x, 0.0, None))
            self.source.dem = (grid, np.round(z, 2)) if on else None
        else:
            from groundwork_geophysics.core.model import attach_station_set
            xs = np.arange(0.0, 101.0, 10.0)        # map x along the first line
            z = np.round(np.interp(xs, SOUNDINGS, self.tops), 2) if on else np.full(
                len(xs), np.nan)
            xyz = np.column_stack([xs, np.zeros_like(xs), z])
            s = attach_station_set(self.st.profile(self.pid), "S", "ert", xyz)
            if self.station_set is not None:
                s.id = self.station_set
            self.station_set = s.id
            self.st.save_station_set(s)

    def _older_store(self):
        """As a build before this one left it: picks drawn in depth under the profile-wide
        flag, or a version frozen without a record."""
        from groundwork_geophysics.core.interpretation import InterpFeature, InterpPiece, new_id
        st = self.st
        v = st.current_version().id
        for i, (a, depth) in enumerate(((10.0, 4.0), (45.0, 6.0))):
            self.names += 1
            name = f"P{self.names}"
            f = InterpFeature(new_id(), v, type="clay", name=name)
            st.save_feature(f)
            pts = [(a, -depth), (a + 8.0, -depth)]
            st.save_piece(InterpPiece(new_id(), v, f.id, self.pid, "line", pts))
            self.M["picks"][name] = {"v": pts, "frame": "local"}
        if self.older == "flag":
            p = st.profile(self.pid)
            p.metadata["local_pieces"] = True
            st.save_profile(p)
        else:
            vid = st.freeze_current("older").id
            self.frozen[vid] = (self._frozen_pieces(vid), {}, None)    # None: no record
            p = st.profile(self.pid)
            p.metadata["local_pieces"] = True       # the flag the frozen pieces were drawn under
            st.save_profile(p)

    # -- the panel -------------------------------------------------------------------------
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
        ctl.notify = lambda text: self.log.append(f"  said: {text}")
        ctl.ask_ground = self._ask
        cls = type(ctl)
        ctl.follow_ground = lambda: self._command(cls.follow_ground.__get__(ctl), "follow")
        ctl.keep_elevations = lambda: self._command(cls.keep_elevations.__get__(ctl), "keep")
        self.cleared = False
        undo = ctl.undo
        from groundwork_geophysics.section.interp_undo import InterpUndo

        def clear():
            InterpUndo.clear(undo)
            self.cleared = True
        undo.clear = clear
        before = self.snap_raw()
        self.dock.open_profile(self.pid)
        self.after_refresh(before, opening=True)

    def _form(self, feature, _suggestions, _names):
        self.names += 1
        feature.name = f"P{self.names}"
        return feature

    def _ask(self, _change):
        answer = self.policy if self.policy != "mixed" else self.rng.choice(
            ["follow", "keep", "keep", None])
        self.log.append(f"  asked: {answer}")
        return answer

    # -- reading what is stored -------------------------------------------------------------
    def pieces(self, version=None):
        version = version or self.st.current_version().id
        names = {f.id: f.name for f in self.st.features(version)}
        return {names.get(p.feature_id, p.id): p for p in self.st.pieces(version, self.pid)}

    def _frozen_pieces(self, vid):
        return {n: [tuple(v) for v in p.vertices] for n, p in self.pieces(vid).items()}

    def snap_raw(self):
        meta = self.st.profile(self.pid).metadata
        return ({n: (p.id, [tuple(v) for v in p.vertices]) for n, p in self.pieces().items()},
                {k: copy.deepcopy(meta.get(k)) for k in
                 (INTERP_GROUND, "local_pieces", LOCAL_PIECE_IDS, KEPT_LOCAL)})

    def snap(self):
        return self.snap_raw()

    def surface(self):
        return self.prov.surface(self.pid)

    def real(self):
        s = self.surface()
        return s is not None and s.kind in REAL_KINDS

    def local_line(self):
        return self.prov._local_line(self.pid)

    @property
    def length(self):
        return abs(self.x1 - self.x0)

    # -- the model's rules --------------------------------------------------------------------
    def stretch(self, M=None):
        M = M or self.M
        s = [x for p in M["picks"].values() if p["frame"] == "elev" for x, _z in p["v"]]
        return (min(s), max(s)) if s else None

    def model_change(self):
        M = self.M
        if M["G"] is None:
            return None
        if not self.real() and M["K"]:
            return None
        st = self.stretch()
        if st is None:
            return None
        cur = self.surface().line
        s = np.concatenate([[st[0], st[1]], M["G"][0], np.asarray(cur[0], float)])
        s = s[(s >= st[0]) & (s <= st[1])]
        return float(np.max(np.abs(_at(cur, s) - _at(M["G"], s))))

    def follow_model(self):
        cur = self.surface().line
        G = self.M["G"]
        for p in self.M["picks"].values():
            if p["frame"] == "elev":
                p["v"] = [(s, float(_at(cur, s) - (_at(G, s) - z))) for s, z in p["v"]]
                p["moved"] = True
        if self.real():
            self.M["G"], self.M["K"] = (np.asarray(cur[0], float), np.asarray(cur[1], float)), \
                False
        else:
            for p in self.M["picks"].values():
                p["frame"] = "local"
            self.M["G"], self.M["K"] = None, False

    def keep_model(self):
        if self.real():
            cur = self.surface().line
            self.M["G"] = (np.asarray(cur[0], float), np.asarray(cur[1], float))
        else:
            self.M["K"] = True

    def settle_model(self, old_local):
        """The settle (and the silent first remembering) the product must do now."""
        M = self.M
        if not self.real():
            return False
        cur = self.surface().line
        local = [p for p in M["picks"].values() if p["frame"] == "local"]
        if not local and not M["K"]:
            if M["G"] is None and self.stretch() is not None:
                M["G"] = (np.asarray(cur[0], float), np.asarray(cur[1], float))
                return True
            return False
        M["G"] = model_splice(M["G"], cur, self.stretch())
        for p in local:
            p["v"] = [(s, float(_at(M["G"], s) - (_at(old_local, s) - z))) for s, z in p["v"]]
            p["frame"], p["moved"] = "elev", True
        M["K"] = False
        return True

    # -- comparing ----------------------------------------------------------------------------
    def check(self):
        with self.st.reading():
            self._check()

    def _check(self):
        for vid, (pieces, rec, _m) in self.frozen.items():
            if self._frozen_pieces(vid) != pieces or self.st.frozen_grounds(vid) != rec:
                raise Failure(f"frozen version {vid[:6]} changed")
        snap = self.snap()
        stored, meta = snap
        if meta.get("local_pieces"):
            return                                  # an older store not opened yet
        M = self.M
        if set(stored) != set(M["picks"]):
            raise Failure(f"stored picks {sorted(stored)}, the model {sorted(M['picks'])}")
        marked = set(meta[LOCAL_PIECE_IDS] or ())
        for name, (pid, verts) in stored.items():
            m = M["picks"][name]
            frame = "local" if pid in marked else "elev"
            if frame != m["frame"]:
                raise Failure(f"{name} stored as {frame}, the model says {m['frame']}")
            tol = TOL if m.pop("moved", False) else 1e-9
            if len(verts) != len(m["v"]) or any(
                    abs(a[0] - b[0]) > 1e-9 or abs(a[1] - b[1]) > tol
                    for a, b in zip(verts, m["v"])):
                raise Failure(f"{name} stored at {verts}, the model says {m['v']}")
            m["v"] = list(verts)                    # what was checked: the model goes on from it
        if bool(meta[KEPT_LOCAL]) != M["K"]:
            raise Failure(f"kept_local {meta[KEPT_LOCAL]}, the model {M['K']}")
        rec = meta[INTERP_GROUND]
        if (rec is None) != (M["G"] is None):
            raise Failure(f"remembered ground {rec is not None}, the model {M['G'] is not None}")
        if rec is not None:
            off = lines_differ((rec["s"], rec["z"]), M["G"], self.length)
            if off > TOL:
                raise Failure(f"the remembered ground is {off:.3f} m off the model's")
        change = self.model_change()
        said = self.prov.ground_change(self.pid)
        if change is None or abs(change - NOTE_M) > TOL:
            if (said is not None) != (change is not None and change > NOTE_M):
                raise Failure(f"the note says {said}, the model's change is {change}")

    # -- the undo history -----------------------------------------------------------------------
    def mark(self):
        return self.ctl.undo.stack.index(), self.commands

    def pushed(self, mark) -> bool:
        index, commands = mark
        return self.ctl.undo.stack.index() - index - (self.commands - commands) > 0

    def record_push(self):
        i = self.ctl.undo.stack.index()
        del self.hist[i:]
        self.hist.append((self.snap(), copy.deepcopy(self.M)))

    def reset_hist(self):
        self.hist = [(self.snap(), copy.deepcopy(self.M))]

    def _command(self, method, kind):
        n0 = self.ctl.undo.stack.index()
        result = method()
        if self.ctl.undo.stack.index() == n0:
            return result
        self.log.append(f"  -> {kind}")
        STATS[kind + (" (no heights)" if not self.real() else "")] += 1
        (self.follow_model if kind == "follow" else self.keep_model)()
        self.commands += 1
        self.check()
        self.record_push()
        return result

    # -- refreshing, as the panel does after a change ------------------------------------------
    def refresh(self):
        before = self.snap_raw()
        old_local = self.local_line()
        self.cleared = False
        self.prov.notify_changed()
        self.dock._refresh_now()
        self.after_refresh(before, old_local=old_local)

    def after_refresh(self, before, old_local=None, opening=False):
        settled = self.settle_model(old_local if old_local is not None else self.local_line())
        if settled:
            STATS["settle or first remembering"] += 1
        self.check()
        if settled or self.snap() != before:
            if not self.cleared and not opening:
                raise Failure("what is remembered changed outside a step, the undo steps kept")
            self.reset_hist()

    # -- the steps ---------------------------------------------------------------------------
    def step(self, op=None, **kw):
        if op is None:
            ops = [("draw", 6), ("edit", 2), ("delete", 1), ("undo", 3), ("redo", 2),
                   ("change", 4), ("lose", 2), ("regain", 2), ("follow", 2), ("keep", 1),
                   ("reference", 1), ("freeze", 1), ("start", 1), ("reopen", 1),
                   ("move", 1), ("fail", 1)]
            op = self.rng.choices([o for o, _w in ops], [w for _o, w in ops])[0]
        self.log.append(f"{op} {kw or ''}".rstrip())
        STATS["step " + op] += 1
        with self.st.reading():
            getattr(self, "op_" + op)(**kw)
        self.check()

    def op_draw(self, at=None):
        rng = self.rng
        a = round(float(self.s_of(at)) if at is not None else rng.uniform(2.0,
                                                                         self.length - 20.0), 2)
        s = [a, a + 10.0] if at is not None else sorted(
            {round(a + rng.uniform(1.0, 10.0), 2) for _ in range(rng.choice([1, 2]))} | {a})
        surface = self.surface()
        depth = round(rng.uniform(3.0, 9.0), 2)
        pts = [(x, round(float(_at(surface.line, x)) - depth, 2)) for x in s]
        local = surface.kind not in REAL_KINDS
        self.log[-1] += f" {pts} ({'local' if local else 'real'})"
        mark = self.mark()
        self.ctl._finished("line", pts)
        if not self.pushed(mark):
            return
        name = f"P{self.names}"
        self.M["picks"][name] = {"v": pts, "frame": "local" if local else "elev"}
        if not local:
            self.M["G"] = model_splice(self.M["G"], self.surface().line, self.stretch_without(
                name))
        self.check()
        self.record_push()

    def stretch_without(self, name):
        picks = {n: p for n, p in self.M["picks"].items() if n != name}
        return self.stretch({"picks": picks})

    def _pick(self):
        names = sorted(self.M["picks"])
        return None if not names else self.rng.choice(names)

    def op_edit(self):
        name = self._pick()
        if name is None:
            return
        piece = self.pieces()[name]
        new = replace(piece, vertices=[(s, round(z - 1.0, 2)) for s, z in piece.vertices])
        mark = self.mark()
        stretch = self.stretch()                    # the old piece counts
        self.ctl.replace_piece(piece, new)
        if not self.pushed(mark):
            return
        m = self.M["picks"][name]
        m["v"] = list(new.vertices)
        if m["frame"] == "elev":
            self.M["G"] = model_splice(self.M["G"], self.surface().line, stretch)
        self.check()
        self.record_push()

    def op_delete(self):
        name = self._pick()
        if name is None:
            return
        mark = self.mark()
        self.ctl.delete_piece(self.pieces()[name])
        if not self.pushed(mark):
            return
        self.M["picks"].pop(name)
        self.check()
        self.record_push()

    def _undo_redo(self, which):
        stack = self.ctl.undo.stack
        if not (stack.canUndo() if which == "undo" else stack.canRedo()):
            return
        getattr(stack, which)()
        snap, model = self.hist[stack.index()]
        if self.snap() != snap:
            raise Failure(f"{which} did not put back what was there")
        self.M = copy.deepcopy(model)

    def op_undo(self):
        self._undo_redo("undo")

    def op_redo(self):
        self._undo_redo("redo")

    def op_change(self, i=None, dz=None):
        i = self.rng.randrange(len(SOUNDINGS)) if i is None else i
        dz = self.rng.choice([0.03, -0.03, 0.5, -0.5]) if dz is None else dz
        self.tops[i] = round(self.tops[i] + dz, 2)
        self.log[-1] += f" sounding {SOUNDINGS[i]} by {dz}"
        if self.heights:
            self._push_ground()
            self.refresh()

    def op_lose(self):
        if not self.heights:
            return
        self.heights = False
        self._push_ground()
        self.refresh()

    def op_regain(self, corrected=None, i=None):
        if self.heights:
            return
        if corrected if corrected is not None else self.rng.random() < 0.5:
            i = self.rng.randrange(len(SOUNDINGS)) if i is None else i
            self.tops[i] = round(self.tops[i] + 0.5, 2)
        self.heights = True
        self._push_ground()
        self.refresh()

    def op_follow(self):
        self.ctl.follow_ground()

    def op_keep(self):
        self.ctl.keep_elevations()

    def op_reference(self):
        rng = self.rng
        ref = None if rng.random() < 0.3 else (round(rng.uniform(0, 100), 2),
                                                round(rng.uniform(10, 60), 2))
        mark = self.mark()
        line0, real = self.local_line(), self.real()
        self.dock.set_reference_height(*(ref or (None, None)))
        if not self.pushed(mark):
            return
        if not real:
            dz = float(_at(self.local_line(), 50.0) - _at(line0, 50.0))
            for p in self.M["picks"].values():
                if p["frame"] == "local":
                    p["v"] = [(s, z + dz) for s, z in p["v"]]
                    p["moved"] = True
        self.check()
        self.record_push()

    def op_freeze(self):
        vb = self.ctl.versions
        vb.ask_name = lambda title: f"F{len(self.frozen)}"
        known = set(self.frozen)
        vb.freeze()
        new = [v for v in self.st.versions() if v.frozen and v.id not in known]
        if not new:
            return
        [v] = new
        model = copy.deepcopy(self.M)
        model["shift"] = self.prov._local_shift(self.pid)
        self.frozen[v.id] = (self._frozen_pieces(v.id), self.st.frozen_grounds(v.id), model)
        self.reset_hist()

    def op_start(self):
        if not self.frozen:
            return
        vid = self.rng.choice(sorted(self.frozen))
        pieces, _rec, model = self.frozen[vid]
        vb = self.ctl.versions
        vb.refresh()
        vb.combo.setCurrentIndex(vb.combo.findData(vid))
        vb.ask_restore = lambda: "replace"
        before_local, real = self.local_line(), self.real()
        shift_now = self.prov._local_shift(self.pid)
        vb.start_from()
        if model is None:                           # frozen before this build: R2 + M-2
            G = self.M["G"]
            M = {"picks": {}, "G": G, "K": False}
            for n, v in pieces.items():
                depth = (G is None and not real
                         and all(z <= _at(before_local, s) + 0.01 for s, z in v))
                M["picks"][n] = {"v": list(v), "frame": "local" if depth else "elev"}
        else:
            M = copy.deepcopy(model)
            dz = shift_now - M.pop("shift")
            for p in M["picks"].values():
                if p["frame"] == "local":
                    p["v"] = [(s, z + dz) for s, z in p["v"]]
                    p["moved"] = True
        self.M = M
        self.check()
        self.reset_hist()
        self.refresh()                              # as the panel's timer does

    def op_reopen(self):
        from groundwork_geophysics.store.gpkg_store import ProjectStore
        before = self.snap()
        self.attach(ProjectStore.open(self.path))
        if self.snap() != before:
            raise Failure("reopening changed what is stored")
        self.reset_hist()

    def op_move(self, how=None):
        """Move the line: extend or shorten it at either end, or reverse it. A shortening
        never cuts a pick or a sounding off (the user confirms that in the dialog)."""
        if self.local_model:
            return                                  # the model file does not move with it
        hows = ["extend-start", "extend-end", "reverse"]
        if self.kind != "stations":                 # stations off a shorter line: refused
            hows += ["shorten-start", "shorten-end"]
        how = how or self.rng.choice(hows)
        w, (x0, x1) = self.way, (self.x0, self.x1)
        if how == "extend-start":
            x0 -= 10.0 * w
        elif how == "extend-end":
            x1 += 10.0 * w
        elif how == "reverse":
            x0, x1 = x1, x0
        else:
            cut = 5.0
            keep = [x for p in self.M["picks"].values() for x, _z in p["v"]] + list(
                self.s_of(SOUNDINGS))
            if how == "shorten-start" and min(keep) > cut + 0.5:
                x0 += cut * w
            elif how == "shorten-end" and max(keep) < self.length - cut - 0.5:
                x1 -= cut * w
            else:
                return
        self.log[-1] += f" {how}"
        old_x0, old_w = self.x0, w
        self.st.move_profile_line(self.pid, np.array([[x0, 0.0], [x1, 0.0]]))
        self.ctl.undo.clear()                       # as the properties dialog does
        self.x0, self.x1 = x0, x1

        def moved(s_old):
            return (old_x0 + old_w * np.asarray(s_old, float) - self.x0) * self.way
        for p in self.M["picks"].values():
            p["v"] = [(float(moved(s)), z) for s, z in p["v"]]
        if self.M["G"] is not None:                 # cut at the new ends, not squeezed
            gs, gz = self.M["G"]
            ns = moved(gs)
            inside = (ns > 0.0) & (ns < self.length)
            back = (np.array([0.0, self.length]) * self.way + self.x0 - old_x0) * old_w
            ends = np.interp(back, gs, gz)
            s_new = np.r_[0.0, ns[inside], self.length]
            z_new = np.r_[ends[0], gz[inside], ends[1]]
            order = np.argsort(s_new, kind="stable")
            self.M["G"] = (s_new[order], z_new[order])
        self._push_ground()
        self.refresh()
        self.reset_hist()

    def op_fail(self, which=None):
        """A store error inside one step: nothing changes, and a failed undo or redo leaves
        no step behind."""
        from qgis.PyQt.QtWidgets import QApplication
        which = which or self.rng.choice(["draw", "edit", "delete", "undo", "redo", "follow",
                                          "keep", "reference", "freeze"])
        stack = self.ctl.undo.stack
        could = stack.canUndo() if which == "undo" else stack.canRedo() if which == "redo" \
            else None
        before, model = self.snap(), copy.deepcopy(self.M)
        names = self.names

        def broken(*_a, **_k):
            raise RuntimeError("attempt to write a readonly database")
        self.st._tx = broken
        try:
            if which in ("undo", "redo"):
                if could:
                    getattr(stack, which)()
            else:
                mark = self.mark()
                getattr(self, "op_" + which)()
                if self.pushed(mark):
                    raise Failure(f"a {which} that could not be written left a step")
        except Failure:
            raise
        finally:
            del self.st._tx
        QApplication.processEvents()
        self.names = max(self.names, names)
        if self.snap() != before:
            raise Failure(f"a {which} that could not be written changed what is stored")
        self.M = model
        if which in ("undo", "redo") and could:
            if stack.count() or stack.canRedo() or stack.canUndo():
                raise Failure(f"a failed {which} left {stack.count()} steps on the stack")
            self.reset_hist()

    # -- the guided opening --------------------------------------------------------------------
    def opening(self):
        """Reaches what random steps reach rarely: a drift below the note, a note and its
        question, heights lost and back (the settle), Follow, a line move, a failed redo."""
        self.step("draw", at=15.0)                  # over the first sounding
        self.step("change", i=0, dz=0.03)           # inside it, below the note
        self.step("draw", at=40.0)                  # nothing to decide: no drift
        self.step("change", i=0, dz=0.03)           # 6 cm now: the note
        self.step("draw", at=70.0)                  # the question
        self.step("lose")
        self.step("draw", at=30.0)                  # in depth
        self.step("regain", corrected=True)         # the settle
        self.step("follow")
        self.step("lose")
        self.step("keep")                           # the picks at elevations keep theirs
        self.step("draw", at=82.0)                  # in depth, beyond the picks at elevations
        self.step("regain", corrected=True, i=2)    # corrected there: settles onto it (M-1)
        self.step("follow")
        self.step("move", how="shorten-end")        # a DEM's slope cut (I-1, round 5)
        self.step("move", how="extend-start")       # on sloping ground
        self.step("draw", at=50.0)
        self.step("draw", at=80.0)
        self.step("undo")
        self.step("undo")
        self.step("fail", which="redo")             # a step stays behind it to redo


@pytest.fixture
def quiet(monkeypatch):
    """The map's interpretation layers are not part of what is checked: not loaded."""
    from groundwork_geophysics.ui import interp_layers
    monkeypatch.setattr(interp_layers, "add_interp_layers", lambda *a, **k: None)
    monkeypatch.setattr(interp_layers, "reload_interp_layers", lambda *a, **k: None)


def _run(dock, tmp_path, seeds, steps):
    for seq in seeds:
        policy = ("follow", "mixed")[seq % 2]
        world = None
        try:
            world = World(dock, tmp_path / f"m{seq}", seq, policy)
            world.opening()
            for _n in range(steps - OPENING):
                world.step()
        except Exception as exc:
            log = "\n".join((world.log if world is not None else [])[-30:])
            raise Failure(f"sequence {seq} ({policy}, "
                          f"{getattr(world, 'kind', '?')}, older={getattr(world, 'older', '?')}"
                          f", local model={getattr(world, 'local_model', '?')}): {exc}\n{log}"
                          ) from exc


def test_random_sequences_never_move_a_pick_wrongly(tmp_path, make_dock, quiet):
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    dock = make_dock(ProjectStore.create(tmp_path / "start.gpkg", CRS))
    STATS.clear()
    _run(dock, tmp_path, range(FIRST, FIRST + SEQUENCES), STEPS)
    if os.environ.get("GW_GROUND_STATS"):
        print("; ".join(f"{k}: {v}" for k, v in sorted(STATS.items())))


# -- the hunt can fail: faults brought back -------------------------------------------------
def _drift(monkeypatch):
    """Round 2: every save remembers the whole current line (no R4)."""
    from groundwork_geophysics.section import data, topography
    whole = lambda record, line, stretch: topography.ground_record(line)  # noqa: E731
    monkeypatch.setattr(topography, "agreed_ground", whole)
    monkeypatch.setattr(data, "agreed_ground", whole)


def _redo_keeps_the_stack(monkeypatch):
    """Round 3: a failed redo marks the stack broken but nothing stops the next step."""
    from groundwork_geophysics.section import interp_undo

    def redo(self):
        first, self._done = not self._done, True
        if self._apply(self.after, self.before) is False:
            self.setObsolete(True)
            if not first:
                self._owner.broken = True

    def undo(self):
        if self._apply(self.before, self.after) is False:
            self.setObsolete(True)
            self._owner.broken = True
    monkeypatch.setattr(interp_undo._Command, "redo", redo)
    monkeypatch.setattr(interp_undo._Command, "undo", undo)


def _unremapped_ground(monkeypatch):
    """Round 3: a moved line leaves the remembered ground at the old distances."""
    from groundwork_geophysics.store import gpkg_store
    monkeypatch.setattr(gpkg_store, "_remapped_ground", lambda record, old, new: record)


def _settle_onto_the_whole_remembered_line(monkeypatch):
    """Round 3: a depth pick settles onto the remembered line even where no pick at
    elevations hangs on it (no M-1)."""
    from groundwork_geophysics.section import data, topography

    def whole(record, line, stretch):
        return record if record is not None else topography.ground_record(line)
    monkeypatch.setattr(data, "agreed_ground", whole)


def _squeezed_ground(monkeypatch):
    """Round 4: a shortened line clamps the remembered points past its new end onto it, with
    their own heights."""
    from groundwork_geophysics.core.chainage import remap
    from groundwork_geophysics.store import gpkg_store

    def squeezed(record, old, new):
        s = np.round(remap(old, new, np.asarray(record["s"], dtype=float)), 2)
        z = np.asarray(record["z"], dtype=float)
        order = np.argsort(s, kind="stable")
        s, z = s[order], z[order]
        keep = np.r_[True, np.diff(s) > 0]
        return {"s": [float(v) for v in s[keep]], "z": [float(v) for v in z[keep]]}
    monkeypatch.setattr(gpkg_store, "_remapped_ground", squeezed)


@pytest.mark.parametrize("fault", [_drift, _redo_keeps_the_stack, _unremapped_ground,
                                   _settle_onto_the_whole_remembered_line, _squeezed_ground],
                         ids=["drift", "redo-keeps-the-stack", "unremapped-ground",
                              "settle-onto-the-whole-line", "squeezed-ground"])
def test_the_hunt_catches_known_faults(tmp_path, make_dock, quiet, monkeypatch, fault):
    from groundwork_geophysics.store.gpkg_store import ProjectStore
    dock = make_dock(ProjectStore.create(tmp_path / "start.gpkg", CRS))
    fault(monkeypatch)
    with pytest.raises(Failure) as caught:
        _run(dock, tmp_path, [FIRST, FIRST + 1], OPENING)   # the openings on soundings, DEM
    print(str(caught.value).splitlines()[0])
