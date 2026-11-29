"""Route `activity`: may this activity be set up in this zone? Code-only, answered from the zone's confirmed table.

The tool is `dalila_activities.check_activity` (read-only). The model never words a ruling: every sentence below is
written by code, and a table not confirmed by AFI is never stated as a ruling. Clause quotes come from the zone's
documents: they are data, shown verbatim as citation excerpts (capped at 400 characters) and never sent to a model.
"""
from dataclasses import dataclass, field

from pydantic import BaseModel

from modules.dalila_activities.contract import ACTIVITY_QUERY_MAX, ActivityAnswer, check_activity, load_vocabulary
from modules.dalila_assistant.models import MAX_EXCERPT_CHARS, Citation, Focus, ItemBlock, RouteName
from modules.dalila_assistant.routes.base import RouteCall, RouteContext, RouteDefinition, RouteResult
from modules.dalila_conversation.contract import Lang

ELLIPSIS = "…"

NEEDS_ZONE: dict[Lang, str] = {
    "fr": "Dans quelle zone industrielle souhaitez-vous exercer cette activité ? Indiquez la zone, puis reposez la question.",
    "ar": "في أي منطقة صناعية تريد ممارسة هذا النشاط؟ اذكر المنطقة ثم أعد السؤال.",
    "en": "In which industrial zone do you want to carry out this activity? Name the zone, then ask again.",
    "de": "In welcher Industriezone möchten Sie diese Tätigkeit ausüben? Nennen Sie die Zone und fragen Sie erneut.",
    "tr": "Bu faaliyeti hangi sanayi bölgesinde yürütmek istiyorsunuz? Bölgeyi belirtip soruyu yeniden sorun.",
}

NEEDS_ACTIVITY: dict[Lang, str] = {
    "fr": "Nommez l'activité en quelques mots.",
    "ar": "اذكر النشاط في بضع كلمات.",
    "en": "Name the activity in a few words.",
    "de": "Nennen Sie die Tätigkeit in wenigen Worten.",
    "tr": "Faaliyeti birkaç kelimeyle belirtin.",
}

UNAVAILABLE: dict[Lang, str] = {
    "fr": "Le tableau des activités de cette zone ne peut pas être consulté pour le moment. Réessayez plus tard.",
    "ar": "لا يمكن الاطلاع على جدول أنشطة هذه المنطقة حاليا. أعد المحاولة لاحقا.",
    "en": "The activity table of this zone cannot be consulted right now. Please try again later.",
    "de": "Die Tätigkeitstabelle dieser Zone ist derzeit nicht abrufbar. Bitte versuchen Sie es später erneut.",
    "tr": "Bu bölgenin faaliyet tablosuna şu anda erişilemiyor. Lütfen daha sonra tekrar deneyin.",
}

ALLOWED: dict[Lang, str] = {
    "fr": "D'après le cahier des charges de cette zone, l'activité « {activity} » est autorisée.",
    "ar": "حسب كراس الشروط الخاص بهذه المنطقة، نشاط « {activity} » مسموح به.",
    "en": "According to this zone's specifications, the activity “{activity}” is allowed.",
    "de": "Laut Lastenheft dieser Zone ist die Tätigkeit „{activity}“ erlaubt.",
    "tr": "Bu bölgenin şartnamesine göre « {activity} » faaliyetine izin verilmektedir.",
}

FORBIDDEN: dict[Lang, str] = {
    "fr": "D'après le cahier des charges de cette zone, l'activité « {activity} » est interdite.",
    "ar": "حسب كراس الشروط الخاص بهذه المنطقة، نشاط « {activity} » ممنوع.",
    "en": "According to this zone's specifications, the activity “{activity}” is forbidden.",
    "de": "Laut Lastenheft dieser Zone ist die Tätigkeit „{activity}“ verboten.",
    "tr": "Bu bölgenin şartnamesine göre « {activity} » faaliyeti yasaktır.",
}

CONDITIONAL: dict[Lang, str] = {
    "fr": "D'après le cahier des charges de cette zone, l'activité « {activity} » est autorisée sous les conditions suivantes.",
    "ar": "حسب كراس الشروط الخاص بهذه المنطقة، نشاط « {activity} » مسموح به وفق الشروط التالية.",
    "en": "According to this zone's specifications, the activity “{activity}” is allowed under the following conditions.",
    "de": "Laut Lastenheft dieser Zone ist die Tätigkeit „{activity}“ unter den folgenden Bedingungen erlaubt.",
    "tr": "Bu bölgenin şartnamesine göre « {activity} » faaliyetine aşağıdaki koşullarla izin verilmektedir.",
}

