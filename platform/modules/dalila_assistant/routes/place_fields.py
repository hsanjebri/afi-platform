"""The closed allowlist of place facts a visitor may see: exactly what the public project study PDF prints.

`dalila_study` composes that PDF from the same `dalila_tools` sheets (`service._compose`, drawn by `render._Page`).
The fields it prints, and therefore the only fields copied here, are:

- zone (`ZoneSheet`): `code`, `name_fr`, `name_ar` (dropped together when either fails the publication filter),
  `area_total`, `area_to_develop`, `created_year`, `sanitized`, `sanitation_year`, `lot_count`, `direct_jobs`;
- lot (`LotSheet.lot`): `lot_number` (dropped when it fails the publication filter) and `area`. The study prints
  the database `lot_id` where a number is missing; here people never see it (it stays in focus, keys and links);
- proximity (`ProximityResult.kinds`, the same recorded rows as `ZoneSheet.proximity`): `kind` and `nearest_km`,
  for `port`, `airport` and `station` only;
- services (`ZoneSheet.services`, or `LotSheet.services` for a lot): the `category` when `known_category` (else the
  neutral key `other`, never the slug), and the `recorded` km, else the `straight_line` km, else unknown;
- amenities (`ZoneSheet.amenities`): the `kind` slug, only when it is a known configured kind that has a label.

Nothing else is ever copied: no price, no raw code, no facility or service name, no document, no source row.
Each output model is built field by field from that list, never from a dump of a sheet.
"""
import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from modules.dalila_assistant.models import MAX_FOCUS_LOTS, MAX_TABLE_ROWS, TableBlock
from modules.dalila_conversation.contract import Lang
from modules.dalila_tools.contract import (
    KindProximity, LotFacts, LotSheet, ProximityResult, ServiceLine, ZoneSheet)
from modules.guards.contract import GuardsError, redact_personal_data

ZONE_FIELDS: tuple[str, ...] = (
    "code", "name_fr", "name_ar", "area_total", "area_to_develop", "created_year", "sanitized", "sanitation_year",
    "lot_count", "direct_jobs")
LOT_FIELDS: tuple[str, ...] = ("lot_number", "area")
PROXIMITY_KINDS: tuple[str, ...] = ("port", "airport", "station")
MIN_DIGIT_RUN = 6
_BIDI_CONTROLS = re.compile("[‎‏‪-‮⁦-⁩]")
_RUN_SEPARATORS = frozenset(".-/()")
_TENTH = Decimal("0.1")

NeedsInputReason = Literal["unknown_zone", "unknown_lot", "no_zone", "no_lot", "need_two_lots", "too_many_lots",
                           "no_ranked_list", "no_next_lot"]
UnavailableReason = Literal["not_imported", "data_changed"]


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class PlaceZone(_Out):
    code: int
    name_fr: str | None = None
    name_ar: str | None = None
    name_masked: bool = False
    area_total: int | None = None
    area_to_develop: int | None = None
    created_year: int | None = None
    sanitized: bool
    sanitation_year: int | None = None
    lot_count: int = Field(ge=0)
    direct_jobs: int | None = None


class PlaceLot(_Out):
    """A lot as a person reads it: AFI's lot number, never the database id (that stays in focus and keys)."""
    lot_number: str | None = None
    number_masked: bool = False
    area: int | None = None


class PlaceDistance(_Out):
    key: str
    km: Decimal | None = None
    basis: Literal["recorded", "straight_line", "unknown"]


class ZoneFactsOutput(_Out):
    zone: PlaceZone
    proximity: list[PlaceDistance] = Field(default_factory=list)
    services: list[PlaceDistance] = Field(default_factory=list)
    amenities: list[str] = Field(default_factory=list)


class LotFactsOutput(_Out):
    lot: PlaceLot
    zone: PlaceZone
    proximity: list[PlaceDistance] = Field(default_factory=list)
    services: list[PlaceDistance] = Field(default_factory=list)
    amenities: list[str] = Field(default_factory=list)


class LotComparisonOutput(_Out):
    lots: list[LotFactsOutput] = Field(min_length=1, max_length=MAX_FOCUS_LOTS)


