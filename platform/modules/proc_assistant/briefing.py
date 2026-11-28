"""The briefing agent: its routes, its eight read-only tools, its task names and its code-written texts.

One route per question type, exactly one tool per route. Every tool returns a `BriefingOutput` whose
`summary` and `items.line` are built by code and opaque to the model. All three tasks run on the local
model only: the tender data is confidential.
"""
from typing import get_args

from pydantic import BaseModel

from modules.agent.contract import AgentSpec, Route, ToolSpec
from modules.proc_assistant import tools
from modules.proc_assistant.contract import RISK_TOPICS, BriefingTopic, ReplyLanguage
from modules.proc_assistant.tools import BriefingOutput, ContextOnly, ExecutionInput, TenderInput, WhatIfInput

# The execution route reads its figures from the context, filled by code from the question (#159)
EXECUTION_CONTEXT = ("language", "exec_progress", "exec_time", "exec_financial", "exec_ref")

ROUTE_TASK = "proc.briefing_route"
BIND_TASK = "proc.briefing_bind"
DRAFT_TASK = "proc.briefing_draft"

# Code-written question of a request that names only a topic (no digit: tools needing a number are
# never reached by a topic alone, see the service).
TOPIC_QUESTIONS: dict[str, dict[str, str]] = {
    "at_risk": {
        "fr": "Quels sont les lots à risque ?",
        "ar": "ما هي الأقساط المعرضة للخطر ؟",
        "en": "Which lots are at risk?",
    },
    "tender": {
        "fr": "Quelle est la situation de ce marché ?",
        "ar": "ما هي وضعية هذه الصفقة ؟",
        "en": "What is the status of this tender?",
    },
    "save_tender": {
        "fr": "Que faire pour sauver ce marché ?",
        "ar": "ماذا يمكن فعله لإنقاذ هذه الصفقة ؟",
        "en": "What can be done to save this tender?",
    },
    "save_all": {
        "fr": "Que faire pour sauver les marchés à risque ?",
        "ar": "ماذا يمكن فعله لإنقاذ الصفقات المعرضة للخطر ؟",
        "en": "What can be done to save the tenders at risk?",
    },
    "schedule": {
        "fr": "Quel est le calendrier des commissions d'évaluation ?",
        "ar": "ما هو جدول لجان التقييم ؟",
        "en": "What is the schedule of the evaluation commissions?",
    },
    "what_if": {
        "fr": "Que se passe-t-il si la durée d'évaluation est réduite ?",
        "ar": "ماذا يحدث إذا قُلّصت مدة التقييم ؟",
        "en": "What happens if the evaluation duration is reduced?",
    },
    "alerts": {
        "fr": "Quelles sont les alertes en cours ?",
        "ar": "ما هي التنبيهات الحالية ؟",
        "en": "What are the current alerts?",
    },
    "portfolio": {
        "fr": "Quel est l'état du portefeuille des marchés ouverts ?",
        "ar": "ما هي حالة محفظة الصفقات المفتوحة ؟",
        "en": "What is the status of the portfolio of open tenders?",
    },
    "execution_status": {
        "fr": "Quelle est la situation d'exécution de ce marché ?",
        "ar": "ما هي وضعية تنفيذ هذه الصفقة ؟",
        "en": "What is the execution status of this tender?",
    },
}

_LINE_LABELS = {
    "summary": {"fr": "Synthèse", "ar": "الخلاصة", "en": "Summary"},
    "items.line": {"fr": "Élément", "ar": "العنصر", "en": "Item"},
}


def _tool(name: str, description: str, func, input_model: type[BaseModel],
          context_params: tuple[str, ...] = ("language",)) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=description,
        input_model=input_model,
        output_model=BriefingOutput,
        func=func,
        level="confidential",
        effect="read",
        context_params=list(context_params),
        opaque_fields=["summary", "items.line"],
        required_fields=["summary", "items.line"],
        labels=_LINE_LABELS,
    )


