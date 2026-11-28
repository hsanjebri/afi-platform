"""Stage B of the AFI dump import: turns the staging schema into the typed tables of `dalila_data`, in one transaction.

Every staging column is read as text and parsed here, so the build does not depend on pgloader's casting choices.
Nothing is guessed: an unparsable value becomes NULL plus a recorded issue, invalid geometry is flagged and kept as
drawn, normalised zone references that collide are withheld. Errors raised by this module name tables, columns and
counts, never a row value.
"""
import hashlib
import json
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, Engine, text

from modules.dalila_data.contract import SCHEMA, ImportReport
from modules.dalila_data.parsing import (
    parse_decimal, parse_flag, parse_int, parse_kml, parse_point, parse_ring, parse_timestamp, parse_date,
    parse_year, parse_zone_ref,
)
from modules.dalila_data.staging import STAGING_LAYOUT, STAGING_SCHEMA

IMPORT_LOCK_NAME = "dalila_data.import"  # callers take pg_try_advisory_lock(hashtext(IMPORT_LOCK_NAME))

# Issue kinds emitted by this module on top of the parser kinds in `parsing.ISSUE_KINDS`.
KIND_INVALID_GEOMETRY = "invalid_geometry"
KIND_FOOTPRINT_WITHOUT_LOT = "footprint_without_lot"
KIND_LOT_WITHOUT_FOOTPRINT = "lot_without_footprint"

# Typed data tables in deletion/insertion order; `import_issues` and `import_runs` are handled apart.
DATA_TABLES = (
    "zones", "zone_outlines", "lots", "lot_holders", "lot_footprints", "zone_services", "zone_amenities",
    "zone_documents", "zone_indicators", "chatbot_logs", "chatbot_needs", "chatbot_reports", "chatbot_knowledge",
    "chatbot_sources",
)
_GEOMETRY_COLUMNS = {"zones": ("location",), "zone_outlines": ("outline",), "lot_footprints": ("footprint", "centroid"),
                     "zone_services": ("location",)}


class StagingError(Exception):
    """The staging schema is missing, wrong or unusable. The message holds table and column names and counts only."""


@dataclass
class _Issue:
    table: str
    key: str | None
    kind: str


@dataclass
class _Build:
    """Rows parsed in memory, with the issues met on the way, before anything is written."""

    rows: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: {t: [] for t in DATA_TABLES})
    issues: list[_Issue] = field(default_factory=list)

    def issue(self, table: str, key: Any, kind: str) -> None:
        self.issues.append(_Issue(table, None if key is None else str(key), kind))


# (typed column, staging column, parser kind, required): `required` columns are NOT NULL in the typed table.
_Spec = tuple[str, str, str, bool]


def _s(target: str, source: str | None = None, required: bool = False) -> _Spec:
    return (target, source or target, "text", required)


def _k(kind: str, target: str, source: str | None = None, required: bool = False) -> _Spec:
    return (target, source or target, kind, required)


_TS_COLUMNS = [_k("ts", "created_at"), _k("ts", "updated_at")]