class PlaceNeedsInput(_Out):
    """Why a place route could not answer; the reply is code text only."""
    reason: NeedsInputReason


class PlaceUnavailable(_Out):
    reason: UnavailableReason


# ---- publication filter (the same rule as the study PDF) -------------------------------------------------------

def _longest_digit_run(value: str) -> int:
    best = run = 0
    for char in value:
        if char.isdecimal():
            run += 1
            best = max(best, run)
        elif char.isspace() or char in _RUN_SEPARATORS or (char == "+" and run == 0):
            continue
        else:
            run = 0
    return best


def publishable(value: str) -> bool:
    """True when a copied name may be shown: no run of six digits and the guards scan finds nothing.
    A guards failure withholds the name (the code stands in)."""
    if _longest_digit_run(value) >= MIN_DIGIT_RUN:
        return False
    try:
        return not redact_personal_data(value).removed
    except GuardsError:
        return False


def _clean(value: str | None) -> str | None:
    return None if value is None else _BIDI_CONTROLS.sub("", value)


def _publish_names(fr: str | None, ar: str | None) -> tuple[str | None, str | None, bool]:
    names = (_clean(fr), _clean(ar))
    if all(name is None or publishable(name) for name in names):
        return names[0], names[1], False
    return None, None, True


# ---- building the allowlisted models, field by field -----------------------------------------------------------

def place_zone(sheet: ZoneSheet) -> PlaceZone:
    name_fr, name_ar, masked = _publish_names(sheet.name_fr, sheet.name_ar)
    return PlaceZone(
        code=sheet.code, name_fr=name_fr, name_ar=name_ar, name_masked=masked, area_total=sheet.area_total,
        area_to_develop=sheet.area_to_develop, created_year=sheet.created_year, sanitized=sheet.sanitized,
        sanitation_year=sheet.sanitation_year, lot_count=sheet.lot_count, direct_jobs=sheet.direct_jobs)


def place_lot(sheet: LotSheet) -> PlaceLot:
    return lot_of(sheet.lot)


def lot_of(facts: LotFacts) -> PlaceLot:
    """The person-facing lot from the tools' lot facts: AFI's lot number through the publication filter."""
    number = _clean(facts.lot_number)
    masked = number is not None and not publishable(number)
    return PlaceLot(lot_number=None if masked else number, number_masked=masked, area=facts.area)


def lot_zone_name(facts: LotFacts, lang: Lang) -> str:
    """The lot's zone name from the lot facts, as `zone_display` writes it; the zone code when no name may be shown."""
    if facts.zone_code is None:
        return LABELS["unknown"][lang]
    name_fr, name_ar, masked = _publish_names(facts.zone_name_fr, facts.zone_name_ar)
    zone = PlaceZone(code=facts.zone_code, name_fr=name_fr, name_ar=name_ar, name_masked=masked, sanitized=False,
                     lot_count=0)
    return zone_display(zone, lang)


def lot_label(facts: LotFacts, lang: Lang, *, with_zone: bool = False) -> str:
    """« Lot 05 », or « Lot 05 — Zone Nord » when the number alone is ambiguous. Never the database id."""
    lot = lot_of(facts)
    if lot.number_masked or lot.lot_number is None:
        title = lot_display(lot, lang)
    else:
        title = LABELS["lot_number_of"][lang].format(number=lot.lot_number)
    return f"{title} — {lot_zone_name(facts, lang)}" if with_zone else title


_NUMBER_NOISE = re.compile(r"[\s\-_/.]+")


def lot_number_key(value: str) -> str:
    """A lot number as compared: casefolded, without spaces or separators, digit runs without leading zeros
    (« 05 », « 5 » and « ٥ » are the same lot number; « A1 » and « a-1 » too)."""
    folded = _NUMBER_NOISE.sub("", unicodedata.normalize("NFKC", value).casefold())
    return re.sub(r"\d+", lambda m: str(int(m.group())), folded)