def _tool_specs() -> dict[str, ToolSpec]:
    return {
        "at_risk": _tool(
            "lots_at_risk",
            "Liste les lots ouverts à risque d'expiration des offres, avec leur risque simulé, leur étape bloquante "
            "et les lots dont le risque ne peut pas être calculé.",
            tools.lots_at_risk, ContextOnly),
        "tender": _tool(
            "tender_status",
            "Donne la situation d'un marché désigné par son numéro : lots, risque simulé, étape bloquante, échéances.",
            tools.tender_status, TenderInput),
        "save_tender": _tool(
            "save_tender_options",
            "Propose les actions possibles pour sauver un marché désigné par son numéro, à confirmer par une personne.",
            tools.save_tender_options, TenderInput),
        "save_all": _tool(
            "save_all_options",
            "Propose les actions possibles pour sauver l'ensemble des marchés à risque, à confirmer par une personne.",
            tools.save_all_options, ContextOnly),
        "schedule": _tool(
            "commission_schedule",
            "Donne le calendrier proposé des commissions d'évaluation des offres.",
            tools.commission_schedule, ContextOnly),
        "what_if": _tool(
            "what_if_evaluation",
            "Simule l'effet d'une durée maximale d'évaluation, donnée en jours, sur le risque des lots.",
            tools.what_if_evaluation, WhatIfInput),
        "alerts": _tool(
            "current_alerts",
            "Liste les alertes en cours sur les échéances des marchés.",
            tools.current_alerts, ContextOnly),
        "portfolio": _tool(
            "open_portfolio",
            "Donne la synthèse du portefeuille des marchés ouverts, par statut.",
            tools.open_portfolio, ContextOnly),
        "execution_status": _tool(
            "execution_status",
            "Analyse l'exécution d'un marché : avancement réalisé comparé au délai consommé, écart, projection, "
            "pénalité plafonnée et pistes ; les chiffres sont lus dans la question par le code.",
            tools.execution_status, ExecutionInput, EXECUTION_CONTEXT),
    }


_ROUTE_DESCRIPTIONS = {
    "at_risk": "Questions sur les marchés ou les lots à risque, en danger, sur le point d'expirer, ou à traiter en premier.",
    "tender": "Questions sur la situation d'un marché précis désigné par son numéro.",
    "save_tender": "Questions sur ce qu'il faut faire pour sauver, débloquer ou rattraper un marché précis désigné par son numéro.",
    "save_all": "Questions sur ce qu'il faut faire pour sauver, débloquer ou rattraper l'ensemble des marchés à risque.",
    "schedule": "Questions sur le calendrier ou la planification des commissions d'évaluation des offres.",
    "what_if": "Questions de simulation : que se passe-t-il si la durée d'évaluation était limitée à un nombre de jours donné.",
    "alerts": "Questions sur les alertes en cours et les échéances signalées.",
    "portfolio": "Questions sur l'état général du portefeuille des marchés ouverts, par statut.",
    "execution_status": ("Questions sur l'exécution d'un marché : avancement réalisé comparé au délai consommé ou "
                         "écoulé, retard d'exécution, ou un marché d'exemple désigné par sa référence."),
}

REMINDER_HELP = {
    "fr": ("La relance n'est préparée que sur demande explicite portant sur l'alerte visée. "
           "Elle reste à l'état de projet à valider par les personnes habilitées, et rien n'est envoyé."),
    "ar": ("لا يُعدّ التذكير إلا بطلب صريح يخص تنبيها محددا. "
           "ويبقى مشروعا يجب أن يصادق عليه شخص ولا يُرسل أي شيء."),
    "en": ("The reminder is prepared only on an explicit request about the alert concerned. "
           "It stays a draft to be validated by the authorised people, and nothing is sent."),
}
DRAFT_FAILED = {
    "fr": "Le projet de relance n'a pas pu être préparé ; rien n'a été créé.",
    "ar": "تعذّر إعداد مشروع التذكير ولم يُنشأ شيء.",
        "en": "The reminder draft could not be prepared; nothing was created.",
}
OUT_OF_SCOPE = {
    "fr": ("Cette question est hors du périmètre de cet assistant : "
           "il présente la situation des marchés, leurs risques, les alertes et les actions possibles."),
    "ar": ("هذا السؤال خارج نطاق هذا المساعد : "
           "فهو يعرض وضعية الصفقات ومخاطرها والتنبيهات والإجراءات الممكنة."),
    "en": ("This question is outside the scope of this assistant: "
           "it presents the status of the tenders, their risks, the alerts and the possible actions."),
}

