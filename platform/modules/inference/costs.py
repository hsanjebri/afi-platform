"""The cost view: meter totals per (task, model) turned into `Decimal` USD lines (#23).

Pure and read only. The amounts were computed by code when each row was recorded (`meter.cost_usd`);
here they are summed and rounded to six places with `Decimal`, and the registry says whether the price
behind them is confirmed. A model never produces, checks or corrects a figure of this report.
"""
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from modules.inference.contract import CostLine, CostReport
from modules.inference.meter import MeterTotal
from modules.inference.registry import Registry

SIX_PLACES = Decimal("0.000001")
UNCONFIRMED_NOTE = "prix non confirmé"


def _usd(value: float) -> Decimal:
    return Decimal(str(value)).quantize(SIX_PLACES, rounding=ROUND_HALF_UP)


def price_confirmed(registry: Registry, model_id: str | None) -> bool:
    """A model's price is confirmed when it is non-zero and no longer marked to confirm.

    A line with no model (a refusal before any model) has nothing to price, so nothing to doubt."""
    if model_id is None:
        return True
    entry = registry.model(model_id)
    if entry is None:
        return False
    return not entry.to_confirm and (entry.price_in_per_mtok > 0 or entry.price_out_per_mtok > 0)


def build_cost_report(totals: list[MeterTotal], registry: Registry, since: datetime | None,
                      generated_at: datetime) -> CostReport:
    lines = []
    for t in totals:
        confirmed = price_confirmed(registry, t.model)
        lines.append(CostLine(
            task=t.task, model=t.model, calls=t.calls, failures=t.failures, busy=t.busy,
            tokens_in=t.input_tokens, tokens_out=t.output_tokens, cost_usd=_usd(t.cost_usd),
            price_confirmed=confirmed, price_note=None if confirmed else UNCONFIRMED_NOTE))
    total = sum((line.cost_usd for line in lines), Decimal("0")).quantize(SIX_PLACES, rounding=ROUND_HALF_UP)
    return CostReport(lines=lines, total_usd=total, generated_at=generated_at, since=since)
