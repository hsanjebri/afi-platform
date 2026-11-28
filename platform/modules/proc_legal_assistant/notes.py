"""Closed catalogue of explanatory notes, and their selection through the agent skeleton.

Every note text is written here, in French, Arabic and English. The model only picks note ids: a round keeps a note
only when the skeleton ends out_of_scope on a route that is one of the round's candidates; `reply.text` is never
read."""
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from modules.agent.contract import AgentReply, AgentRequest, AgentSpec, Route, run
from modules.proc_legal_assistant.models import Label

MAX_NOTES = 2
TASKS = ("proc.legal_assistant_route", "proc.legal_assistant_bind", "proc.legal_assistant_draft")
NONE_ROUTE = "aucune"
NONE_DESCRIPTION = "Aucune autre note n'est utile"
NONE_TEXT = {"fr": "Aucune autre note n'est utile.", "ar": "لا توجد ملاحظة أخرى مفيدة.",
             "en": "No other note is useful."}
SYSTEM_PROMPT = ("Tu aides le personnel des marchés. Choisis la note la plus utile pour la question, "
                 "ou aucune si aucune note n'est utile. Tu ne rédiges rien.")
LEVEL = "confidential"


@dataclass(frozen=True)
class NoteContext:
    sections: frozenset[str] = frozenset()
    flags: frozenset[str] = frozenset()
    committee_undetermined: bool = False
    fictitious_corpus: bool = False
    risk_shown: bool = False
    boundary: bool = False


@dataclass(frozen=True)
class Note:
    id: str
    label: Label
    description_fr: str
    text: dict[str, str]
    applies: Callable[[NoteContext], bool] = field(compare=False)


class NoteSelection(BaseModel):
    ids: list[str] = Field(default_factory=list)
    status: Literal["selected", "none", "unavailable", "not_requested"] = "not_requested"


def _section(*names: str) -> Callable[[NoteContext], bool]:
    return lambda ctx: any(name in ctx.sections for name in names)


NOTES: tuple[Note, ...] = (
    Note("confirm_rules", "recommendation", "Vérifier les règles à confirmer",
         {"fr": "Les règles marquées « à confirmer » doivent être vérifiées dans le texte consolidé avant toute décision.",
          "ar": "يجب التحقق من القواعد المشار إليها بعبارة «تحتاج إلى تأكيد» في النص المدمج قبل أي قرار.",
          "en": "Rules marked “to be confirmed” must be checked in the consolidated text before any decision."},
         lambda ctx: bool({"to_confirm", "inactive"} & ctx.flags)),
    Note("on_bound", "recommendation", "Montant exactement sur une borne",
         {"fr": "Le montant est exactement sur une borne : une personne habilitée doit trancher si la borne est incluse.",
          "ar": "المبلغ يقع تماما على حد: على شخص مخول أن يحسم ما إذا كان الحد مشمولا.",
          "en": "The amount is exactly on a threshold: an authorised person must decide whether the threshold is included."},
         lambda ctx: ctx.boundary),
    Note("estimate_basis", "recommendation", "Base d'estimation comparée aux seuils",
         {"fr": "Comparez aux seuils l'estimation du marché toutes taxes comprises, telle qu'elle figure au dossier.",
          "ar": "قارنوا بالحدود تقدير الصفقة بكل الأداءات كما ورد في الملف.",
          "en": "Compare the tender's estimate, all taxes included, as it appears in the file, with the thresholds."},
         _section("procedure")),
    Note("nature_check", "recommendation", "Contrôle de la nature du marché",
         {"fr": "Vérifiez la nature du marché retenue : elle détermine les seuils comparés.",
          "ar": "تحققوا من طبيعة الصفقة المعتمدة: فهي تحدد الحدود التي تتم المقارنة بها.",
          "en": "Check the tender nature used: it determines the thresholds compared."},
         _section("procedure")),
    Note("committee_open", "recommendation", "Commission non fixée par le catalogue",
         {"fr": "La commission compétente n'est pas fixée par le catalogue : faites-la désigner par le service des marchés.",
          "ar": "اللجنة المختصة غير محددة في الدليل: اطلبوا تعيينها من مصلحة الصفقات.",
          "en": "The competent committee is not set by the catalogue: have the procurement department designate it."},
         lambda ctx: ctx.committee_undetermined),
    Note("fictitious", "internal", "Extraits issus d'un texte fictif",
         {"fr": "Les extraits cités viennent d'un texte fictif de démonstration : ne les utilisez pas comme référence.",
          "ar": "المقاطع المستشهد بها مأخوذة من نص وهمي للعرض: لا تعتمدوها كمرجع.",
          "en": "The quoted excerpts come from a fictitious demonstration text: do not use them as a reference."},
         lambda ctx: ctx.fictitious_corpus),
    Note("read_whole_article", "recommendation", "Lecture de l'article en entier",
         {"fr": "Lisez l'article en entier dans la version citée avant de vous y appuyer.",
          "ar": "اقرأوا الفصل كاملا في النسخة المذكورة قبل الاعتماد عليه.",
          "en": "Read the whole article in the cited version before relying on it."},
         _section("article", "search")),
    Note("search_partial", "recommendation", "Recherche partielle",
         {"fr": "La recherche montre les passages les plus proches de la question et peut en omettre d'autres.",
          "ar": "يعرض البحث المقاطع الأقرب إلى السؤال وقد يغفل مقاطع أخرى.",
          "en": "The search shows the passages closest to the question and may omit others."},
         _section("search")),
    Note("watch_validity", "recommendation", "Suivi de la validité des offres",
         {"fr": "Suivez la fin de validité des offres et anticipez toute demande de prorogation.",
          "ar": "تابعوا نهاية صلوحية العروض واستبقوا أي طلب تمديد.",
          "en": "Track the end of validity of the offers and anticipate any extension request."},
         _section("tender")),
    Note("risk_simulated", "recommendation", "Risque simulé",
         {"fr": "Le risque affiché est simulé à partir des délais passés : il aide à prioriser, il ne décide rien.",
          "ar": "الخطر المعروض محاكى انطلاقا من الآجال السابقة: يساعد على ترتيب الأولويات ولا يقرر شيئا.",
          "en": "The risk shown is simulated from past delays: it helps to prioritise and decides nothing."},
         lambda ctx: ctx.risk_shown),
)
BY_ID = {note.id: note for note in NOTES}