def proximity(kinds: list[KindProximity]) -> list[PlaceDistance]:
    by_kind = {item.kind: item for item in kinds}
    result = []
    for kind in PROXIMITY_KINDS:
        item = by_kind.get(kind)
        if item is not None and item.nearest_km is not None:
            result.append(PlaceDistance(key=kind, km=item.nearest_km, basis="recorded"))
        else:
            result.append(PlaceDistance(key=kind, basis="unknown"))
    return result


def services(lines: list[ServiceLine]) -> list[PlaceDistance]:
    result = []
    for line in lines:
        key = line.category if line.known_category and line.category in CATEGORY_LABELS else "other"
        if line.recorded.status == "known" and line.recorded.km is not None:
            result.append(PlaceDistance(key=key, km=line.recorded.km, basis="recorded"))
        elif line.straight_line.status == "known" and line.straight_line.km is not None:
            result.append(PlaceDistance(key=key, km=line.straight_line.km, basis="straight_line"))
        else:
            result.append(PlaceDistance(key=key, basis="unknown"))
    order = {key: i for i, key in enumerate(CATEGORY_LABELS)}
    return sorted(result, key=lambda d: (order[d.key], d.km if d.km is not None else Decimal("1e9")))


def amenities(sheet: ZoneSheet, known_kinds: set[str]) -> list[str]:
    present = {line.kind for line in sheet.amenities if line.kind in known_kinds}
    return [kind for kind in KIND_LABELS if kind in present]


def zone_facts(sheet: ZoneSheet, found: ProximityResult, known_kinds: set[str]) -> ZoneFactsOutput:
    return ZoneFactsOutput(zone=place_zone(sheet), proximity=proximity(found.kinds), services=services(sheet.services),
                           amenities=amenities(sheet, known_kinds))


def lot_facts(sheet: LotSheet, kinds: list[KindProximity], known_kinds: set[str]) -> LotFactsOutput:
    return LotFactsOutput(lot=place_lot(sheet), zone=place_zone(sheet.zone), proximity=proximity(kinds),
                          services=services(sheet.services), amenities=amenities(sheet.zone, known_kinds))


# ---- labels (code-written, every reply language) ---------------------------------------------------------------

