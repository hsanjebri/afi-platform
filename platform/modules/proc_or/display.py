"""User-facing risk text (French).

10,000 Monte Carlo draws cannot prove 0 % or 100 %: simulated extremes are shown as "< 1 %" /
"> 99 %". Only facts (offers already expired) are shown as 100 %, labelled "constaté".
"""
from kernel.results import OBSERVED, SIMULATED


def format_risk(risk: float | None, simulated: bool) -> str:
    if risk is None:
        return "—"
    if not simulated:
        return f"{int(risk * 100 + 0.5)} % ({OBSERVED})"
    if risk > 0.99:
        return f"> 99 % ({SIMULATED})"
    if risk < 0.01:
        return f"< 1 % ({SIMULATED})"
    return f"{int(risk * 100 + 0.5)} % ({SIMULATED})"  # half-up, no banker's rounding


def result_label(simulated: bool) -> str:
    return SIMULATED if simulated else OBSERVED
