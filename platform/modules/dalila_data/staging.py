"""Staging layout: the 13 source tables as pgloader writes them into `dalila_data_staging`.

Names are lowercased as pgloader does; `pg_type` is the `information_schema.columns.data_type` that pgloader's default
MySQL cast rules give, plus the load file's one explicit cast (tinyint to smallint). Stage B reads every column as text,
so a wrong guess here only produces a `staging_type_differs` issue, never a failure.
"""
from types import MappingProxyType
from typing import Mapping, NamedTuple

STAGING_SCHEMA = "dalila_data_staging"

# MySQL column type -> staging data_type
MYSQL_TO_STAGING_TYPE: Mapping[str, str] = MappingProxyType({
    "int(n>=10)": "bigint",
    "int(n<10)": "integer",
    "int unsigned": "bigint",
    "bigint": "bigint",
    # pgloader keeps bigint for an auto-increment key and gives numeric to any other unsigned big integer
    "bigint unsigned auto_increment": "bigint",
    "bigint unsigned": "numeric",
    "tinyint": "smallint",
    "decimal": "numeric",
    "varchar": "character varying",
    "text": "text",
    "mediumtext": "text",
    "longtext": "text",
    "date": "date",
    "timestamp": "timestamp with time zone",
})


class StagingColumn(NamedTuple):
    name: str
    pg_type: str


def _table(*columns: tuple[str, str]) -> tuple[StagingColumn, ...]:
    return tuple(StagingColumn(name.lower(), MYSQL_TO_STAGING_TYPE[mysql]) for name, mysql in columns)


_I = "int(n>=10)"   # int(11)
_U = "int unsigned"  # int(10) unsigned
_B = "bigint unsigned auto_increment"  # bigint(20) unsigned auto-increment key
_N = "bigint unsigned"  # bigint(20) unsigned, not a key
_TS = "timestamp"
_VC = "varchar"
_TX = "text"

STAGING_LAYOUT: Mapping[str, tuple[StagingColumn, ...]] = MappingProxyType({
    "chatbot_besoins": _table(
        ("id", _B), ("session_id", _VC), ("promoteur_id", _N), ("nb_questions", _U), ("lieux", _TX),
        ("superficie", _U), ("secteurs", _TX), ("budget", "decimal"), ("questions", _TX), ("analyse", _TX),
        ("analyse_le", _TS), ("analyse_nb", _U), ("langue", _VC), ("derniere_activite", _TS),
        ("created_at", _TS), ("updated_at", _TS)),
    "chatbot_connaissances": _table(
        ("id", _B), ("question", _VC), ("reponse", _TX), ("mots_cles", _VC), ("lang", _VC),
        ("reponse_directe", "tinyint"), ("actif", "tinyint"), ("nb_utilisations", _U), ("source_log_id", _N),
        ("created_by", _N), ("created_at", _TS), ("updated_at", _TS)),
    "chatbot_logs": _table(
        ("id", _B), ("session_id", _VC), ("promoteur_id", _N), ("question", _TX), ("answer", _TX),
        ("lang", _VC), ("provider", _VC), ("success", "tinyint"), ("flagged_as_incomplete", "tinyint"),
        ("traite", "tinyint"), ("avis", "tinyint"), ("avis_commentaire", _VC), ("avis_le", _TS),
        ("created_at", _TS), ("updated_at", _TS)),
    "chatbot_rapports": _table(
        ("id", _B), ("session_id", _VC), ("promoteur_id", _N), ("besoin", _TX), ("donnees", "mediumtext"),
        ("analyse", "mediumtext"), ("langue", _VC), ("created_at", _TS), ("updated_at", _TS)),
    "chatbot_sources": _table(
        ("id", _B), ("source", _VC), ("url", _VC), ("titre", _VC), ("contenu", "mediumtext"),
        ("created_at", _TS), ("updated_at", _TS)),
    "lots": _table(
        ("LOT_ID", _I), ("ZONE_ID", _VC), ("LOT_NUM", _VC), ("LOT_NBR", _I), ("LOT_DOSSIER", _VC),
        ("LOT_SUP_LOTIS", _I), ("LOT_SUP_PIQ", _I), ("LOT_SUP_VENDU", _I), ("LOT_NATURE", _I),
        ("LOT_ETAT_INIT", _I), ("LOT_ETAT", _I), ("LOT_CONTRAT_DATE", "date"), ("LOT_CONTRAT_REF", _VC),
        ("LOT_PROMOTEUR", _VC), ("LOT_INV_ID", _I), ("LOT_PROJET", _VC), ("MAIN_LEVEE", "tinyint"),
        ("MAIN_LEVEE_DATE", "date"), ("LOT_VALID", _I), ("LOT_ETAPE", _I), ("LOT_NUM_OTC", _VC),
        ("LOT_SUP_OTC", _I)),
    "lots_kml": _table(("ZONE_ID", _VC), ("LOT_NUM", _VC), ("LOT_COORDINATES", _TX)),
    "zones": _table(
        ("code_zone", _I), ("zone_libelle_arabe", _VC), ("zone_libelle_francais", _VC), ("gouv_id", _I),
        ("zone_sup_total", _I), ("zone_sup_amenager", _I), ("zone_devReg", _I), ("zone_type", "tinyint"),
        ("niveau_id", _I), ("dirreg_id", _I), ("prixunitaire", _I), ("zone_prix_prive", "decimal"),
        ("zone_prix_taux", "decimal"), ("datecreation", _VC), ("zone_long", _VC), ("zone_lat", _VC),
        ("zone_show", "tinyint"), ("zone_assainie", "tinyint"), ("annee_assainissement", _VC)),
    "zone_commodites": _table(
        ("id", _I), ("code_zone", _I), ("com_id", _I), ("zc_libelle_arabe", _VC), ("zc_libelle_francais", _VC),
        ("zc_distance", "decimal"), ("zc_unite", _VC), ("value", _VC), ("created_at", _TS),
        ("updated_at", _TS)),
    "zone_documents": _table(
        ("id", _B), ("zone_id", _I), ("type", _VC), ("fichier", _VC), ("nom_original", _VC),
        ("created_at", _TS), ("updated_at", _TS)),
    "zone_indicateurs": _table(
        ("id", _B), ("zone_id", _VC), ("emplois_directs", _U), ("created_at", _TS), ("updated_at", _TS)),
    "zone_kml": _table(
        ("id", _B), ("zone_id", _U), ("kml_content", "longtext"), ("created_at", _TS), ("updated_at", _TS)),
    "zone_services": _table(
        ("id", _B), ("code_zone", _I), ("categorie", _VC), ("nom", _VC), ("lat", "decimal"), ("lng", "decimal"),
        ("distance_km", "decimal"), ("source", _VC), ("manuel", "tinyint"), ("created_at", _TS),
        ("updated_at", _TS)),
})