LABELS: dict[str, dict[Lang, str]] = {
    "field": {"fr": "Information", "ar": "المعلومة", "en": "Item", "de": "Angabe", "tr": "Bilgi"},
    "value": {"fr": "Valeur", "ar": "القيمة", "en": "Value", "de": "Wert", "tr": "Değer"},
    "zone_name": {"fr": "Zone", "ar": "المنطقة", "en": "Area", "de": "Gebiet", "tr": "Bölge"},
    "area_total": {"fr": "Superficie totale (m²)", "ar": "المساحة الجملية (م²)", "en": "Total area (m²)",
                   "de": "Gesamtfläche (m²)", "tr": "Toplam alan (m²)"},
    "area_to_develop": {"fr": "Superficie à aménager (m²)", "ar": "المساحة المزمع تهيئتها (م²)",
                        "en": "Area to develop (m²)", "de": "Zu erschließende Fläche (m²)",
                        "tr": "Geliştirilecek alan (m²)"},
    "created_year": {"fr": "Année de création", "ar": "سنة الإحداث", "en": "Year created", "de": "Gründungsjahr",
                     "tr": "Kuruluş yılı"},
    "sanitized": {"fr": "Assainie", "ar": "مهيأة للتطهير", "en": "Sanitised", "de": "Abwasser angeschlossen",
                  "tr": "Kanalizasyon var"},
    "sanitation_year": {"fr": "Année d'assainissement", "ar": "سنة التطهير", "en": "Sanitation year",
                        "de": "Jahr des Abwasseranschlusses", "tr": "Kanalizasyon yılı"},
    "lot_count": {"fr": "Nombre de lots", "ar": "عدد القطع", "en": "Number of plots", "de": "Anzahl der Parzellen",
                  "tr": "Parsel sayısı"},
    "direct_jobs": {"fr": "Emplois directs", "ar": "مواطن الشغل المباشرة", "en": "Direct jobs",
                    "de": "Direkte Arbeitsplätze", "tr": "Doğrudan istihdam"},
    "lot_number": {"fr": "Numéro du lot", "ar": "رقم القطعة", "en": "Plot number", "de": "Parzellennummer",
                   "tr": "Parsel numarası"},
    "lot_area": {"fr": "Superficie du lot (m²)", "ar": "مساحة القطعة (م²)", "en": "Plot area (m²)",
                 "de": "Parzellenfläche (m²)", "tr": "Parsel alanı (m²)"},
    "amenities": {"fr": "Équipements de la zone", "ar": "تجهيزات المنطقة", "en": "Area facilities",
                  "de": "Ausstattung des Gebiets", "tr": "Bölge altyapısı"},
    "zone_code": {"fr": "Zone {code}", "ar": "المنطقة {code}", "en": "Zone {code}", "de": "Gebiet {code}",
                  "tr": "Bölge {code}"},
    "lot_number_of": {"fr": "Lot {number}", "ar": "القطعة {number}", "en": "Plot {number}",
                      "de": "Parzelle {number}", "tr": "Parsel {number}"},
    "lot_unnumbered": {"fr": "Lot sans numéro", "ar": "قطعة دون رقم", "en": "Unnumbered plot",
                       "de": "Parzelle ohne Nummer", "tr": "Numarasız parsel"},
    "lot_number_unavailable": {"fr": "numéro indisponible", "ar": "الرقم غير متوفر", "en": "number unavailable",
                               "de": "Nummer nicht verfügbar", "tr": "numara mevcut değil"},
    "lot_masked": {"fr": "Lot (numéro masqué)", "ar": "القطعة (الرقم محجوب)", "en": "Plot (number withheld)",
                   "de": "Parzelle (Nummer verborgen)", "tr": "Parsel (numara gizlendi)"},
    "name_masked": {"fr": "nom masqué", "ar": "الاسم محجوب", "en": "name withheld", "de": "Name verborgen",
                    "tr": "ad gizlendi"},
    "unit_km": {"fr": "km", "ar": "كم", "en": "km", "de": "km", "tr": "km"},
    "straight_line": {"fr": "à vol d'oiseau", "ar": "على خط مستقيم", "en": "as the crow flies", "de": "Luftlinie",
                      "tr": "kuş uçuşu"},
    "yes": {"fr": "oui", "ar": "نعم", "en": "yes", "de": "ja", "tr": "evet"},
    "no": {"fr": "non", "ar": "لا", "en": "no", "de": "nein", "tr": "hayır"},
    "unknown": {"fr": "inconnue", "ar": "غير معروفة", "en": "unknown", "de": "unbekannt", "tr": "bilinmiyor"},
    "none_recorded": {"fr": "aucune donnée enregistrée", "ar": "لا توجد بيانات مسجلة", "en": "none recorded",
                      "de": "keine Angaben erfasst", "tr": "kayıtlı veri yok"},
}

CATEGORY_LABELS: dict[str, dict[Lang, str]] = {
    "bank": {"fr": "Banque", "ar": "بنك", "en": "Bank", "de": "Bank", "tr": "Banka"},
    "clinique": {"fr": "Clinique", "ar": "مصحة", "en": "Private clinic", "de": "Privatklinik", "tr": "Özel klinik"},
    "college": {"fr": "Collège", "ar": "معهد إعدادي", "en": "Middle school", "de": "Mittelschule", "tr": "Ortaokul"},
    "ecole": {"fr": "École", "ar": "مدرسة", "en": "School", "de": "Schule", "tr": "Okul"},
    "faculte": {"fr": "Faculté", "ar": "كلية", "en": "University faculty", "de": "Fakultät", "tr": "Fakülte"},
    "hospital": {"fr": "Hôpital", "ar": "مستشفى", "en": "Hospital", "de": "Krankenhaus", "tr": "Hastane"},
    "hotel": {"fr": "Hôtel", "ar": "نزل", "en": "Hotel", "de": "Hotel", "tr": "Otel"},
    "lycee": {"fr": "Lycée", "ar": "معهد ثانوي", "en": "High school", "de": "Gymnasium", "tr": "Lise"},
    "parking": {"fr": "Parking", "ar": "موقف سيارات", "en": "Car park", "de": "Parkplatz", "tr": "Otopark"},
    "poste": {"fr": "Bureau de poste", "ar": "مكتب بريد", "en": "Post office", "de": "Postamt", "tr": "Postane"},
    "restaurant": {"fr": "Restaurant", "ar": "مطعم", "en": "Restaurant", "de": "Restaurant", "tr": "Restoran"},
    "other": {"fr": "Autre service", "ar": "خدمة أخرى", "en": "Other service", "de": "Andere Dienstleistung",
              "tr": "Diğer hizmet"},
}

