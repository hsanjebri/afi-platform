"""Invented staging rows for tests and for consumers of the Dalila data, plus the writer that creates a staging schema.

Nothing here resembles AFI data: coordinates sit near (1.0, 1.0), names are `Zone synthétique ...`, and every free-text
value carries `SYNTH-SENTINEL` so a test can search an output for leaked row text.
"""
from typing import Any

from sqlalchemy import Connection, Engine, text

from modules.dalila_data.staging import STAGING_LAYOUT, STAGING_SCHEMA

SENTINEL = "SYNTH-SENTINEL"

SyntheticSet = dict[str, list[dict[str, str | None]]]

# tinyint(1) flag columns (staging name); `flags_as_boolean` creates exactly these as `boolean`.
FLAG_COLUMNS: dict[str, tuple[str, ...]] = {
    "zones": ("zone_show", "zone_assainie"),
    "lots": ("main_levee",),
    "zone_services": ("manuel",),
    "chatbot_logs": ("success", "flagged_as_incomplete", "traite"),
    "chatbot_connaissances": ("reponse_directe", "actif"),
}

_TS = "2026-01-02 03:04:05+00"
_SQUARE = "1.0,1.0 1.1,1.0 1.1,1.1 1.0,1.1 1.0,1.0"
_KML = ('<kml xmlns="http://www.opengis.net/kml/2.2"><Document><Placemark><Polygon><outerBoundaryIs><LinearRing>'
        "<coordinates>1.0,1.0 1.1,1.0 1.1,1.1 1.0,1.0</coordinates></LinearRing></outerBoundaryIs></Polygon>"
        "</Placemark></Document></kml>")


def _t(label: str) -> str:
    return f"{label} {SENTINEL}"


def _zone(code: int, name: str, lon: str | None, lat: str | None, show: str = "1", year: str | None = "2001"):
    return {
        "code_zone": str(code), "zone_libelle_arabe": _t(f"منطقة {name}"), "zone_libelle_francais": _t(f"Zone synthétique {name}"),
        "gouv_id": "11", "zone_sup_total": "1000", "zone_sup_amenager": "800", "zone_devreg": "2", "zone_type": "1",
        "niveau_id": "3", "dirreg_id": "4", "prixunitaire": "50", "zone_prix_prive": "12.500", "zone_prix_taux": "3.25",
        "datecreation": year, "zone_long": lon, "zone_lat": lat, "zone_show": show, "zone_assainie": "0",
        "annee_assainissement": "2010",
    }


def _lot(lot_id: int, zone: str, number: str, **over: str | None) -> dict[str, str | None]:
    row: dict[str, str | None] = {
        "lot_id": str(lot_id), "zone_id": zone, "lot_num": number, "lot_nbr": "1", "lot_dossier": _t("dossier"),
        "lot_sup_lotis": "500", "lot_sup_piq": "480", "lot_sup_vendu": "450", "lot_nature": "1", "lot_etat_init": "1",
        "lot_etat": "2", "lot_contrat_date": "2020-01-15", "lot_contrat_ref": _t("contrat"),
        "lot_promoteur": _t("promoteur"), "lot_inv_id": "5", "lot_projet": _t("projet"), "main_levee": "1",
        "main_levee_date": "2021-02-03", "lot_valid": "1", "lot_etape": "3", "lot_num_otc": _t("otc"),
        "lot_sup_otc": "490",
    }
    return row | over


def _service(sid: int, zone: int, category: str, lat: str | None, lng: str | None, manual: str = "0"):
    return {"id": str(sid), "code_zone": str(zone), "categorie": category, "nom": _t(f"service {sid}"), "lat": lat,
            "lng": lng, "distance_km": "4.50", "source": _t("source"), "manuel": manual, "created_at": _TS,
            "updated_at": _TS}