_ZONES = [
    _k("int", "code", "code_zone", True), _s("name_ar", "zone_libelle_arabe"), _s("name_fr", "zone_libelle_francais"),
    _k("int", "governorate_id", "gouv_id"), _k("int", "area_total", "zone_sup_total"),
    _k("int", "area_to_develop", "zone_sup_amenager"), _k("int", "regional_development", "zone_devreg"),
    _k("int", "zone_type"), _k("int", "level_id", "niveau_id"), _k("int", "regional_directorate_id", "dirreg_id"),
    _k("int", "unit_price", "prixunitaire"), _k("dec", "private_price", "zone_prix_prive"),
    _k("dec", "price_rate", "zone_prix_taux"), _k("year", "created_year", "datecreation"),
    _k("flag", "visible", "zone_show", True), _k("flag", "sanitized", "zone_assainie", True),
    _k("year", "sanitation_year", "annee_assainissement"),
]
_LOTS = [
    _k("int", "lot_id", required=True), _s("zone_code_raw", "zone_id", True), _s("lot_number", "lot_num"),
    _k("int", "lot_count", "lot_nbr"), _k("int", "area_subdivided", "lot_sup_lotis"),
    _k("int", "area_staked", "lot_sup_piq"), _k("int", "area_sold", "lot_sup_vendu"),
    _k("int", "nature_code", "lot_nature"), _k("int", "initial_state_code", "lot_etat_init"),
    _k("int", "state_code", "lot_etat"), _k("int", "valid_code", "lot_valid"), _k("int", "step_code", "lot_etape"),
    _k("date", "contract_date", "lot_contrat_date"), _k("flag", "release_granted", "main_levee"),
    _k("date", "release_date", "main_levee_date"), _k("int", "investment_id", "lot_inv_id"),
    _s("otc_number", "lot_num_otc"), _k("int", "otc_area", "lot_sup_otc"),
]
_LOT_HOLDERS = [
    _k("int", "lot_id", required=True), _s("file_ref", "lot_dossier"), _s("contract_ref", "lot_contrat_ref"),
    _s("promoter", "lot_promoteur"), _s("project", "lot_projet"),
]
_SERVICES = [
    _k("int", "id", required=True), _k("int", "zone_code", "code_zone", True), _s("category", "categorie", True),
    _s("name", "nom"), _k("dec", "distance_km"), _s("source", required=True),
    _k("flag", "manual", "manuel", True), *_TS_COLUMNS,
]
_AMENITIES = [
    _k("int", "id", required=True), _k("int", "zone_code", "code_zone", True), _k("int", "amenity_id", "com_id", True),
    _s("label_ar", "zc_libelle_arabe"), _s("label_fr", "zc_libelle_francais"), _k("dec", "distance", "zc_distance"),
    _s("unit", "zc_unite"), _s("value"), *_TS_COLUMNS,
]
_DOCUMENTS = [
    _k("int", "id", required=True), _k("int", "zone_code", "zone_id", True), _s("doc_type", "type", True),
    _s("file_name", "fichier", True), _s("original_name", "nom_original"), *_TS_COLUMNS,
]
_INDICATORS = [
    _k("int", "id", required=True), _s("zone_code_raw", "zone_id", True), _k("int", "direct_jobs", "emplois_directs"),
    *_TS_COLUMNS,
]
_CHATBOT = {
    "chatbot_logs": ("chatbot_logs", [
        _k("int", "id", required=True), _s("session_id"), _k("int", "promoteur_id"), _s("question", required=True),
        _s("answer"), _s("lang", required=True), _s("provider", required=True), _k("flag", "success", required=True),
        _k("flag", "flagged_as_incomplete", required=True), _k("flag", "traite", required=True), _k("int", "avis"),
        _s("avis_commentaire"), _k("ts", "avis_le"), *_TS_COLUMNS]),
    "chatbot_needs": ("chatbot_besoins", [
        _k("int", "id", required=True), _s("session_id", required=True), _k("int", "promoteur_id"),
        _k("int", "nb_questions", required=True), _s("lieux"), _k("int", "superficie"), _s("secteurs"),
        _k("dec", "budget"), _s("questions"), _s("analyse"), _k("ts", "analyse_le"), _k("int", "analyse_nb"),
        _s("langue", required=True), _k("ts", "derniere_activite"), *_TS_COLUMNS]),
    "chatbot_reports": ("chatbot_rapports", [
        _k("int", "id", required=True), _s("session_id", required=True), _k("int", "promoteur_id"), _s("besoin"),
        _s("donnees"), _s("analyse"), _s("langue", required=True), *_TS_COLUMNS]),
    "chatbot_knowledge": ("chatbot_connaissances", [
        _k("int", "id", required=True), _s("question", required=True), _s("reponse", required=True), _s("mots_cles"),
        _s("lang", required=True), _k("flag", "reponse_directe", required=True), _k("flag", "actif", required=True),
        _k("int", "nb_utilisations", required=True), _k("int", "source_log_id"), _k("int", "created_by"),
        *_TS_COLUMNS]),
    "chatbot_sources": ("chatbot_sources", [
        _k("int", "id", required=True), _s("source", required=True), _s("url", required=True), _s("titre"),
        _s("contenu"), *_TS_COLUMNS]),
}