CANDIDATES: dict[Lang, str] = {
    "fr": "Je ne sais pas quelle activité vous visez. Précisez parmi celles-ci.",
    "ar": "لم أتعرف على النشاط المقصود. حدد أحد الأنشطة التالية.",
    "en": "I am not sure which activity you mean. Please pick one of these.",
    "de": "Ich weiß nicht genau, welche Tätigkeit Sie meinen. Bitte wählen Sie eine davon.",
    "tr": "Hangi faaliyeti kastettiğinizden emin değilim. Lütfen bunlardan birini seçin.",
}

NOT_IN_VOCABULARY: dict[Lang, str] = {
    "fr": "Activité absente du vocabulaire des activités de l'AFI. Reformulez avec un autre mot.",
    "ar": "هذا النشاط غير موجود في قائمة أنشطة الوكالة. أعد الصياغة بكلمة أخرى.",
    "en": "This activity is not in AFI's activity vocabulary. Please rephrase with another word.",
    "de": "Diese Tätigkeit ist nicht im Tätigkeitsverzeichnis der AFI. Bitte formulieren Sie es anders.",
    "tr": "Bu faaliyet AFI'nin faaliyet listesinde yok. Lütfen başka bir kelimeyle yeniden ifade edin.",
}

NO_CLAUSE: dict[Lang, str] = {
    "fr": "Les documents de cette zone ne contiennent pas de clause sur l'activité « {activity} ». Un conseiller de l'AFI peut vous répondre.",
    "ar": "لا تتضمن وثائق هذه المنطقة بندا يخص نشاط « {activity} ». يمكن لمستشار من الوكالة أن يجيبك.",
    "en": "This zone's documents hold no clause on the activity “{activity}”. An AFI adviser can answer you.",
    "de": "Die Unterlagen dieser Zone enthalten keine Klausel zur Tätigkeit „{activity}“. Ein Berater der AFI kann Ihnen antworten.",
    "tr": "Bu bölgenin belgelerinde « {activity} » faaliyetiyle ilgili bir madde yok. Bir AFI danışmanı size yanıt verebilir.",
}

# Never a ruling: no « autorisé », « interdit », « مسموح », « ممنوع » or their equivalents.
NOT_CONFIRMED: dict[Lang, str] = {
    "fr": "Le tableau des activités de cette zone n'est pas encore confirmé par l'AFI. Un conseiller de l'AFI peut vous renseigner.",
    "ar": "جدول أنشطة هذه المنطقة لم تصادق عليه الوكالة بعد. يمكن لمستشار من الوكالة أن يفيدك.",
    "en": "The activity table of this zone is not yet confirmed by AFI. An AFI adviser can inform you.",
    "de": "Die Tätigkeitstabelle dieser Zone ist von der AFI noch nicht bestätigt. Ein Berater der AFI kann Sie informieren.",
    "tr": "Bu bölgenin faaliyet tablosu henüz AFI tarafından onaylanmadı. Bir AFI danışmanı sizi bilgilendirebilir.",
}

DESCRIPTION_FR = ("Dire si une activité industrielle est autorisée, interdite ou soumise à conditions dans une zone, "
                  "d'après le cahier des charges de la zone.")

PROMPT_HINT: dict[Lang, str] = {
    "fr": "Activité autorisée ou non dans une zone.",
    "ar": "هل النشاط مسموح به في المنطقة.",
    "en": "Whether an activity is allowed in a zone.",
    "de": "Ob eine Tätigkeit in einer Zone erlaubt ist.",
    "tr": "Bir faaliyetin bölgede izinli olup olmadığı.",
}

LANGS: tuple[Lang, ...] = ("fr", "ar", "en", "de", "tr")


def truncate_excerpt(quote: str) -> str:
    """The verbatim quote, cut to at most 400 characters with « … » when it is longer."""
    if len(quote) <= MAX_EXCERPT_CHARS:
        return quote
    return quote[:MAX_EXCERPT_CHARS - len(ELLIPSIS)] + ELLIPSIS


