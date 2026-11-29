from modules.admin_console.contract import ContractCallView

ALLOWED = {"module", "operation", "outcome", "error_type", "duration_ms", "ended_at", "request_id", "trace_id"}


def test_call_view_fields_are_exactly_the_bounded_list():
    assert set(ContractCallView.model_fields) == ALLOWED