_PARSERS: dict[str, Callable[[str | None], Any]] = {
    "int": parse_int, "dec": parse_decimal, "flag": parse_flag, "year": parse_year, "date": parse_date,
    "ts": parse_timestamp,
}


# --- staging access -------------------------------------------------------------------------------------------------

def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _check_layout(conn: Connection, build: _Build) -> None:
    """Abort when a staging table or column is missing; record a type difference as an issue, not a failure."""
    found: dict[str, dict[str, str]] = defaultdict(dict)
    for table, column, data_type in conn.execute(
        text("SELECT table_name, column_name, data_type FROM information_schema.columns WHERE table_schema = :s"),
        {"s": STAGING_SCHEMA},
    ):
        found[table][column] = data_type
    missing_tables = sorted(t for t in STAGING_LAYOUT if t not in found)
    if missing_tables:
        raise StagingError(f"staging {STAGING_SCHEMA} lacks {len(missing_tables)} table(s): " + ", ".join(missing_tables))
    missing_columns = sorted(
        f"{table}.{column.name}" for table, columns in STAGING_LAYOUT.items() for column in columns
        if column.name not in found[table]
    )
    if missing_columns:
        raise StagingError(
            f"staging {STAGING_SCHEMA} lacks {len(missing_columns)} column(s): " + ", ".join(missing_columns)
        )
    for table, columns in STAGING_LAYOUT.items():
        for column in columns:
            if found[table][column.name] != column.pg_type:
                build.issue("staging", f"{table}.{column.name}", "staging_type_differs")


def _read(conn: Connection, table: str) -> list[dict[str, str | None]]:
    columns = [column.name for column in STAGING_LAYOUT[table]]
    select = ", ".join(f"{_q(c)}::text" for c in columns)
    return [dict(zip(columns, row)) for row in conn.execute(text(f"SELECT {select} FROM {_q(STAGING_SCHEMA)}.{_q(table)}"))]


def drop_staging(engine: Engine) -> None:
    """Remove the staging schema, whatever it holds; nothing happens when it is absent."""
    with engine.begin() as conn:
        conn.execute(text(f"DROP SCHEMA IF EXISTS {_q(STAGING_SCHEMA)} CASCADE"))


# --- parsing ----------------------------------------------------------------------------------------------------------

