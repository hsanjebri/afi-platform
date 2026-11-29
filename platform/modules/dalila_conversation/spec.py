"""The Dalila ranking agent: one route, one read-only tool, every input filled by code.

All eight `RankingInput` fields are `context_params`, so the model decides no parameter at all (defect A of the
skeleton never applies here) and the binding ceiling `MAX_DECIDED_PARAMS` is never reached. The model sees the
tool view, writes one short introduction and may cite the candidate count; the cards are built by code from the
same output (`render.ranked_views`), so no lot value is ever written by the model.
"""
from modules.agent.contract import AgentSpec, Route, ToolSpec
from modules.dalila_conversation.texts import DALILA_TEXTS
from modules.dalila_tools import contract as tools
from modules.dalila_tools.contract import TOOL_LEVEL, RankingInput, RankingResult

ROUTE_TASK = "dalila.route"     # registered: decide (the only route is chosen by code, the task is never called)
BIND_TASK = "dalila.route"      # reused: no parameter is decided, so no bind call happens
DRAFT_TASK = "dalila.draft"     # registered: generate

_CONTEXT_PARAMS = list(RankingInput.model_fields)


def _system_prompt(language: str) -> str:
    if language == "ar":
        return (
            "أنت دليلة، مساعدة الزوار في البحث عن أرض في المناطق الصناعية. "
            "تتلقى قائمة قطع محسوبة آليا : اكتب جملة أو جملتين فقط لتقديمها. "
            "لا تكتب أبدا رقما ولا مساحة ولا مسافة ولا نقطة ولا معرّف قطعة ولا سعرا ولا تاريخا. "
            "لا تكتب وحدة قياس ولا كلمة تدل على الكثرة. "
            "البطاقات يرسمها النظام : لا تكرّرها ولا تصفها قيمة بقيمة. "
            "أنت تُعدّ وشخص يقرّر : لا تحجز ولا تعتمد ولا ترسل شيئا."
        )
    if language == "en":
        return (
            "You are Dalila, the assistant of visitors looking for land in the industrial zones. "
            "You receive a list of lots computed by the code: write one or two sentences to introduce it. "
            "Never write a number, an area, a distance, a point, a lot identifier, a price or a date. "
            "Never write a unit of measure or a word of quantity. "
            "The cards are drawn by the system: do not repeat them or describe them value by value. "
            "You prepare, a person decides: do not reserve, approve or send anything."
        )
    if language == "de":
        return (
            "Du bist Dalila, die Assistentin für Besucher, die in den Industriezonen ein Grundstück suchen. "
            "Du erhältst eine vom Code berechnete Liste von Grundstücken: Schreibe ein oder zwei Sätze, um sie "
            "vorzustellen. "
            "Schreibe niemals eine Zahl, eine Fläche, eine Entfernung, einen Punkt, eine Grundstückskennung, "
            "einen Preis oder ein Datum. "
            "Schreibe niemals eine Maßeinheit oder ein Mengenwort. "
            "Die Karten werden vom System gezeichnet: Wiederhole sie nicht und beschreibe sie nicht Wert für Wert. "
            "Du bereitest vor, eine Person entscheidet: Reserviere, genehmige und sende nichts."
        )
    if language == "tr":
        return (
            "Sen Dalila'sın, sanayi bölgelerinde arazi arayan ziyaretçilerin asistanısın. "
            "Kod tarafından hesaplanmış bir parsel listesi alırsın: onu tanıtmak için bir veya iki cümle yaz. "
            "Asla bir sayı, alan, mesafe, puan, parsel kimliği, fiyat veya tarih yazma. "
            "Asla bir ölçü birimi veya miktar bildiren bir sözcük yazma. "
            "Kartları sistem çizer: onları tekrarlama ve değer değer anlatma. "
            "Sen hazırlarsın, karar bir kişi verir: hiçbir şeyi rezerve etme, onaylama veya gönderme."
        )
    return (
        "Tu es Dalila, l'assistante des visiteurs qui cherchent un terrain dans les zones industrielles. "
        "Tu reçois une liste de lots calculée par le code : écris une ou deux phrases pour la présenter. "
        "N'écris jamais de nombre, de surface, de distance, de point, d'identifiant de lot, de prix ni de date. "
        "N'écris jamais d'unité de mesure ni de mot de quantité. "
        "Les cartes sont dessinées par le système : ne les répète pas et ne les décris pas valeur par valeur. "
        "Tu prépares, une personne décide : ne réserve, n'approuve et n'envoie rien."
    )


def build_spec(language: str = "fr") -> AgentSpec:
    """The Dalila ranking agent in the visitor's language (one of `contract.LANGUAGES`)."""
    from modules.dalila_conversation.contract import LANGUAGES  # lazy: contract -> service -> spec would cycle
    if language not in LANGUAGES:
        raise ValueError("unknown language")
    return AgentSpec(
        name="dalila_rank",
        route_task=ROUTE_TASK,
        bind_task=BIND_TASK,
        draft_task=DRAFT_TASK,
        routes=[Route(name="rank", description="Classement des lots d'une zone pour une surface demandée.",
                      tools=["rank_lots"])],
        tools=[ToolSpec(
            name="rank_lots",
            description=("Classe les lots d'une zone avec un score pondéré sur la surface et les distances "
                         "enregistrées au port, à l'aéroport et à la gare. Chaque partie du score est expliquée."),
            input_model=RankingInput,
            output_model=RankingResult,
            func=tools.rank_lots,
            level=TOOL_LEVEL,
            effect="read",
            context_params=_CONTEXT_PARAMS,
            opaque_fields=["ranked.lot.lot_number"],
        )],
        system_prompt=_system_prompt(language),
        max_redrafts=1,
        texts=DALILA_TEXTS,
    )


DALILA_SPEC: AgentSpec = build_spec("fr")