# Fixed reply of a role outside RISK_READERS asking for risk or a decision-model output (#162): no figure, no tool.
RISK_RESERVED = {
    "fr": ("Les indicateurs de risque et les simulations d'aide à la décision sont réservés aux profils de "
           "planification (direction générale, achats, secrétariat de commission). Je peux répondre sur les "
           "alertes, le portefeuille ou l'exécution des marchés."),
    "ar": ("مؤشرات المخاطر وسيناريوهات المساعدة على القرار مخصصة لأصحاب صفة التخطيط "
           "(الإدارة العامة والمشتريات وكتابة اللجان). يمكنني الجواب عن التنبيهات أو المحفظة أو تنفيذ الصفقات."),
    "en": ("Risk indicators and decision-support simulations are reserved to the planning profiles "
           "(director general, procurement, commission secretariat). I can answer about the alerts, "
           "the portfolio or the execution of tenders."),
}
RISK_RESERVED_ROUTE = "risk_reserved"
_RISK_RESERVED_DESCRIPTION = (
    "Questions sur le risque des marchés ou des lots, les lots à risque, la situation d'un marché précis, "
    "ce qu'il faut faire pour sauver un marché, la simulation d'une durée d'évaluation ou le calendrier des "
    "commissions d'évaluation.")

TEXTS: dict[str, dict[str, str]] = {
    "fallback_header": {
        "fr": "Je n'ai pas pu rédiger une réponse fiable. Voici les éléments établis par le code :",
        "ar": "تعذّر عليّ صياغة جواب موثوق. هذه هي العناصر التي أعدها النظام آليا :",
        "en": "I could not write a reliable answer. Here are the elements established by the code:",
    },
    "needs_input": {
        "fr": "Il manque une information pour répondre : indiquez le numéro du marché ou la durée demandée dans votre question.",
        "ar": "تنقص معلومة للإجابة : اذكروا رقم الصفقة أو المدة المطلوبة في سؤالكم.",
        "en": "Information is missing to answer: state the tender number or the requested duration in your question.",
    },
    "unavailable": {
        "fr": "Le service de réponse est momentanément indisponible. Réessayez plus tard.",
        "ar": "خدمة الإجابة غير متاحة مؤقتا. أعيدوا المحاولة لاحقا.",
        "en": "The answering service is temporarily unavailable. Try again later.",
    },
    "tool_failed": {
        "fr": "Les données des marchés sont indisponibles : je n'ai pas pu répondre à cette question.",
        "ar": "بيانات الصفقات غير متاحة : تعذّر عليّ الجواب عن هذا السؤال.",
        "en": "The tender data is unavailable: I could not answer this question.",
    },
    "refused": {
        "fr": "Cette demande ne peut pas être traitée dans les conditions actuelles.",
        "ar": "لا يمكن معالجة هذا الطلب في الظروف الحالية.",
        "en": "This request cannot be processed under the current conditions.",
    },
    "fact_label": {
        "fr": "Élément",
        "ar": "العنصر",
        "en": "Item",
    },
}

