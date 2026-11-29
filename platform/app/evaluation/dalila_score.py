"""The Dalila score used by the nightly learning run: accuracy over the Dalila evaluation sets."""
from fractions import Fraction

from app.evaluation.adapters import SelfTestAdapter
from app.evaluation.loader import load_all
from app.evaluation.runner import run
from modules.dalila_learning.contract import SynonymView


def dalila_accuracy(view: SynonymView) -> Fraction | None:
    """Accuracy over the rows of the sets under `eval/dalila/`, or None when the evaluation cannot run.

    Today only the self-test scores these sets, so `view` does not change the score; a Dalila product adapter
    will consume it. Any error gives None: the night then defers and publishes nothing."""
    try:
        report = run(load_all(), mode="auto", self_test=SelfTestAdapter(), product_adapters=())
        rows = [r for r in report.rows
                if r.product == "dalila" and r.passed is not None and r.task != "speech_transcription"]
        total = sum(r.n for r in rows)
        if not total:
            return None
        return Fraction(sum(r.passed for r in rows), total)
    except Exception:  # noqa: BLE001 - an evaluation that cannot run is "no score", never a crash
        return None