KIND_LABELS: dict[str, dict[Lang, str]] = {
    "airport": {"fr": "Aéroport", "ar": "مطار", "en": "Airport", "de": "Flughafen", "tr": "Havalimanı"},
    "port": {"fr": "Port", "ar": "ميناء", "en": "Port", "de": "Hafen", "tr": "Liman"},
    "station": {"fr": "Gare ferroviaire", "ar": "محطة قطار", "en": "Railway station", "de": "Bahnhof",
                "tr": "Tren istasyonu"},
    "motorway": {"fr": "Autoroute", "ar": "طريق سيارة", "en": "Motorway", "de": "Autobahn", "tr": "Otoyol"},
    "main_road": {"fr": "Route principale", "ar": "طريق رئيسية", "en": "Main road", "de": "Hauptstraße",
                  "tr": "Ana yol"},
    "electricity": {"fr": "Électricité", "ar": "كهرباء", "en": "Electricity", "de": "Strom", "tr": "Elektrik"},
    "drinking_water": {"fr": "Eau potable", "ar": "ماء صالح للشرب", "en": "Drinking water", "de": "Trinkwasser",
                       "tr": "İçme suyu"},
    "natural_gas": {"fr": "Gaz naturel", "ar": "غاز طبيعي", "en": "Natural gas", "de": "Erdgas", "tr": "Doğal gaz"},
    "maintenance": {"fr": "Maintenance", "ar": "صيانة", "en": "Maintenance", "de": "Wartung", "tr": "Bakım"},
    "telephone": {"fr": "Téléphone", "ar": "هاتف", "en": "Telephone", "de": "Telefon", "tr": "Telefon"},
    "sanitation": {"fr": "Assainissement", "ar": "تطهير", "en": "Sanitation", "de": "Abwasser", "tr": "Kanalizasyon"},
}


def _has_arabic(text: str) -> bool:
    return any("؀" <= ch <= "ۿ" for ch in text)


def format_km(km: Decimal, lang: Lang) -> str:
    """One decimal, rounded half up; a decimal comma in French and German, a point otherwise."""
    text = format(km.quantize(_TENTH, rounding=ROUND_HALF_UP), "f")
    return text.replace(".", ",") if lang in ("fr", "de") else text


def _optional(value: int | None, lang: Lang) -> str:
    return LABELS["unknown"][lang] if value is None else str(value)


def distance_text(item: PlaceDistance, lang: Lang) -> str:
    if item.km is None:
        return LABELS["unknown"][lang]
    text = f"{format_km(item.km, lang)} {LABELS['unit_km'][lang]}"
    return f"{text} ({LABELS['straight_line'][lang]})" if item.basis == "straight_line" else text


def zone_display(zone: PlaceZone, lang: Lang) -> str:
    """The zone's name in this language, as the study prints it; the code stands in when no name may be shown."""
    if not zone.name_masked:
        if lang == "ar" and (zone.name_ar or zone.name_fr):
            return zone.name_ar or zone.name_fr or ""
        if lang != "ar" and zone.name_fr and not _has_arabic(zone.name_fr):
            return zone.name_fr
    text = LABELS["zone_code"][lang].format(code=zone.code)
    return f"{text} ({LABELS['name_masked'][lang]})" if zone.name_masked else text


def lot_display(lot: PlaceLot, lang: Lang) -> str:
    """AFI's lot number; never the database id."""
    if lot.number_masked:
        return LABELS["lot_masked"][lang]
    if lot.lot_number is None:
        return LABELS["lot_unnumbered"][lang]
    return lot.lot_number


