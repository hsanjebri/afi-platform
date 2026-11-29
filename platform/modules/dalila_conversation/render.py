"""dalila_conversation rendering: the ranked cards and the code-written texts, never a model.

`ranked_views` copies each case of the tool output field by field: nothing is recomputed, so the cards the screen
draws are exactly what `rank_lots` returned. The introduction texts are filled with the candidate count by code.
"""
from modules.dalila_conversation.contract import RankedLotView
from modules.dalila_conversation.texts import TEXTS
from modules.dalila_tools.contract import RankingResult


def ranked_views(result: RankingResult) -> list[RankedLotView]:
    """One view per ranked lot, in the order the tool returned them; every field copied, none computed."""
    return [
        RankedLotView(
            rank=ranked.rank,
            lot_id=ranked.lot.lot_id,
            lot_number=ranked.lot.lot_number,
            zone_code=ranked.lot.zone_code,
            zone_name_fr=ranked.lot.zone_name_fr,
            zone_name_ar=ranked.lot.zone_name_ar,
            area=ranked.lot.area,
            score=ranked.score,
            max_score=ranked.max_score,
        )
        for ranked in result.ranked
    ]


def code_text(language: str, key: str, count: int | None = None) -> str:
    """A fixed text in `language`; `{n}` is filled with the count the tool returned."""
    text = TEXTS.get(f"{key}_{count}", TEXTS[key])[language]
    return text if count is None else text.format(n=count)