def default_set() -> SyntheticSet:
    """The reference synthetic rows covering every rule of the build."""
    zones = [
        _zone(1, "A", "1.0", "1.0"),                      # valid point
        _zone(2, "B", "", "", show="0"),                  # empty coordinate strings
        _zone(3, "C", "0", "1.0"),                        # zero placeholder
        _zone(4, "D", "abc", "1.0"),                      # non-numeric text
        _zone(5, "E", "1.0", "1.0", year="201"),          # three-character creation year
        _zone(6, "F", "1.0", "91.0", show="0"),           # latitude out of range
        _zone(7, "G", "1.0", "1.0"),                      # target of the colliding references
        _zone(8, "H", "1.0", "1.0"),
    ]
    lots = [
        _lot(1, "1", "A1"), _lot(2, "0001", "A2"), _lot(3, "2B", "A3"), _lot(4, "99", "A4"),
        _lot(5, "7", "C1"), _lot(6, "007", "C1"), _lot(7, "1", "A6"),
        _lot(8, "1", "A7"), _lot(9, "1", "A8"), _lot(10, "1", "A9"), _lot(11, "1", "B1"), _lot(12, "1", "05"),
    ]
    lots_kml = [
        {"zone_id": "1", "lot_num": "A1", "lot_coordinates": _SQUARE},                              # valid
        {"zone_id": "0001", "lot_num": "A2", "lot_coordinates": "1.0,1.0 1.1,1.0 1.1,1.1 1.0,1.1"},  # open ring
        {"zone_id": "1", "lot_num": "A6", "lot_coordinates": "1.0,1.0 1.1,1.0 1.0,1.0"},            # 3 tuples
        {"zone_id": "1", "lot_num": "A7", "lot_coordinates": "1.0,1.0 200.0,1.0 1.1,1.1 1.0,1.0"},   # out of range
        {"zone_id": "1", "lot_num": "A8", "lot_coordinates": "1.0,1.0 1.1,1.1 1.1,1.0 1.0,1.1 1.0,1.0"},  # bow-tie
        {"zone_id": "1", "lot_num": "A9", "lot_coordinates":
            "1.0,1.0,1e2 1.1,1.0,1E2 1.1,1.1,1e+2 1.0,1.1,1e2 1.0,1.0,1e2"},                        # 3D, e-notation Z
        {"zone_id": "1", "lot_num": "5", "lot_coordinates": _SQUARE},                               # lot is "05"
        {"zone_id": "3", "lot_num": "Z9", "lot_coordinates": _SQUARE},                              # no lot at all
        {"zone_id": "2", "lot_num": "M1", "lot_coordinates": ""},                                   # blank, no lot
    ]
    services = [
        _service(1, 1, "school", "1.0", "1.0"),
        _service(2, 1, "hospital", None, None, manual="1"),
        _service(3, 2, "school", "95.0", "1.0"),
        _service(4, 3, "port", "1.0", "1.0"),
    ]
    amenities = [
        {"id": str(i), "code_zone": zone, "com_id": str(i), "zc_libelle_arabe": _t("مرفق"),
         "zc_libelle_francais": _t(f"équipement {i}"), "zc_distance": "2.50", "zc_unite": "km",
         "value": _t("valeur"), "created_at": _TS, "updated_at": _TS}
        for i, zone in ((1, "1"), (2, "999"), (3, "1"))
    ]
    documents = [
        {"id": str(i), "zone_id": zone, "type": _t("plan"), "fichier": _t(f"fichier {i}"),
         "nom_original": _t(f"original {i}"), "created_at": _TS, "updated_at": _TS}
        for i, zone in ((1, "1"), (2, "1"), (3, "2"))
    ]
    indicators = [
        {"id": str(i), "zone_id": raw, "emplois_directs": str(10 * i), "created_at": _TS, "updated_at": _TS}
        for i, raw in ((1, "7"), (2, "007"), (3, "008"))
    ]
    zone_kml = [
        {"id": "1", "zone_id": "1", "kml_content": _KML, "created_at": _TS, "updated_at": _TS},
        {"id": "2", "zone_id": "2", "kml_content": "<!DOCTYPE kml [<!ENTITY a 'b'>]>" + _KML, "created_at": _TS,
         "updated_at": _TS},
        {"id": "3", "zone_id": "3", "kml_content":
            '<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><Point><coordinates>1.0,1.0</coordinates>'
            "</Point></Placemark></kml>", "created_at": _TS, "updated_at": _TS},
    ]
    return {
        "zones": zones, "lots": lots, "lots_kml": lots_kml, "zone_services": services, "zone_commodites": amenities,
        "zone_documents": documents, "zone_indicateurs": indicators, "zone_kml": zone_kml,
        "chatbot_logs": [{
            "id": "1", "session_id": _t("session"), "promoteur_id": "9", "question": _t("question"),
            "answer": _t("réponse"), "lang": "fr", "provider": _t("provider"), "success": "1",
            "flagged_as_incomplete": "0", "traite": "1", "avis": "1", "avis_commentaire": _t("avis"),
            "avis_le": _TS, "created_at": _TS, "updated_at": _TS}],
        "chatbot_besoins": [{
            "id": "1", "session_id": _t("session"), "promoteur_id": "9", "nb_questions": "3", "lieux": _t("lieux"),
            "superficie": "1000", "secteurs": _t("secteurs"), "budget": "12345.500", "questions": _t("questions"),
            "analyse": _t("analyse"), "analyse_le": _TS, "analyse_nb": "1", "langue": "fr",
            "derniere_activite": _TS, "created_at": _TS, "updated_at": _TS}],
        "chatbot_rapports": [{
            "id": "1", "session_id": _t("session"), "promoteur_id": "9", "besoin": _t("besoin"),
            "donnees": _t("données"), "analyse": _t("analyse"), "langue": "fr", "created_at": _TS,
            "updated_at": _TS}],
        "chatbot_connaissances": [{
            "id": "1", "question": _t("question"), "reponse": _t("réponse"), "mots_cles": _t("mots"), "lang": "fr",
            "reponse_directe": "1", "actif": "1", "nb_utilisations": "2", "source_log_id": "1", "created_by": "9",
            "created_at": _TS, "updated_at": _TS}, {
            "id": "2", "question": _t("question inactive"), "reponse": _t("réponse inactive"),
            "mots_cles": _t("mots inactifs"), "lang": "fr", "reponse_directe": "0", "actif": "0",
            "nb_utilisations": "0", "source_log_id": "1", "created_by": "9", "created_at": _TS,
            "updated_at": _TS}],
        "chatbot_sources": [{
            "id": "1", "source": _t("source"), "url": _t("https://example.invalid/page"), "titre": _t("titre"),
            "contenu": _t("contenu"), "created_at": _TS, "updated_at": _TS}],
    }


