"""Interpretation tables of the workbench GeoPackage (mixed into ``ProjectStore``).

Tables are created on first use (``ensure_interpretation``), so stores written before M3 keep
opening (no schema bump). ``interp_versions`` holds exactly one unfrozen "Current" version;
frozen versions are read-only copies. ``interp_features`` may carry fields the user added in
QGIS; they are read into ``InterpFeature.extra`` and carried through copies and derived layers.
The derived tables (3D pieces, footprints) are rebuilt from the pieces, never edited.
``interp_pieces.channel_dataset`` (the channel of an array radar a piece was drawn on) came
later: a store without the column reads every piece as belonging to no channel, and gets the
column, empty, when the interpretation is next drawn on (``ensure_interpretation``).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import numpy as np
from osgeo import ogr

from ..core.interpretation import (InterpFeature, InterpPiece, InterpVersion, channel_of,
                                   footprint, new_id, normalise, place_of, to_3d)

_S, _I = ogr.OFTString, ogr.OFTInteger
VERSION_FIELDS = [("id", _S), ("name", _S), ("frozen", _I), ("created", _S), ("note", _S)]
FEATURE_FIELDS = [("id", _S), ("version_id", _S), ("type", _S), ("name", _S),
                  ("confidence", _S), ("note", _S), ("author", _S), ("created", _S),
                  ("modified", _S)]
PIECE_FIELDS = [("id", _S), ("version_id", _S), ("feature_id", _S), ("profile_id", _S),
                ("kind", _S), ("axis", _S), ("vertices", _S), ("based_on_dataset", _S),
                ("based_on_version", _S), ("created", _S), ("modified", _S)]
#: columns of ``interp_pieces`` that a store made earlier may lack (read as "" then)
PIECE_LATER = [("channel_dataset", _S)]
DERIVED = {"interp_lines_3d": ogr.wkbLineString25D, "interp_polygons_3d": ogr.wkbPolygon25D,
           "interp_points_3d": ogr.wkbPoint25D, "interp_footprints": ogr.wkbLineString}
DERIVED_KEYS = [("piece_id", _S), ("feature_id", _S), ("profile_id", _S), ("version_id", _S)]
#: the column of the map and 3D layers that names the channel of an array radar a piece was
#: drawn on ("Channel 4, LA040034"; empty without one). Added to a store's layers the first
#: time a piece has a channel: a store made before, or without array radar, is not changed
CHANNEL_COLUMN = "channel"
#: ``interp_grounds``: per frozen version and profile it has pieces on, the remembered ground
#: (JSON record or empty), the ids of its pieces drawn without heights (JSON), a Keep made
#: while the profile had no heights and the shift of the local surface those pieces hang
#: below (the reference height then; NULL without such pieces)
GROUND_FIELDS = [("version_id", _S), ("profile_id", _S), ("ground", _S), ("marked", _S),
                 ("kept", _I), ("shift", ogr.OFTReal)]
_BASE = {n for n, _ in FEATURE_FIELDS}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _q(v: str) -> str:
    return "'" + str(v).replace("'", "''") + "'"


def _among(ids, feature_ids, id_column: str = "id") -> str | None:
    """A filter for the rows whose ``id_column`` is among ``ids`` or whose ``feature_id``
    is among ``feature_ids``; None when both are empty."""
    parts = [f"{column} IN ({', '.join(_q(i) for i in sorted(set(values)))})"
             for column, values in ((id_column, ids), ("feature_id", feature_ids)) if values]
    return " OR ".join(parts) if parts else None


class InterpStoreMixin:
    # -- schema ------------------------------------------------------------------------------
    def has_interpretation(self) -> bool:
        return self._kept(("has_interpretation",), self._read_has_interpretation)

    def _read_has_interpretation(self) -> bool:
        with self._ds() as ds:
            return ds.GetLayerByName("interp_versions") is not None

    def ensure_interpretation(self) -> None:
        from .gpkg_store import _make_layer, _srs
        with self._ds(write=True) as ds:
            if ds.GetLayerByName("interp_versions") is None:
                v = _make_layer(ds, "interp_versions", VERSION_FIELDS)
                f = ogr.Feature(v.GetLayerDefn())
                f["id"], f["name"], f["frozen"], f["created"] = new_id(), "Current", 0, now()
                v.CreateFeature(f)
            for name, fields in (("interp_features", FEATURE_FIELDS),
                                 ("interp_pieces", PIECE_FIELDS)):
                if ds.GetLayerByName(name) is None:
                    _make_layer(ds, name, fields)
            pieces = ds.GetLayerByName("interp_pieces")
            for name, kind in PIECE_LATER:      # a new, empty column: no row is touched
                if pieces.GetLayerDefn().GetFieldIndex(name) < 0:
                    pieces.CreateField(ogr.FieldDefn(name, kind))
            srs = _srs(self.crs_authid)
            for name, geom in DERIVED.items():
                if ds.GetLayerByName(name) is None:
                    _make_layer(ds, name, DERIVED_KEYS + FEATURE_FIELDS[2:], geom, srs)

    # -- versions ----------------------------------------------------------------------------
    def versions(self) -> list[InterpVersion]:
        return self._kept(("versions",), self._read_versions)

    def _read_versions(self) -> list[InterpVersion]:
        with self._ds() as ds:
            out = [InterpVersion(f["id"], f["name"] or "", bool(f["frozen"]), f["created"] or "",
                                 f["note"] or "") for f in ds.GetLayerByName("interp_versions")]
        return sorted(out, key=lambda v: (v.frozen, v.created))

    def current_version(self) -> InterpVersion:
        return next(v for v in self.versions() if not v.frozen)

    def _writable(self, version_id: str) -> None:
        v = next((x for x in self.versions() if x.id == version_id), None)
        if v is None or v.frozen:
            raise PermissionError(f"interpretation version {version_id} is frozen or unknown")

    # -- features ----------------------------------------------------------------------------
    @staticmethod
    def _feature_from(f) -> InterpFeature:
        defn = f.GetDefnRef()
        names = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
        base = {n: (f[n] if f[n] is not None else "") for n in names if n in _BASE}
        extra = {n: f[n] for n in names if n not in _BASE}
        return InterpFeature(**base, extra=extra)

    def features(self, version_id: str) -> list[InterpFeature]:
        with self._ds() as ds:
            return [self._feature_from(f) for f in
                    self._select(ds.GetLayerByName("interp_features"),
                                 f"version_id = {_q(version_id)}")]

    def _write_feature(self, lyr, feat: InterpFeature) -> None:
        self._delete_where(lyr, f"id = {_q(feat.id)}")
        f = ogr.Feature(lyr.GetLayerDefn())
        for n, _ in FEATURE_FIELDS:
            f[n] = getattr(feat, n) or ""
        defn = lyr.GetLayerDefn()
        for k, v in feat.extra.items():
            if defn.GetFieldIndex(k) >= 0 and v is not None:
                f[k] = v
        lyr.CreateFeature(f)

    def save_feature(self, feat: InterpFeature) -> None:
        self._writable(feat.version_id)
        feat.created = feat.created or now()
        feat.modified = now()
        with self._tx() as ds:
            self._write_feature(ds.GetLayerByName("interp_features"), feat)

    def delete_feature(self, feature_id: str) -> None:
        with self._tx() as ds:
            fl = ds.GetLayerByName("interp_features")
            rows = self._select(fl, f"id = {_q(feature_id)}")
            if not rows:
                return
            self._writable(rows[0]["version_id"])
            self._delete_where(fl, f"id = {_q(feature_id)}")
            self._delete_where(ds.GetLayerByName("interp_pieces"),
                               f"feature_id = {_q(feature_id)}")

    # -- pieces ------------------------------------------------------------------------------
    @staticmethod
    def _piece_from(f) -> InterpPiece:
        kw = {n: (f[n] or "") for n, _ in PIECE_FIELDS if n != "vertices"}
        defn = f.GetDefnRef()
        for n, _ in PIECE_LATER:
            kw[n] = (f[n] or "") if defn.GetFieldIndex(n) >= 0 else ""
        return InterpPiece(**kw, vertices=[tuple(v) for v in json.loads(f["vertices"] or "[]")])

    def pieces(self, version_id: str, profile_id: str | None = None) -> list[InterpPiece]:
        where = f"version_id = {_q(version_id)}"
        if profile_id is not None:
            where += f" AND profile_id = {_q(profile_id)}"
        with self._ds() as ds:
            return [self._piece_from(f) for f in
                    self._select(ds.GetLayerByName("interp_pieces"), where)]

    def pieces_on(self, version_id: str, profile_ids) -> list[InterpPiece]:
        """The pieces of ``version_id`` on any of ``profile_ids``, in one question."""
        if not profile_ids:
            return []
        where = (f"version_id = {_q(version_id)} AND profile_id IN "
                 f"({', '.join(_q(i) for i in sorted(set(profile_ids)))})")
        with self._ds() as ds:
            return [self._piece_from(f) for f in
                    self._select(ds.GetLayerByName("interp_pieces"), where)]

    def pieces_of(self, version_id: str, piece_ids=(), feature_ids=()) -> list[InterpPiece]:
        """The pieces of ``version_id`` with an id in ``piece_ids`` or of a feature in
        ``feature_ids``, asked of the store as such (not every piece read and sorted out)."""
        where = _among(piece_ids, feature_ids)
        if where is None:
            return []
        with self._ds() as ds:
            return [self._piece_from(f) for f in self._select(
                ds.GetLayerByName("interp_pieces"),
                f"version_id = {_q(version_id)} AND ({where})")]

    def _write_piece(self, lyr, p: InterpPiece) -> None:
        self._delete_where(lyr, f"id = {_q(p.id)}")
        defn = lyr.GetLayerDefn()
        for n, kind in PIECE_LATER:             # a store made before the column: it is added
            if defn.GetFieldIndex(n) < 0 and getattr(p, n):     # (empty, no row touched)
                lyr.CreateField(ogr.FieldDefn(n, kind))         # when a piece needs it
        defn = lyr.GetLayerDefn()
        f = ogr.Feature(defn)
        for n, _ in PIECE_FIELDS:
            f[n] = (json.dumps([[float(s), float(z)] for s, z in p.vertices])
                    if n == "vertices" else (getattr(p, n) or ""))
        for n, _ in PIECE_LATER:
            if defn.GetFieldIndex(n) >= 0:
                f[n] = getattr(p, n) or ""
        lyr.CreateFeature(f)

    def save_piece(self, piece: InterpPiece) -> InterpPiece:
        self._writable(piece.version_id)
        p = normalise(piece)
        p.created = p.created or now()
        p.modified = now()
        with self._tx() as ds:
            self._write_piece(ds.GetLayerByName("interp_pieces"), p)
        piece.vertices = p.vertices
        return p

    def save_pieces(self, pieces: list, profile=None) -> None:
        """Save ``pieces`` (of writable versions) and, when given, ``profile`` in ONE
        transaction: a failure leaves all of them as they were."""
        for piece in pieces:
            self._writable(piece.version_id)
        stamp = now()
        with self._tx() as ds:
            pl = ds.GetLayerByName("interp_pieces")
            for piece in pieces:
                p = normalise(piece)
                p.created = p.created or stamp
                p.modified = stamp
                self._write_piece(pl, p)
            if profile is not None:
                self._write_profile(ds, profile)

    def write_interp(self, features=(), pieces=(), deleted=(), profile=None,
                     derived=None) -> None:
        """One undo step's rows in ONE transaction: delete the pieces ``deleted`` (ids; a
        feature left without pieces goes with its last one), save ``features`` and
        ``pieces`` (of writable versions) and, when given, ``profile``. ``derived``
        (chainage by profile id, channel places), when given: the map and 3D rows of these
        pieces and of every piece of these features are written anew in the same
        transaction (``update_derived``), so they never lag behind the pieces. A failure
        leaves all of them as they were."""
        for row in (*features, *pieces):
            self._writable(row.version_id)
        stamp = now()
        with self._tx() as ds:
            fl, pl = ds.GetLayerByName("interp_features"), ds.GetLayerByName("interp_pieces")
            for piece_id in deleted:
                rows = self._select(pl, f"id = {_q(piece_id)}")
                if not rows:
                    continue
                self._writable(rows[0]["version_id"])
                fid = rows[0]["feature_id"]
                self._delete_where(pl, f"id = {_q(piece_id)}")
                if not self._select(pl, f"feature_id = {_q(fid)}"):
                    self._delete_where(fl, f"id = {_q(fid)}")
            for feat in features:
                feat.created = feat.created or stamp
                feat.modified = stamp
                self._write_feature(fl, feat)
            for piece in pieces:
                p = normalise(piece)
                p.created = p.created or stamp
                p.modified = stamp
                self._write_piece(pl, p)
                piece.vertices = p.vertices
            if profile is not None:
                self._write_profile(ds, profile)
            if derived is not None:
                chainages, places = derived
                self._derive(ds, {p.id for p in pieces} | set(deleted),
                             {f.id for f in features}, chainages, places)

    def delete_piece(self, piece_id: str) -> None:
        with self._tx() as ds:
            pl = ds.GetLayerByName("interp_pieces")
            rows = self._select(pl, f"id = {_q(piece_id)}")
            if not rows:
                return
            self._writable(rows[0]["version_id"])
            fid = rows[0]["feature_id"]
            self._delete_where(pl, f"id = {_q(piece_id)}")
            if not self._select(pl, f"feature_id = {_q(fid)}"):
                self._delete_where(ds.GetLayerByName("interp_features"), f"id = {_q(fid)}")

    def shift_pieces(self, version_id: str, profile_id: str, dz: float, *,
                     profile=None, ids=None) -> int:
        """Move every piece of ``version_id`` on ``profile_id`` (only those with an id in
        ``ids`` when given) up by ``dz`` metres (a reference-height change); returns how
        many. ``profile`` (a ``Profile``), when given, is saved in the same transaction. The
        caller rebuilds the derived layers."""
        return self._rewrite_pieces(version_id, profile_id, lambda s, z: z + dz, profile, ids)

    def rehang_pieces(self, version_id: str, profile_id: str, old: tuple, new: tuple, *,
                      profile=None, ids=None) -> int:
        """Hang the pieces of ``version_id`` on ``profile_id`` (only those with an id in
        ``ids`` when given) from surface ``new`` instead of ``old`` (each ``(s, z)`` arrays,
        s ascending), keeping every vertex's depth below the surface:
        ``z_new = new(s) - (old(s) - z)``; returns how many. ``profile`` as in
        ``shift_pieces``. The caller rebuilds the derived layers."""
        (os_, oz), (ns, nz) = ((np.asarray(a, float) for a in line) for line in (old, new))
        return self._rewrite_pieces(
            version_id, profile_id,
            lambda s, z: float(np.interp(s, ns, nz)) - (float(np.interp(s, os_, oz)) - z),
            profile, ids)

    def _rewrite_pieces(self, version_id: str, profile_id: str, new_z, profile,
                        ids=None) -> int:
        """Every vertex (s, z) of the profile's pieces in ``version_id`` (those in ``ids``
        when given) becomes (s, ``new_z(s, z)``); one transaction, with ``profile`` saved in
        it when given."""
        self._writable(version_id)
        with self._tx() as ds:
            pl = ds.GetLayerByName("interp_pieces")
            pieces = [self._piece_from(f) for f in self._select(
                pl, f"version_id = {_q(version_id)} AND profile_id = {_q(profile_id)}")]
            if ids is not None:
                pieces = [p for p in pieces if p.id in ids]
            for p in pieces:
                p.vertices = [(float(s), float(new_z(float(s), float(z))))
                              for s, z in p.vertices]
                self._write_piece(pl, p)
            if profile is not None:
                self._write_profile(ds, profile)
        return len(pieces)

    # -- copying versions --------------------------------------------------------------------
    def _copy_into(self, ds, src_id: str, dst_id: str) -> dict:
        """Copy every feature and piece of ``src_id`` into ``dst_id`` (new ids); returns
        piece id -> (its copy's id, profile id)."""
        fl, pl = ds.GetLayerByName("interp_features"), ds.GetLayerByName("interp_pieces")
        ids, copies = {}, {}
        for row in self._select(fl, f"version_id = {_q(src_id)}"):
            feat = self._feature_from(row)
            ids[feat.id] = new_id()
            feat.id, feat.version_id = ids[feat.id], dst_id
            self._write_feature(fl, feat)
        for row in self._select(pl, f"version_id = {_q(src_id)}"):
            p = self._piece_from(row)
            old = p.id
            p.id, p.version_id, p.feature_id = new_id(), dst_id, ids.get(p.feature_id, "")
            copies[old] = (p.id, p.profile_id)
            self._write_piece(pl, p)
        return copies

    def freeze_current(self, name: str, note: str = "", grounds: dict | None = None
                       ) -> InterpVersion:
        """Copy the current version into a new frozen one. ``grounds`` (profile id ->
        {"ground": record or None, "marked": piece ids, "kept": bool, "shift": the local
        surface's shift those pieces were drawn below, or None}), when given, is kept
        with the frozen version for each profile it has pieces on (``frozen_grounds``), the
        marked ids those of the copies; all in one transaction."""
        cur = self.current_version()
        v = InterpVersion(new_id(), name, True, now(), note)
        if grounds is not None:
            self._ensure_grounds()
        with self._tx() as ds:
            vl = ds.GetLayerByName("interp_versions")
            f = ogr.Feature(vl.GetLayerDefn())
            f["id"], f["name"], f["frozen"], f["created"], f["note"] = (v.id, v.name, 1,
                                                                      v.created, v.note)
            vl.CreateFeature(f)
            copies = self._copy_into(ds, cur.id, v.id)
            if grounds is not None:
                self._write_grounds(ds, v.id, grounds, copies)
        return v

    def restore_from(self, version_id: str, grounds=None, kept: dict | None = None) -> None:
        """Replace the current version's features and pieces by copies of the frozen
        ``version_id``. ``grounds(records, copies)``, when given, returns the profiles to
        save in the same transaction and {copy id: dz} of copies to move up by dz there:
        ``records`` is profile id -> the state kept with the frozen version (``kept``, else
        ``frozen_grounds``; marked ids mapped onto the new copies), ``copies`` profile id ->
        {frozen piece id: its new copy's id}."""
        cur = self.current_version()
        source = next((v for v in self.versions() if v.id == version_id), None)
        if source is None or not source.frozen:
            raise ValueError(f"can only start from a frozen version, not {version_id!r}")
        if grounds is not None and kept is None:
            kept = self.frozen_grounds(version_id)
        with self._tx() as ds:
            for name in ("interp_features", "interp_pieces"):
                self._delete_where(ds.GetLayerByName(name), f"version_id = {_q(cur.id)}")
            copies = self._copy_into(ds, version_id, cur.id)
            if grounds is None:
                return
            per_profile = {}
            for old, (new, pid) in copies.items():
                per_profile.setdefault(pid, {})[old] = new
            mapped = {pid: dict(rec, marked=sorted(copies[i][0] for i in rec["marked"]
                                                   if i in copies))
                      for pid, rec in kept.items()}
            profiles, moves = grounds(mapped, per_profile)
            pl = ds.GetLayerByName("interp_pieces")
            for piece_id, dz in moves.items():
                for row in self._select(pl, f"id = {_q(piece_id)}"):
                    p = self._piece_from(row)
                    p.vertices = [(float(s), float(z) + dz) for s, z in p.vertices]
                    self._write_piece(pl, p)
            for profile in profiles:
                self._write_profile(ds, profile)

    # -- the ground a frozen version's pieces hang on ----------------------------------------
    def _ensure_grounds(self) -> None:
        """The ``interp_grounds`` table, made on first use (as the other interpretation
        tables: a store without it opens as before)."""
        from .gpkg_store import _make_layer
        with self._ds(write=True) as ds:
            if ds.GetLayerByName("interp_grounds") is None:
                _make_layer(ds, "interp_grounds", GROUND_FIELDS)

    def _write_grounds(self, ds, version_id: str, grounds: dict, copies: dict) -> None:
        """One ``interp_grounds`` row per profile the frozen ``version_id`` has pieces on."""
        lyr = ds.GetLayerByName("interp_grounds")
        on = {pid for _new, pid in copies.values()}
        for pid, rec in grounds.items():
            if pid not in on:
                continue
            f = ogr.Feature(lyr.GetLayerDefn())
            f["version_id"], f["profile_id"] = version_id, pid
            f["ground"] = json.dumps(rec.get("ground")) if rec.get("ground") else ""
            f["marked"] = json.dumps(sorted(copies[i][0] for i in rec.get("marked") or ()
                                            if i in copies))
            f["kept"] = 1 if rec.get("kept") else 0
            if rec.get("shift") is not None:
                f["shift"] = float(rec["shift"])
            lyr.CreateFeature(f)

    def frozen_grounds(self, version_id: str) -> dict:
        """Profile id -> {"ground", "marked", "kept", "shift"} kept with the frozen ``version_id``
        (empty for a version frozen before this was kept). Read only when asked."""
        with self._ds() as ds:
            lyr = ds.GetLayerByName("interp_grounds")
            rows = [] if lyr is None else self._select(lyr, f"version_id = {_q(version_id)}")
            return {f["profile_id"]: {"ground": json.loads(f["ground"]) if f["ground"]
                                      else None,
                                      "marked": list(json.loads(f["marked"] or "[]")),
                                      "kept": bool(f["kept"]),
                                      "shift": f["shift"]} for f in rows}

    def drop_orphan_pieces(self, version_id: str) -> int:
        """Delete pieces whose feature no longer exists (e.g. deleted in QGIS's attribute
        table); returns how many were removed."""
        self._writable(version_id)
        feats = {f.id for f in self.features(version_id)}
        gone = [p.id for p in self.pieces(version_id) if p.feature_id not in feats]
        if gone:
            with self._tx() as ds:
                pl = ds.GetLayerByName("interp_pieces")
                for pid in gone:
                    self._delete_where(pl, f"id = {_q(pid)}")
        return len(gone)

    def type_counts(self, version_id: str) -> dict[str, int]:
        """Features per non-empty type in ``version_id``."""
        out: dict[str, int] = {}
        for f in self.features(version_id):
            if f.type:
                out[f.type] = out.get(f.type, 0) + 1
        return out

    def used_types(self) -> list[str]:
        with self._ds() as ds:
            return sorted({f["type"] for f in ds.GetLayerByName("interp_features")
                           if f["type"]}, key=str.lower)

    # -- derived layers ----------------------------------------------------------------------
    def rebuild_derived(self, version_id: str, chainage_by_profile: dict,
                        places: dict | None = None) -> None:
        """Write the map and 3D shapes of ``version_id``'s pieces anew: each along its
        profile's line (``chainage_by_profile``), or, for a piece drawn on a channel of an
        array radar that ``places`` knows (channel dataset id -> where it ran,
        ``core.channel_place``), beside the line where that channel ran; such a piece names
        its channel in the column ``channel`` (the place's ``label``), which the layers get
        when the first piece needs it."""
        feats = {f.id: f for f in self.features(version_id)}
        pieces = self.pieces(version_id)
        with self._tx() as ds:
            for name in DERIVED:
                ds.ExecuteSQL(f"DELETE FROM {name}")  # nosec B608
            self._derived_rows(ds, pieces, feats, chainage_by_profile, places)

    def update_derived(self, version_id: str, piece_ids, feature_ids, chainage_by_profile: dict,
                       places: dict | None = None) -> None:
        """``rebuild_derived`` for only the pieces ``piece_ids`` and every piece of the
        features ``feature_ids``: their map and 3D rows are written anew as a full rebuild
        would write them (a piece no longer stored loses its rows), every other row stays.
        ``chainage_by_profile`` and ``places`` need to know only those pieces' profiles and
        channels."""
        if _among(piece_ids, feature_ids) is None:
            return
        with self._tx() as ds:
            self._derive(ds, piece_ids, feature_ids, chainage_by_profile, places)

    def _derive(self, ds, piece_ids, feature_ids, chainage_by_profile: dict,
                places: dict | None) -> None:
        """Inside a write transaction on ``ds``: the derived rows of the pieces ``piece_ids``
        and of the features ``feature_ids`` deleted, then written from those pieces as
        ``ds`` holds them now (a piece deleted in the transaction stays without rows)."""
        where = _among(piece_ids, feature_ids, "piece_id")
        if where is None:
            return
        for name in DERIVED:
            ds.ExecuteSQL(f"DELETE FROM {name} WHERE {where}")  # nosec B608
        pieces = [self._piece_from(f) for f in self._select(
            ds.GetLayerByName("interp_pieces"), _among(piece_ids, feature_ids))]
        ids = {p.feature_id for p in pieces if p.feature_id}
        feats = {} if not ids else {
            f.id: f for f in (self._feature_from(row) for row in self._select(
                ds.GetLayerByName("interp_features"), _among(ids, ())))}
        self._derived_rows(ds, pieces, feats, chainage_by_profile, places)

    def _derived_rows(self, ds, pieces: list, feats: dict, chainage_by_profile: dict,
                      places: dict | None) -> None:
        """Write the derived rows of ``pieces`` (features by id in ``feats``) into ``ds``;
        the layers get the ``channel`` column when the first piece needs it, and every
        column the user added to the features."""
        channels = {p.id: channel_of(p, places) for p in pieces}
        if any(channels.values()):
            for name in DERIVED:
                lyr = ds.GetLayerByName(name)
                if lyr.GetLayerDefn().GetFieldIndex(CHANNEL_COLUMN) < 0:
                    lyr.CreateField(ogr.FieldDefn(CHANNEL_COLUMN, _S))
        src = ds.GetLayerByName("interp_features").GetLayerDefn()
        extra = [src.GetFieldDefn(i) for i in range(src.GetFieldCount())
                 if src.GetFieldDefn(i).GetName() not in _BASE]
        for name in DERIVED:                                   # keep columns in step
            lyr = ds.GetLayerByName(name)
            for fd in extra:
                if lyr.GetLayerDefn().GetFieldIndex(fd.GetName()) < 0:
                    lyr.CreateField(ogr.FieldDefn(fd.GetName(), fd.GetType()))
        for p in pieces:
            if p.profile_id not in chainage_by_profile:
                continue
            ch = place_of(p, chainage_by_profile, places)
            if ch is None:
                continue
            target = {"line": "interp_lines_3d", "polygon": "interp_polygons_3d",
                      "point": "interp_points_3d"}[p.kind]
            self._derived_row(ds.GetLayerByName(target), p, feats.get(p.feature_id),
                              _geom3d(p, ch), channels[p.id])
            if p.kind != "point":
                line = ogr.Geometry(ogr.wkbLineString)
                for x, y in footprint(p, ch):
                    line.AddPoint_2D(x, y)
                self._derived_row(ds.GetLayerByName("interp_footprints"), p,
                                  feats.get(p.feature_id), line, channels[p.id])

    @staticmethod
    def _derived_row(lyr, p: InterpPiece, feat: InterpFeature | None, geom,
                     channel: str = "") -> None:
        f = ogr.Feature(lyr.GetLayerDefn())
        f["piece_id"], f["feature_id"] = p.id, p.feature_id
        f["profile_id"], f["version_id"] = p.profile_id, p.version_id
        if lyr.GetLayerDefn().GetFieldIndex(CHANNEL_COLUMN) >= 0:
            f[CHANNEL_COLUMN] = channel
        if feat is not None:
            for n, _ in FEATURE_FIELDS[2:]:
                f[n] = getattr(feat, n) or ""
            for k, v in feat.extra.items():
                if lyr.GetLayerDefn().GetFieldIndex(k) >= 0 and v is not None:
                    f[k] = v
        f.SetGeometry(geom)
        lyr.CreateFeature(f)


def _geom3d(p: InterpPiece, chainage):
    pts = to_3d(p, chainage)
    if p.kind == "point":
        g = ogr.Geometry(ogr.wkbPoint25D)
        g.AddPoint(*pts[0])
        return g
    line = ogr.Geometry(ogr.wkbLinearRing if p.kind == "polygon" else ogr.wkbLineString25D)
    for x, y, z in pts:
        line.AddPoint(x, y, z)
    if p.kind == "line":
        return line
    poly = ogr.Geometry(ogr.wkbPolygon25D)
    poly.AddGeometry(line)
    return poly