def _labels(activity_ids: list[str]) -> dict[str, dict[Lang, str]]:
    """Activity labels from AFI's vocabulary (French for latin-script languages); the id when it is unavailable."""
    try:
        entries = {e.id: e for e in load_vocabulary().entries}
    except Exception:  # the vocabulary is a convenience for wording: the id still names the activity
        entries = {}
    labels: dict[str, dict[Lang, str]] = {}
    for activity_id in activity_ids:
        entry = entries.get(activity_id)
        fr = entry.label_fr if entry else activity_id
        ar = entry.label_ar if entry else activity_id
        labels[activity_id] = {lang: (ar if lang == "ar" else fr) for lang in LANGS}
    return labels


def _fill(texts: dict[Lang, str], **values: dict[Lang, str]) -> dict[Lang, str]:
    return {lang: texts[lang].format(**{k: v[lang] for k, v in values.items()}) for lang in LANGS}


def _plain(outcome: str, call: RouteCall, texts: dict[Lang, str]) -> RouteResult:
    return RouteResult(outcome=outcome, code_text=dict(texts), focus=Focus(zone_code=call.zone_code))


def _citations(answer: ActivityAnswer) -> list[Citation]:
    return [Citation(kind="zone_document", title=c.file_name, document=c.file_name, page=c.page,
                     excerpt=truncate_excerpt(c.quote), label="contractual")
            for c in answer.citations]


def _with_items(texts: dict[Lang, str], items: dict[Lang, list[str]]) -> dict[Lang, str]:
    return {lang: "\n".join([texts[lang], *(f"- {item}" for item in items[lang])]) for lang in LANGS}


def _result(answer: ActivityAnswer, call: RouteCall, ctx: RouteContext) -> RouteResult:
    """Map the tool's answer to code text in five languages, items in the reply language, and citations."""
    citations = _citations(answer)
    items: dict[Lang, list[str]] = {lang: [] for lang in LANGS}
    names = _labels([answer.activity_id] if answer.activity_id else [])
    activity = names.get(answer.activity_id or "", {lang: answer.query for lang in LANGS})
    if answer.answer == "allowed":
        texts = _fill(ALLOWED, activity=activity)
    elif answer.answer == "forbidden":
        texts = _fill(FORBIDDEN, activity=activity)
    elif answer.answer == "conditional":
        texts = _fill(CONDITIONAL, activity=activity)
        items = {lang: list(answer.conditions) for lang in LANGS}  # clause text, verbatim: data, not translated
    elif answer.answer == "unknown" and answer.candidates:
        texts = dict(CANDIDATES)
        labels = _labels(answer.candidates)
        items = {lang: [labels[c][lang] for c in answer.candidates] for lang in LANGS}
    elif answer.answer == "unknown" and answer.activity_id is None:
        texts = dict(NOT_IN_VOCABULARY)
    elif answer.answer == "unknown":
        texts = _fill(NO_CLAUSE, activity=activity)
    else:  # not_confirmed: never a ruling
        texts = dict(NOT_CONFIRMED)
        citations = []
    no_source = not citations and answer.answer in ("unknown", "not_confirmed")
    return RouteResult(output=answer, outcome="no_written_source" if no_source else "code_answer",
                       blocks=[ItemBlock(text=item) for item in items[ctx.language]], citations=citations,
                       code_text=_with_items(texts, items), focus=Focus(zone_code=call.zone_code))


@dataclass(frozen=True)
class ActivityRoute:
    name: RouteName = "activity"
    description_fr: str = DESCRIPTION_FR
    output_model: type[BaseModel] | None = ActivityAnswer
    opaque_fields: frozenset[str] = frozenset()
    model_words: bool = False
    prompt_hint: dict[Lang, str] = field(default_factory=lambda: dict(PROMPT_HINT))

    def run(self, call: RouteCall, ctx: RouteContext) -> RouteResult:
        if call.zone_code is None:
            return _plain("needs_input", call, NEEDS_ZONE)
        query = call.query.strip()
        if not query or len(query) > ACTIVITY_QUERY_MAX:
            return _plain("needs_input", call, NEEDS_ACTIVITY)
        try:
            answer = check_activity(call.zone_code, query)
        except Exception:  # store or vocabulary down: a code text, never a guess; no document text in any message
            return _plain("unavailable", call, UNAVAILABLE)
        return _result(answer, call, ctx)


DEFINITIONS: dict[RouteName, RouteDefinition] = {"activity": ActivityRoute()}