def _sql_type(pg_type: str) -> str:
    return "varchar" if pg_type == "character varying" else pg_type


def create_staging(
    conn: Connection, data: SyntheticSet, schema: str = STAGING_SCHEMA, *, flags_as_boolean: bool = False,
) -> None:
    """(Re)create `schema` with the 13 staging tables from `STAGING_LAYOUT` and insert `data`.

    Any existing schema of that name is dropped first. A table missing from `data` is created empty; a column missing
    from a row is NULL. `flags_as_boolean` creates the tinyint(1) flag columns as `boolean`.
    """
    unknown = sorted(set(data) - set(STAGING_LAYOUT))
    if unknown:
        raise ValueError("unknown staging tables: " + ", ".join(unknown))
    conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
    conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    for table, columns in STAGING_LAYOUT.items():
        flags = FLAG_COLUMNS.get(table, ()) if flags_as_boolean else ()
        types = {c.name: "boolean" if c.name in flags else _sql_type(c.pg_type) for c in columns}
        conn.execute(text(
            f'CREATE TABLE "{schema}"."{table}" (' + ", ".join(f'"{n}" {t}' for n, t in types.items()) + ")"
        ))
        rows = data.get(table, [])
        if not rows:
            continue
        for row in rows:
            extra = set(row) - set(types)
            if extra:
                raise ValueError(f"unknown columns for {table}: " + ", ".join(sorted(extra)))
        names = list(types)
        values = ", ".join(f"CAST(:{n} AS {t})" for n, t in types.items())
        conn.execute(
            text(f'INSERT INTO "{schema}"."{table}" (' + ", ".join(f'"{n}"' for n in names) + f") VALUES ({values})"),
            [{n: row.get(n) for n in names} for row in rows],
        )


def load_synthetic_staging(engine: Engine, data: SyntheticSet | None = None, *, flags_as_boolean: bool = False) -> None:
    """Write `data` (default: `default_set()`) to the staging schema of `engine`'s database and commit."""
    with engine.begin() as conn:
        create_staging(conn, default_set() if data is None else data, flags_as_boolean=flags_as_boolean)
