"""The cost view: grouped by task and model, Decimal amounts, unconfirmed prices, busy, the `since` bound (#23)."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from kernel.config import InferenceSettings, Settings
from modules.inference.adapters.fake import FakeAdapter
from modules.inference.contract import CostReport, cost_report
from modules.inference.costs import UNCONFIRMED_NOTE, build_cost_report
from modules.inference.meter import AsyncMeter, MemorySink, MeterRow, MeterTotal, cost_usd, totals_of
from modules.inference.registry import load_registry
from modules.inference.runtime import build_runtime, shutdown, use_runtime
from modules.inference.tests.helpers import fake_model, write_registry

NOW = datetime(2026, 11, 29, 12, 0, 0, tzinfo=UTC)
TASKS = [{"task": "proc.a", "operation": "generate", "priority": "live", "model": "m.paid", "fallbacks": ["m.free"]},
         {"task": "proc.b", "operation": "generate", "priority": "live", "model": "m.free"}]


def _registry(tmp_path, **paid):
    models = [fake_model("m.paid", price_in_per_mtok=3.0, price_out_per_mtok=15.0, to_confirm=False, **paid),
              fake_model("m.free")]
    return load_registry(write_registry(tmp_path, models, TASKS), allow_fake=True)


def row(task="proc.a", model="m.paid", **kw) -> MeterRow:
    base = dict(trace_id="a" * 32, task=task, operation="generate", priority="live", data_level="internal",
                provider="fake", model=model, outcome="ok")
    return MeterRow(**{**base, **kw})


def _report(tmp_path, rows, since=None):
    return build_cost_report(totals_of(rows), _registry(tmp_path), since, NOW)


def test_a_confirmed_price_gives_an_exact_decimal_cost(tmp_path):
    # 1_000 tokens in at 3.0 and 2_000 out at 15.0 per million: 0.003 + 0.030 = 0.033 USD
    cost = cost_usd(1000, 2000, 3.0, 15.0)
    report = _report(tmp_path, [row(input_tokens=1000, output_tokens=2000, cost_usd=cost)])
    line = report.lines[0]
    assert cost == 0.033 and line.cost_usd == Decimal("0.033000")
    assert report.total_usd == Decimal("0.033000")
    assert line.price_confirmed is True and line.price_note is None


def test_a_zero_price_is_flagged_and_costs_nothing(tmp_path):
    report = _report(tmp_path, [row(task="proc.b", model="m.free", input_tokens=5000, output_tokens=5000,
                                    cost_usd=cost_usd(5000, 5000, 0.0, 0.0))])
    line = report.lines[0]
    assert line.cost_usd == Decimal("0.000000") and line.price_confirmed is False
    assert line.price_note == UNCONFIRMED_NOTE == "prix non confirmé"
    assert (line.tokens_in, line.tokens_out) == (5000, 5000)


def test_a_price_still_marked_to_confirm_is_not_confirmed(tmp_path):
    models = [fake_model("m.paid", price_in_per_mtok=3.0, price_out_per_mtok=15.0, to_confirm=True),
              fake_model("m.free")]
    reg = load_registry(write_registry(tmp_path, models, TASKS), allow_fake=True)
    line = build_cost_report(totals_of([row(cost_usd=1.0)]), reg, None, NOW).lines[0]
    assert line.price_confirmed is False


def test_an_unknown_model_is_unconfirmed_and_a_modelless_line_has_nothing_to_doubt(tmp_path):
    report = _report(tmp_path, [row(model="m.gone", cost_usd=0.1), row(model=None, provider=None,
                                                                         outcome="blocked")])
    by_model = {line.model: line for line in report.lines}
    assert by_model["m.gone"].price_confirmed is False
    assert by_model[None].price_confirmed is True and by_model[None].cost_usd == Decimal("0")


def test_grouped_by_task_and_model_and_the_total_is_the_sum(tmp_path):
    rows = [row(cost_usd=0.25), row(cost_usd=0.5), row(task="proc.b", cost_usd=0.125),
            row(task="proc.a", model="m.free", outcome="failed", error_kind="server")]
    report = _report(tmp_path, rows)
    assert [(line.task, line.model, line.calls, line.failures) for line in report.lines] == [
        ("proc.a", "m.free", 1, 1), ("proc.a", "m.paid", 2, 0), ("proc.b", "m.paid", 1, 0)]
    assert [line.cost_usd for line in report.lines] == [Decimal("0"), Decimal("0.750000"), Decimal("0.125000")]
    assert report.total_usd == Decimal("0.875000")


def test_busy_is_counted_apart_adds_zero_cost_and_is_not_a_call(tmp_path):
    rows = [row(cost_usd=0.5, input_tokens=10, output_tokens=10),
            row(outcome="busy", error_kind="busy", attempt=0), row(outcome="busy", error_kind="busy", attempt=0)]
    line = _report(tmp_path, rows).lines[0]
    assert (line.calls, line.busy, line.failures) == (1, 2, 0)
    assert line.cost_usd == Decimal("0.500000") and (line.tokens_in, line.tokens_out) == (10, 10)


def test_decimal_rounding_is_half_up_at_six_places(tmp_path):
    total = MeterTotal(task="proc.a", model="m.paid", calls=1, failures=0, input_tokens=0, output_tokens=0,
                       cost_usd=0.0000005, mean_latency_ms=0.0)
    line = build_cost_report([total], _registry(tmp_path), None, NOW).lines[0]
    assert line.cost_usd == Decimal("0.000001")


def test_an_empty_meter_gives_an_empty_report(tmp_path):
    report = _report(tmp_path, [])
    assert report.lines == [] and report.total_usd == Decimal("0.000000")


def test_since_boundary_in_the_memory_sink():
    clock = [NOW - timedelta(microseconds=1)]
    sink = MemorySink(now=lambda: clock[0])
    sink.write([row(cost_usd=1.0)])
    clock[0] = NOW
    sink.write([row(cost_usd=2.0)])
    assert sink.totals(NOW)[0].cost_usd == 2.0           # the row at exactly `since` is in, the one before is out
    assert sink.totals(NOW + timedelta(microseconds=1)) == []
    assert sink.totals()[0].cost_usd == 3.0


def test_cost_report_through_the_contract_reads_the_runtime_meter(tmp_path):
    path = write_registry(tmp_path, [fake_model("m.paid", price_in_per_mtok=3.0, price_out_per_mtok=15.0,
                                                to_confirm=False), fake_model("m.free")], TASKS)
    settings = Settings(_env_file=None, inference=InferenceSettings(
        _env_file=None, registry_file=path, allow_fake=True, meter="memory", cache_enabled=False,
        limiter_redis_enabled=False))
    sink = MemorySink()
    rt = build_runtime(settings, adapters={"fake": FakeAdapter()}, meter=AsyncMeter(sink, flush_interval_s=0.05))
    try:
        with use_runtime(rt):
            rt.meter.record(row(cost_usd=0.2, input_tokens=3, output_tokens=4))
            rt.meter.flush(2.0)
            report = cost_report()
            later = cost_report(since=datetime.now(UTC) + timedelta(hours=1))
    finally:
        shutdown(rt, timeout_s=0.5)
    assert isinstance(report, CostReport) and report.total_usd == Decimal("0.200000")
    assert report.lines[0].tokens_in == 3 and report.since is None
    assert later.lines == [] and later.since is not None