def candidates(ctx: NoteContext) -> list[str]:
    """Ids of the applicable notes, in catalogue order."""
    return [note.id for note in NOTES if note.applies(ctx)]


def build_round_spec(candidate_ids: list[str], lang: str) -> AgentSpec:
    """One fixed-reply route per candidate plus `aucune`; no tool. `lang` is kept for symmetry: replies hold both."""
    routes = [Route(name=i, description=BY_ID[i].description_fr, reply=dict(BY_ID[i].text)) for i in candidate_ids]
    routes.append(Route(name=NONE_ROUTE, description=NONE_DESCRIPTION, reply=dict(NONE_TEXT)))
    route_task, bind_task, draft_task = TASKS
    return AgentSpec(name="assistant_notes", route_task=route_task, bind_task=bind_task, draft_task=draft_task,
                     routes=routes, system_prompt=SYSTEM_PROMPT)


def select_notes(question: str, candidate_ids: list[str], lang: str,
                 runner: Callable[[AgentSpec, AgentRequest], AgentReply] | None = None) -> NoteSelection:
    """At most MAX_NOTES rounds; a round keeps a note only for an out_of_scope reply on one of its candidates."""
    if not candidate_ids:
        return NoteSelection(status="not_requested")
    run_round = runner or run
    remaining = list(dict.fromkeys(candidate_ids))
    chosen: list[str] = []
    ended: Literal["none", "unavailable"] = "none"
    for _ in range(MAX_NOTES):
        if not remaining:
            break
        try:
            reply = run_round(build_round_spec(remaining, lang),
                              AgentRequest(question=question, language=lang, level=LEVEL))
            outcome, route = reply.outcome, reply.route
        except Exception:
            ended = "unavailable"
            break
        if outcome != "out_of_scope":
            ended = "unavailable"
            break
        if route not in remaining:
            break
        chosen.append(route)
        remaining.remove(route)
    if chosen:
        return NoteSelection(ids=chosen, status="selected")
    return NoteSelection(status=ended)
