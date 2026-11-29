"""The fake adapter's image reading: scripted, in memory, no socket and no file."""
import pytest

from modules.inference.adapters.base import Budget, ImageCall, ProviderError
from modules.inference.adapters.fake import FakeAdapter

BUDGET = Budget(connect_s=1, read_s=1, deadline=10**12)
PNG = b"\x89PNG\r\n\x1a\n" + b"invented-pixels"


def image_call(model: str = "vision", *, require_local: bool = True) -> ImageCall:
    return ImageCall(model_name=model, image=PNG, image_sha256="0" * 64, mime_type="image/png",
                     instruction="Transcribe.", max_tokens=100, priority="background",
                     require_local=require_local)


def test_ok_returns_the_constant_text():
    reply = FakeAdapter().read_image(image_call(), BUDGET)
    assert reply.text == "fake page text"
    assert reply.input_tokens >= 0 and reply.output_tokens >= 1


def test_reply_step_returns_scripted_text_then_last_step_repeats():
    fake = FakeAdapter({"vision": ["reply:page one", "ok"]})
    assert fake.read_image(image_call(), BUDGET).text == "page one"
    assert fake.read_image(image_call(), BUDGET).text == "fake page text"
    assert fake.read_image(image_call(), BUDGET).text == "fake page text"
    assert FakeAdapter().read_image(image_call("other"), BUDGET).text == "fake page text"


def test_fail_step_raises_the_kind_then_recovers():
    fake = FakeAdapter({"vision": ["fail:timeout", "ok"]})
    with pytest.raises(ProviderError) as exc:
        fake.read_image(image_call(), BUDGET)
    assert exc.value.kind == "timeout"
    assert fake.read_image(image_call(), BUDGET).text == "fake page text"


def test_unknown_script_entry_is_rejected():
    with pytest.raises(ValueError):
        FakeAdapter({"vision": ["fail:no_such_kind"]}).read_image(image_call(), BUDGET)


def test_calls_record_operation_model_budget_and_locality():
    fake = FakeAdapter()
    fake.read_image(image_call(), BUDGET)
    fake.read_image(image_call("v2", require_local=False), BUDGET)
    assert fake.calls[0] == ("read_image", "vision", BUDGET, True)
    assert fake.calls[1] == ("read_image", "v2", BUDGET, False)


def test_call_and_reply_repr_hide_the_image_and_text():
    call = image_call()
    reply = FakeAdapter({"vision": ["reply:SECRET-TEXT"]}).read_image(call, BUDGET)
    assert "invented-pixels" not in repr(call) and "PNG" not in repr(call)
    assert "SECRET-TEXT" not in repr(reply)
