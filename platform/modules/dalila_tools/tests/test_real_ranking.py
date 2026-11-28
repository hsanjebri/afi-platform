from modules.dalila_tools import ranking
from modules.dalila_tools.models import RankingInput
from modules.dalila_tools.tests.real import REAL, real_import  # noqa: F401  (fixture)

pytestmark = REAL

_AREA = 5000  # an invented requested area, in the unit of the configured column (undocumented)


def _check(result, default_top):
    ranked = result.ranked
    assert len(ranked) <= default_top
    assert [r.rank for r in ranked] == list(range(1, len(ranked) + 1))
    scores = [r.score for r in ranked]
    assert scores == sorted(scores, reverse=True)
    for r in ranked:
        assert r.score == sum((p.contribution for p in r.parts), type(r.score)(0))
        assert r.score <= r.max_score
        assert [p.criterion for p in r.parts] == ["area_fit", "port", "airport", "station"]
    unknown: dict[str, int] = {}
    for r in ranked:
        for p in r.parts:
            if p.status == "unknown":
                unknown[p.criterion] = unknown.get(p.criterion, 0) + 1
    return unknown


def test_ranking_on_the_real_import(real_import):
    from modules.dalila_tools import service

    default_top = service.config()[0].ranking.default_top
    for label, query in (("no area", RankingInput()), ("area", RankingInput(requested_area=_AREA))):
        result = ranking.rank_lots(query)
        unknown = _check(result, default_top)
        assert result.data_version.run_id == real_import.run_id
        source = result.candidates_source
        assert result.candidates == (source.aggregate.count if source.aggregate else len(source.rows))
        print(f"ranking ({label}): candidates={result.candidates} returned={len(result.ranked)} "
              f"unknown_parts_in_returned={unknown}")