def lot_title(item: "LotFactsOutput", lang: Lang, *, with_zone: bool = False) -> str:
    """« Lot 05 », with the zone when the number alone is ambiguous."""
    if item.lot.number_masked or item.lot.lot_number is None:
        title = lot_display(item.lot, lang)
    else:
        title = LABELS["lot_number_of"][lang].format(number=item.lot.lot_number)
    return f"{title} — {zone_display(item.zone, lang)}" if with_zone else title


def _zone_rows(zone: PlaceZone, lang: Lang, *, every_row: bool = False) -> list[list[str]]:
    """The zone's rows; `every_row` keeps the sanitation year row even when none is recorded (comparison)."""
    rows = [
        [LABELS["zone_name"][lang], zone_display(zone, lang)],
        [LABELS["area_total"][lang], _optional(zone.area_total, lang)],
        [LABELS["area_to_develop"][lang], _optional(zone.area_to_develop, lang)],
        [LABELS["created_year"][lang], _optional(zone.created_year, lang)],
        [LABELS["sanitized"][lang], LABELS["yes" if zone.sanitized else "no"][lang]],
    ]
    if zone.sanitation_year is not None or every_row:
        rows.append([LABELS["sanitation_year"][lang], _optional(zone.sanitation_year, lang)])
    rows.append([LABELS["lot_count"][lang], str(zone.lot_count)])
    rows.append([LABELS["direct_jobs"][lang], _optional(zone.direct_jobs, lang)])
    return rows


def _place_rows(
    zone: PlaceZone, near: list[PlaceDistance], service_list: list[PlaceDistance], kinds: list[str], lang: Lang,
) -> list[list[str]]:
    rows = _zone_rows(zone, lang)
    rows += [[KIND_LABELS[item.key][lang], distance_text(item, lang)] for item in near]
    names = ", ".join(KIND_LABELS[kind][lang] for kind in kinds) or LABELS["none_recorded"][lang]
    rows.append([LABELS["amenities"][lang], names])
    rows += [[CATEGORY_LABELS[item.key][lang], distance_text(item, lang)] for item in service_list]
    return rows[:MAX_TABLE_ROWS]


def _header(lang: Lang) -> list[str]:
    return [LABELS["field"][lang], LABELS["value"][lang]]


def zone_table(output: ZoneFactsOutput, lang: Lang) -> TableBlock:
    rows = _place_rows(output.zone, output.proximity, output.services, output.amenities, lang)
    return TableBlock(columns=_header(lang), rows=rows)


def lot_table(output: LotFactsOutput, lang: Lang) -> TableBlock:
    rows = [[LABELS["lot_number"][lang], lot_display(output.lot, lang)],
            [LABELS["lot_area"][lang], _optional(output.lot.area, lang)]]
    rows += _place_rows(output.zone, output.proximity, output.services, output.amenities, lang)
    return TableBlock(columns=_header(lang), rows=rows[:MAX_TABLE_ROWS])


def comparison_table(output: LotComparisonOutput, lang: Lang) -> TableBlock:
    """One column per lot; the rows every lot has (no per-lot service list, which differs from lot to lot)."""
    titles = [lot_title(item, lang) for item in output.lots]
    ambiguous = len(set(titles)) < len(titles)
    columns = [LABELS["field"][lang]] + [lot_title(item, lang, with_zone=ambiguous) for item in output.lots]
    per_lot = []
    for item in output.lots:
        cells = [lot_display(item.lot, lang), _optional(item.lot.area, lang)]
        cells += [row[1] for row in _zone_rows(item.zone, lang, every_row=True)]
        cells += [distance_text(near, lang) for near in item.proximity]
        per_lot.append(cells)
    labels = [LABELS["lot_number"][lang], LABELS["lot_area"][lang]]
    labels += [row[0] for row in _zone_rows(output.lots[0].zone, lang, every_row=True)]
    labels += [KIND_LABELS[kind][lang] for kind in PROXIMITY_KINDS]
    rows = [[label, *(cells[i] for cells in per_lot)] for i, label in enumerate(labels)]
    return TableBlock(columns=columns, rows=rows[:MAX_TABLE_ROWS])