_PROMPT_FR = (
    "Tu es l'assistant de synthèse du Directeur Général pour le suivi des marchés publics. "
    "Les lignes et la synthèse sont fournies par des jetons : tu écris uniquement les mots autour. "
    "Place chaque jeton une seule fois, sans le modifier. "
    "N'écris jamais de nombre, de compte, d'unité, ni de quantité en toutes lettres. "
    "N'écris jamais « un » ou « une » devant une chose comptée. "
    "N'écris jamais un mot comme « plusieurs », « tous », « aucun » ou « chaque ». "
    "N'écris jamais un mot entre deux jetons : sépare-les par un retour à la ligne. "
    "Les comptes sont dans le jeton de synthèse : ne les répète pas. "
    "Les risques sont simulés : ne les appelle jamais mesurés ni constatés. "
    "Tu prépares, une personne décide : ne décide, n'approuve et n'annonce rien."
)
_PROMPT_AR = (
    "أنت مساعد المدير العام لتلخيص وضعية الصفقات العمومية. "
    "الأسطر والخلاصة تصلك في شكل رموز : اكتب الكلمات المحيطة بها فقط. "
    "ضع كل رمز مرة واحدة دون تغييره. "
    "لا تكتب أبدا رقما ولا عددا ولا وحدة ولا كمية بالحروف. "
    "لا تكتب كلمة تدل على الكثرة أو الشمول مثل بعض أو كل أو جميع. "
    "لا تكتب كلمة بين رمزين : افصل بينهما بسطر جديد. "
    "الأعداد موجودة في رمز الخلاصة فلا تكررها. "
    "المخاطر محاكاة : لا تسمّها أبدا مقاسة ولا مثبتة. "
    "أنت تُعدّ وشخص يقرّر : لا تقرّر ولا تعتمد ولا تعلن شيئا."
)
_PROMPT_EN = (
    "You are the Director General's summary assistant for the follow-up of public tenders. "
    "The lines and the summary are provided as tokens: you write only the words around them. "
    "Place each token once, without changing it. "
    "Never write a number, a count, a unit or a quantity in words. "
    "Never write \"a\", \"an\" or \"one\" before a counted thing. "
    "Never write a word like \"several\", \"all\", \"none\", \"each\", \"some\" or \"many\". "
    "Never write a word between two tokens: separate them with a line break. "
    "The counts are in the summary token: do not repeat them. "
    "The risks are simulated: never call them measured or observed. "
    "You prepare, a person decides: do not decide, approve or announce anything."
)
_PROMPT_AEB = (
    " اكتب الجواب بالدارجة التونسية بالحروف العربية، وبجمل قصيرة."
)

_ROUTE_ORDER = tuple(get_args(BriefingTopic))


def _system_prompt(reply_language: str) -> str:
    if reply_language == "fr":
        return _PROMPT_FR
    if reply_language == "ar":
        return _PROMPT_AR
    if reply_language == "en":
        return _PROMPT_EN
    if reply_language == "aeb":
        return _PROMPT_AR + _PROMPT_AEB
    raise ValueError("unknown reply language")


def build_spec(reply_language: ReplyLanguage, topic: BriefingTopic | None = None, *,
               can_read_risk: bool = False) -> AgentSpec:
    """The briefing agent. `reply_language` is `fr`, `ar`, `en` or `aeb` (Tunisian prompt, graph language `ar`).
    With a `topic`, the spec holds only that route, so code routes without a model.

    `can_read_risk` is False by default (fail closed): the six risk and decision-model routes and tools are then
    left out, and a question or topic about them reaches the fixed `risk_reserved` reply instead (#162)."""
    if reply_language not in get_args(ReplyLanguage):
        raise ValueError("unknown reply language")
    if topic is not None and topic not in _ROUTE_ORDER:
        raise ValueError("unknown topic")
    specs = _tool_specs()
    reserved = Route(name=RISK_RESERVED_ROUTE, description=_RISK_RESERVED_DESCRIPTION, reply=RISK_RESERVED)
    if can_read_risk:
        topics = [topic] if topic is not None else list(_ROUTE_ORDER)
        routes = [Route(name=t, description=_ROUTE_DESCRIPTIONS[t], tools=[specs[t].name]) for t in topics]
    elif topic in RISK_TOPICS:
        topics, routes = [], [reserved]
    else:
        topics = [topic] if topic is not None else [t for t in _ROUTE_ORDER if t not in RISK_TOPICS]
        routes = [Route(name=t, description=_ROUTE_DESCRIPTIONS[t], tools=[specs[t].name]) for t in topics]
        if topic is None:
            routes.append(reserved)
    if topic is None:
        routes.append(Route(
            name="reminder_help",
            description="Demandes de préparation d'une relance ou d'un rappel pour une alerte.",
            reply=REMINDER_HELP))
        routes.append(Route(
            name="out_of_scope",
            description="Toute autre question, sans rapport avec le suivi des marchés.",
            reply=OUT_OF_SCOPE))
    return AgentSpec(
        name="briefing",
        route_task=ROUTE_TASK,
        bind_task=BIND_TASK,
        draft_task=DRAFT_TASK,
        routes=routes,
        tools=[specs[t] for t in topics],
        system_prompt=_system_prompt(reply_language),
        max_redrafts=1,
        texts=TEXTS,
    )
