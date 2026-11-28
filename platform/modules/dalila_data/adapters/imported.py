"""Read side of the dump import: the contract's queries over the typed tables of schema `dalila_data`.

Only the exposed tables and the import report are read. Geometry is returned only for a row whose status is `ok`.
A row whose zone code was withheld (NULL) is never returned by a zone-scoped lookup. Every value goes in as a bound
parameter.
"""
from __future__ import annotations

from collections.abc import Collection, Iterator
from contextlib import contextmanager

import psycopg.errors
from sqlalchemy import ARRAY, Connection, Engine, Integer, bindparam, text
from sqlalchemy.exc import ProgrammingError

from kernel.db import get_engine
from modules.dalila_data.contract import (
    SCHEMA, Footprint, GeoPoint, ImportReport, Lot, Zone, ZoneAmenity, ZoneDocument, ZoneIndicator, ZoneOutline,
    ZoneService,
)

_ZONE_COLUMNS = (
    "code, name_ar, name_fr, governorate_id, area_total, area_to_develop, regional_development, zone_type, level_id, "
    "regional_directorate_id, unit_price, private_price, price_rate, created_year, visible, sanitized, "
    "sanitation_year")

_LOT_COLUMNS = (
    "l.lot_id, l.zone_code_raw, l.zone_code, l.lot_number, l.lot_count, l.area_subdivided, l.area_staked, "
    "l.area_sold, l.nature_code, l.initial_state_code, l.state_code, l.valid_code, l.step_code, l.contract_date, "
    "l.release_granted, l.release_date, l.investment_id, l.otc_number, l.otc_area")


def _point(lon, lat) -> GeoPoint | None:
    return None if lon is None or lat is None else GeoPoint(lon=lon, lat=lat)


@contextmanager
def _migrated() -> Iterator[None]:
    try:
        yield
    except ProgrammingError as exc:
        if isinstance(exc.orig, psycopg.errors.UndefinedTable):
            raise RuntimeError(
                f"schema {SCHEMA} is not migrated: run python -m kernel.migrations upgrade") from None
        raise