class _Required:
    """Counts NOT NULL columns that came out NULL, per staging column, to abort with counts only."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = defaultdict(int)

    def raise_if_any(self) -> None:
        if self.counts:
            parts = [f"{name}: {count}" for name, count in sorted(self.counts.items())]
            raise StagingError("required value missing or unparsable in " + "; ".join(parts))


def _map_rows(
    build: _Build, required: _Required, source: str, target: str, specs: list[_Spec],
    rows: list[dict[str, str | None]], key_column: str,
) -> list[dict[str, Any]]:
    """Parse `rows` of the staging table `source` into dicts keyed by typed column; record issues on `target`."""
    out: list[dict[str, Any]] = []
    for row in rows:
        parsed: dict[str, Any] = {}
        key = row.get(key_column)
        for column, source_column, kind, is_required in specs:
            raw = row[source_column.lower()]
            if kind == "text":
                value = raw
            else:
                result = _PARSERS[kind](raw)
                value = result.value
                if result.issue is not None:
                    build.issue(target, f"{key}.{column}", result.issue)
            if value is None and is_required:
                required.counts[f"{source}.{source_column.lower()}"] += 1
            parsed[column] = value
        out.append(parsed)
    return out


def _check_unique(rows: list[dict[str, Any]], columns: tuple[str, ...], name: str, skip_null: bool = False) -> None:
    seen: set[tuple] = set()
    duplicates = 0
    for row in rows:
        key = tuple(row[c] for c in columns)
        if skip_null and any(v is None for v in key):
            continue
        if key in seen:
            duplicates += 1
        seen.add(key)
    if duplicates:
        raise StagingError(f"duplicate key in {name}: {duplicates} duplicated value(s)")


def _withhold_collisions(
    build: _Build, table: str, items: list[dict[str, Any]], group: Callable[[dict[str, Any]], tuple | None],
    key_of: Callable[[dict[str, Any]], Any],
) -> None:
    """Clear `zone_code` on every item whose normalised group holds two or more distinct raw references."""
    groups: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        g = group(item)
        if g is not None:
            groups[g].append(item)
    for members in groups.values():
        if len({m["zone_code_raw"] for m in members}) > 1:
            for member in members:
                member["zone_code"] = None
                build.issue(table, key_of(member), "zone_ref_collision")


def _zone_ref(build: _Build, table: str, item: dict[str, Any], key: Any) -> None:
    code, issue = parse_zone_ref(item["zone_code_raw"])
    item["zone_code"] = code
    if issue is not None:
        build.issue(table, key, issue)


def _geometry(item: dict[str, Any], column: str, result: Any, prefix: str) -> None:
    item[column] = result.wkt
    item[f"{prefix}_status"] = result.status
    item[f"{prefix}_issue"] = result.reason


def _parse_all(conn: Connection, build: _Build) -> None:
    required = _Required()
    staged = {table: _read(conn, table) for table in STAGING_LAYOUT}
    for table in ("zones", "lots"):
        if not staged[table]:
            raise StagingError(f"staging table {table} is empty")

    # zones
    zones = _map_rows(build, required, "zones", "zones", _ZONES, staged["zones"], "code_zone")
    for item, raw in zip(zones, staged["zones"]):
        _geometry(item, "location", parse_point(raw["zone_long"], raw["zone_lat"]), "location")
        if item["location_issue"]:
            build.issue("zones", f"{item['code']}.location", item["location_issue"])
    build.rows["zones"] = zones
    zone_codes = {z["code"] for z in zones if z["code"] is not None}

    # zone outlines
    outline_rows = []
    for raw in staged["zone_kml"]:
        item = {"zone_code": parse_int(raw["zone_id"]).value, "id": parse_int(raw["id"]).value}
        if item["zone_code"] is None:
            required.counts["zone_kml.zone_id"] += 1
        if item["id"] is None:
            required.counts["zone_kml.id"] += 1
        result = parse_kml(raw["kml_content"])
        item["outline"] = result.wkt
        item["outline_status"] = result.status
        item["outline_issue"] = result.reason
        if result.reason:
            build.issue("zone_outlines", item["zone_code"], result.reason)
        outline_rows.append(item)
    _check_unique(outline_rows, ("id",), "zone_kml.id")
    _check_unique(outline_rows, ("zone_code",), "zone_kml.zone_id")
    for item in outline_rows:
        item.pop("id")
        if item["zone_code"] is not None and item["zone_code"] not in zone_codes:
            build.issue("zone_outlines", item["zone_code"], "zone_ref_unknown")
    build.rows["zone_outlines"] = outline_rows

    # lots and holders
    lots = _map_rows(build, required, "lots", "lots", _LOTS, staged["lots"], "lot_id")
    holders = _map_rows(build, required, "lots", "lot_holders", _LOT_HOLDERS, staged["lots"], "lot_id")
    for item in lots:
        _zone_ref(build, "lots", item, item["lot_id"])
    build.rows["lot_holders"] = holders

    # footprints: exact (raw zone, lot number) match, nothing normalised
    footprints: list[dict[str, Any]] = []
    for raw in staged["lots_kml"]:
        item: dict[str, Any] = {"zone_code_raw": raw["zone_id"], "lot_number": raw["lot_num"]}
        if item["zone_code_raw"] is None or item["lot_number"] is None:
            required.counts["lots_kml.zone_id/lot_num"] += 1
        _geometry(item, "footprint", parse_ring(raw["lot_coordinates"]), "footprint")
        footprints.append(item)
    required.raise_if_any()

    _check_unique(zones, ("code",), "zones.code_zone")
    _check_unique(lots, ("lot_id",), "lots.lot_id")
    _check_unique(lots, ("zone_code_raw", "lot_number"), "lots.(zone_id, lot_num)", skip_null=True)
    _check_unique(footprints, ("zone_code_raw", "lot_number"), "lots_kml.(zone_id, lot_num)")

    lot_by_pair = {(l["zone_code_raw"], l["lot_number"]): l for l in lots if l["lot_number"] is not None}
    matched: set[tuple] = set()
    for item in footprints:
        pair = (item["zone_code_raw"], item["lot_number"])
        lot = lot_by_pair.get(pair)
        item["lot_id"] = lot["lot_id"] if lot else None
        key = f"{pair[0]}/{pair[1]}"
        if lot is None:
            build.issue("lot_footprints", key, KIND_FOOTPRINT_WITHOUT_LOT)
        else:
            matched.add(pair)
        if item["footprint_issue"]:
            build.issue("lot_footprints", key, item["footprint_issue"])
    for lot in lots:
        if (lot["zone_code_raw"], lot["lot_number"]) not in matched:
            build.issue("lots", lot["lot_id"], KIND_LOT_WITHOUT_FOOTPRINT)

    # zone references of lots and unmatched outlines, collisions withheld
    lot_keys = {(l["zone_code"], l["lot_number"]) for l in lots if l["zone_code"] is not None}
    _withhold_collisions(
        build, "lots", lots,
        lambda l: None if l["zone_code"] is None else (l["zone_code"], l["lot_number"]),
        lambda l: l["lot_id"],
    )
    zone_of_lot = {l["lot_id"]: l["zone_code"] for l in lots}
    unmatched = []
    for item in footprints:
        if item["lot_id"] is not None:
            item["zone_code"] = zone_of_lot[item["lot_id"]]
        else:
            _zone_ref(build, "lot_footprints", item, f"{item['zone_code_raw']}/{item['lot_number']}")
            unmatched.append(item)
    # an unmatched outline whose normalised key is a lot's (matched outlines carry their lot's key) is a guess
    for item in unmatched:
        if item["zone_code"] is not None and (item["zone_code"], item["lot_number"]) in lot_keys:
            item["zone_code"] = None
            build.issue("lot_footprints", f"{item['zone_code_raw']}/{item['lot_number']}", "zone_ref_collision")
    _withhold_collisions(
        build, "lot_footprints", unmatched,
        lambda f: None if f["zone_code"] is None else (f["zone_code"], f["lot_number"]),
        lambda f: f"{f['zone_code_raw']}/{f['lot_number']}",
    )
    for lot in lots:
        if lot["zone_code"] is not None and lot["zone_code"] not in zone_codes:
            build.issue("lots", lot["lot_id"], "zone_ref_unknown")
    for item in unmatched:
        if item["zone_code"] is not None and item["zone_code"] not in zone_codes:
            build.issue("lot_footprints", f"{item['zone_code_raw']}/{item['lot_number']}", "zone_ref_unknown")
    build.rows["lots"] = lots
    build.rows["lot_footprints"] = footprints

    # services, amenities, documents
    services = _map_rows(build, required, "zone_services", "zone_services", _SERVICES, staged["zone_services"], "id")
    for item, raw in zip(services, staged["zone_services"]):
        _geometry(item, "location", parse_point(raw["lng"], raw["lat"]), "location")
        if item["location_issue"]:
            build.issue("zone_services", f"{item['id']}.location", item["location_issue"])
    amenities = _map_rows(build, required, "zone_commodites", "zone_amenities", _AMENITIES,
                          staged["zone_commodites"], "id")
    documents = _map_rows(build, required, "zone_documents", "zone_documents", _DOCUMENTS,
                          staged["zone_documents"], "id")
    indicators = _map_rows(build, required, "zone_indicateurs", "zone_indicators", _INDICATORS,
                           staged["zone_indicateurs"], "id")
    chatbot = {
        table: _map_rows(build, required, source, table, specs, staged[source], "id")
        for table, (source, specs) in _CHATBOT.items()
    }
    required.raise_if_any()

    for rows, name in ((services, "zone_services"), (amenities, "zone_commodites"), (documents, "zone_documents"),
                       (indicators, "zone_indicateurs")):
        _check_unique(rows, ("id",), f"{name}.id")
    for table, (source, _specs) in _CHATBOT.items():
        _check_unique(chatbot[table], ("id",), f"{source}.id")
    _check_unique(services, ("zone_code", "category"), "zone_services.(code_zone, categorie)")
    _check_unique(indicators, ("zone_code_raw",), "zone_indicateurs.zone_id")

    for item in indicators:
        _zone_ref(build, "zone_indicators", item, item["id"])
    _withhold_collisions(
        build, "zone_indicators", indicators,
        lambda i: None if i["zone_code"] is None else (i["zone_code"],),
        lambda i: i["id"],
    )
    for table, rows in (("zone_services", services), ("zone_amenities", amenities), ("zone_documents", documents),
                        ("zone_indicators", indicators)):
        for item in rows:
            if item["zone_code"] is not None and item["zone_code"] not in zone_codes:
                build.issue(table, item["id"], "zone_ref_unknown")
    build.rows["zone_services"] = services
    build.rows["zone_amenities"] = amenities
    build.rows["zone_documents"] = documents
    build.rows["zone_indicators"] = indicators
    build.rows.update(chatbot)


# --- writing ----------------------------------------------------------------------------------------------------------

def _insert(conn: Connection, table: str, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    columns = list(rows[0])
    geometry = set(_GEOMETRY_COLUMNS.get(table, ()))
    values = ", ".join(
        f"public.ST_GeomFromText(CAST(:{c} AS text), 4326)" if c in geometry else f":{c}" for c in columns
    )
    sql = f"INSERT INTO {SCHEMA}.{table} ({', '.join(_q(c) for c in columns)}) VALUES ({values})"
    conn.execute(text(sql), rows)


def _flag_invalid_geometry(conn: Connection, build: _Build) -> None:
    """Flag parsed geometry that PostGIS finds invalid, keeping it as drawn; the reason text carries no coordinate."""
    for table, geometry, status, issue, key in (
        ("zone_outlines", "outline", "outline_status", "outline_issue", "zone_code::text"),
        ("lot_footprints", "footprint", "footprint_status", "footprint_issue", "zone_code_raw || '/' || lot_number"),
    ):
        flagged = conn.execute(text(
            f"UPDATE {SCHEMA}.{table} SET {status} = 'invalid', "
            f"{issue} = trim(split_part(public.ST_IsValidReason({geometry}), '[', 1)) "
            f"WHERE {status} = 'ok' AND NOT public.ST_IsValid({geometry}) RETURNING {key}"
        )).scalars().all()
        for k in flagged:
            build.issue(table, k, KIND_INVALID_GEOMETRY)
    conn.execute(text(
        f"UPDATE {SCHEMA}.lot_footprints SET centroid = public.ST_Centroid(footprint) WHERE footprint_status = 'ok'"
    ))


_ORDER_SQL = text(
    "SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY (i.indkey) "
    "WHERE i.indrelid = CAST(:t AS regclass) AND i.indisprimary ORDER BY array_position(i.indkey::int2[], a.attnum)"
)
_COLUMNS_SQL = text(
    "SELECT column_name, udt_name FROM information_schema.columns WHERE table_schema = :s AND table_name = :t "
    "ORDER BY ordinal_position"
)


def content_digest(conn: Connection) -> str:
    """sha256 over every typed data table (not `import_runs`, not `import_issues`), rows in primary-key order, geometry
    as hex EWKB."""
    digest = hashlib.sha256()
    for table in sorted(DATA_TABLES):
        columns = conn.execute(_COLUMNS_SQL, {"s": SCHEMA, "t": table}).all()
        select = []
        for name, udt in columns:
            if udt == "geometry":
                select.append(f"encode(public.ST_AsEWKB({_q(name)}), 'hex')")
            elif udt == "timestamptz":
                select.append(f"({_q(name)} AT TIME ZONE 'UTC')::text")
            else:
                select.append(f"{_q(name)}::text")
        order = ", ".join(_q(c) for c in conn.execute(_ORDER_SQL, {"t": f"{SCHEMA}.{table}"}).scalars())
        digest.update(f"#{table}\n".encode())
        for row in conn.execute(text(f"SELECT {', '.join(select)} FROM {SCHEMA}.{table} ORDER BY {order}")):
            digest.update(json.dumps(list(row), ensure_ascii=False).encode())
            digest.update(b"\n")
    return digest.hexdigest()


def rebuild(
    engine: Engine, *, source_sha256: str | None = None,
    _before_commit: Callable[[Connection], None] | None = None,
) -> ImportReport:
    """Replace the typed tables from the staging schema in one transaction; the previous state stays on any failure.

    The caller (the command line) holds the import lock. Raises `StagingError` for a missing, empty or inconsistent
    staging, before anything is deleted; any other error rolls the transaction back. Returns the stored report.
    """
    started_at = datetime.now(timezone.utc)
    build = _Build()
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL TimeZone = 'UTC'"))
        _check_layout(conn, build)
        _parse_all(conn, build)

        for table in reversed(DATA_TABLES):
            conn.execute(text(f"DELETE FROM {SCHEMA}.{table}"))
        conn.execute(text(f"DELETE FROM {SCHEMA}.import_issues"))
        for table in DATA_TABLES:
            _insert(conn, table, build.rows[table])
        _flag_invalid_geometry(conn, build)

        run_id = str(uuid.uuid4())
        issues = sorted(build.issues, key=lambda i: (i.table, i.key or "", i.kind))
        if issues:
            conn.execute(
                text(f"INSERT INTO {SCHEMA}.import_issues (run_id, seq, table_name, source_key, kind) "
                     "VALUES (:run_id, :seq, :table_name, :source_key, :kind)"),
                [{"run_id": run_id, "seq": n, "table_name": i.table, "source_key": i.key, "kind": i.kind}
                 for n, i in enumerate(issues, start=1)],
            )
        rows = {table: len(build.rows[table]) for table in DATA_TABLES}
        counts: dict[str, int] = defaultdict(int)
        for issue in issues:
            counts[issue.kind] += 1
        issue_counts = dict(sorted(counts.items()))
        content = content_digest(conn)
        finished_at = datetime.now(timezone.utc)
        conn.execute(
            text(f"INSERT INTO {SCHEMA}.import_runs (run_id, started_at, finished_at, source_sha256, content_sha256, "
                 "rows, issues) VALUES (:run_id, :started_at, :finished_at, :source_sha256, :content_sha256, "
                 "CAST(:rows AS jsonb), CAST(:issues AS jsonb))"),
            {"run_id": run_id, "started_at": started_at, "finished_at": finished_at,
             "source_sha256": source_sha256, "content_sha256": content, "rows": json.dumps(rows),
             "issues": json.dumps(issue_counts)},
        )
        if _before_commit is not None:
            _before_commit(conn)
    return ImportReport(run_id=run_id, finished_at=finished_at, source_sha256=source_sha256,
                        content_sha256=content, rows=rows, issues=issue_counts)