class ImportedSchemaSource:
    """`DalilaSource` over the imported schema. Without an engine, the one of `kernel.db` is opened per call."""

    def __init__(self, engine: Engine | None = None):
        self._engine = engine

    @contextmanager
    def _connect(self) -> Iterator[Connection]:
        engine = self._engine or get_engine()
        try:
            with _migrated(), engine.connect() as conn:
                yield conn
        finally:
            if self._engine is None:
                engine.dispose()

    def _rows(self, sql, **params):
        with self._connect() as conn:
            return conn.execute(sql if not isinstance(sql, str) else text(sql), params).mappings().all()

    # zones

    def _zones(self, where: str, params: dict) -> list[Zone]:
        sql = f"""
            SELECT {_ZONE_COLUMNS}, location_status,
                   CASE WHEN location_status = 'ok' THEN ST_X(location) END AS lon,
                   CASE WHEN location_status = 'ok' THEN ST_Y(location) END AS lat,
                   EXISTS (SELECT 1 FROM {SCHEMA}.zone_outlines o
                           WHERE o.zone_code = z.code AND o.outline_status = 'ok') AS has_outline
            FROM {SCHEMA}.zones z {where}
            ORDER BY code"""
        return [Zone(**{k: v for k, v in r.items() if k not in ("lon", "lat")}, location=_point(r["lon"], r["lat"]))
                for r in self._rows(sql, **params)]

    def list_zones(self, *, visible_only: bool = False) -> list[Zone]:
        return self._zones("WHERE visible" if visible_only else "", {})

    def get_zone(self, code: int) -> Zone | None:
        found = self._zones("WHERE code = :code", {"code": code})
        return found[0] if found else None

    # lots

    def _lots(self, where: str, params: dict) -> list[Lot]:
        sql = f"""
            SELECT {_LOT_COLUMNS},
                   COALESCE(f.footprint_status, 'missing') AS footprint_status,
                   CASE WHEN f.footprint_status = 'ok' THEN ST_X(f.centroid) END AS lon,
                   CASE WHEN f.footprint_status = 'ok' THEN ST_Y(f.centroid) END AS lat
            FROM {SCHEMA}.lots l
            LEFT JOIN LATERAL (
                SELECT footprint_status, centroid FROM {SCHEMA}.lot_footprints p
                WHERE p.lot_id = l.lot_id ORDER BY p.zone_code_raw, p.lot_number LIMIT 1) f ON true
            {where}
            ORDER BY l.zone_code, l.lot_number, l.lot_id"""
        stmt = text(sql)
        if "states" in params:
            stmt = stmt.bindparams(bindparam("states", type_=ARRAY(Integer)))
        return [Lot(**{k: v for k, v in r.items() if k not in ("lon", "lat")}, centroid=_point(r["lon"], r["lat"]))
                for r in self._rows(stmt, **params)]

    def list_lots(self, zone_code: int | None = None, *,
                  state_codes: Collection[int] | None = None) -> list[Lot]:
        clauses, params = [], {}
        if zone_code is not None:
            clauses.append("l.zone_code = :zone_code")
            params["zone_code"] = zone_code
        if state_codes is not None:
            clauses.append("l.state_code = ANY(:states)")
            params["states"] = sorted(set(state_codes))
        return self._lots(f"WHERE {' AND '.join(clauses)}" if clauses else "", params)

    def get_lot(self, lot_id: int) -> Lot | None:
        found = self._lots("WHERE l.lot_id = :lot_id", {"lot_id": lot_id})
        return found[0] if found else None

    # outlines and footprints

    def lot_footprints(self, zone_code: int) -> list[Footprint]:
        rows = self._rows(f"""
            SELECT f.lot_id, f.zone_code_raw, f.lot_number, f.footprint_status AS status,
                   CASE WHEN f.footprint_status = 'ok' THEN ST_AsGeoJSON(f.footprint)::json END AS geometry
            FROM {SCHEMA}.lot_footprints f
            LEFT JOIN {SCHEMA}.lots l ON l.lot_id = f.lot_id
            WHERE (f.lot_id IS NOT NULL AND l.zone_code = :zone_code)
               OR (f.lot_id IS NULL AND f.zone_code = :zone_code)
            ORDER BY f.zone_code_raw, f.lot_number""", zone_code=zone_code)
        return [Footprint(**r) for r in rows]

    def zone_outline(self, code: int) -> ZoneOutline | None:
        rows = self._rows(f"""
            SELECT zone_code, outline_status AS status,
                   CASE WHEN outline_status = 'ok' THEN ST_AsGeoJSON(outline)::json END AS geometry
            FROM {SCHEMA}.zone_outlines WHERE zone_code = :code""", code=code)
        return ZoneOutline(**rows[0]) if rows else None

    # per-zone lists

    def zone_services(self, zone_code: int) -> list[ZoneService]:
        rows = self._rows(f"""
            SELECT id, zone_code, category, name, location_status, distance_km, source, manual, created_at,
                   updated_at,
                   CASE WHEN location_status = 'ok' THEN ST_X(location) END AS lon,
                   CASE WHEN location_status = 'ok' THEN ST_Y(location) END AS lat
            FROM {SCHEMA}.zone_services WHERE zone_code = :zone_code
            ORDER BY category, id""", zone_code=zone_code)
        return [ZoneService(**{k: v for k, v in r.items() if k not in ("lon", "lat")},
                            location=_point(r["lon"], r["lat"])) for r in rows]

    def zone_amenities(self, zone_code: int) -> list[ZoneAmenity]:
        rows = self._rows(f"""
            SELECT id, zone_code, amenity_id, label_ar, label_fr, distance, unit, value, created_at, updated_at
            FROM {SCHEMA}.zone_amenities WHERE zone_code = :zone_code
            ORDER BY amenity_id, id""", zone_code=zone_code)
        return [ZoneAmenity(**r) for r in rows]

    def zone_documents(self, zone_code: int) -> list[ZoneDocument]:
        rows = self._rows(f"""
            SELECT id, zone_code, doc_type, file_name, original_name, created_at, updated_at
            FROM {SCHEMA}.zone_documents WHERE zone_code = :zone_code
            ORDER BY doc_type, id""", zone_code=zone_code)
        return [ZoneDocument(**r) for r in rows]

    def zone_indicators(self, zone_code: int) -> ZoneIndicator | None:
        rows = self._rows(f"""
            SELECT id, zone_code_raw, zone_code, direct_jobs, created_at, updated_at
            FROM {SCHEMA}.zone_indicators WHERE zone_code = :zone_code
            ORDER BY id LIMIT 1""", zone_code=zone_code)
        return ZoneIndicator(**rows[0]) if rows else None

    # import report

    def last_import(self) -> ImportReport | None:
        rows = self._rows(f"""
            SELECT run_id, finished_at, source_sha256, content_sha256, rows, issues
            FROM {SCHEMA}.import_runs ORDER BY finished_at DESC, run_id DESC LIMIT 1""")
        return ImportReport(**rows[0]) if rows else None
