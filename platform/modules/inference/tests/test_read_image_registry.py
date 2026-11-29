import pytest

from modules.inference.registry import REGISTRY_FILE, VISION_PROVIDERS, RegistryError, load_registry
from modules.inference.tests.helpers import fake_model, http_model, write_registry

TASK = {"task": "ocr.read_page", "operation": "read_image", "priority": "background", "model": "v1"}


def vision_model(id="v1", provider="fake", clearance="public", **extra) -> dict:
    return {"id": id, "provider": provider, "name": id, "clearance": clearance,
            "operations": ["read_image"], **extra}


def _load(tmp_path, models, tasks=(TASK,)):
    return load_registry(write_registry(tmp_path, models, list(tasks)), allow_fake=True)


@pytest.mark.parametrize("clearance", ["internal", "confidential"])
@pytest.mark.parametrize("enabled", [True, False])
def test_read_image_model_must_be_cleared_public(tmp_path, clearance, enabled):
    with pytest.raises(RegistryError, match="model 'v1'.*cleared 'public'"):
        _load(tmp_path, [vision_model(clearance=clearance, enabled=enabled)])


def test_read_image_model_cleared_public_is_accepted(tmp_path):
    reg = _load(tmp_path, [vision_model()])
    assert [m.id for m in reg.chain("ocr.read_page")] == ["v1"]


@pytest.mark.parametrize("provider", ["azure", "cohere", "tapra", "anthropic", "openai"])
def test_read_image_model_provider_must_support_images(tmp_path, provider):
    with pytest.raises(RegistryError, match=f"model 'v1'.*provider '{provider}'"):
        _load(tmp_path, [vision_model(provider=provider, enabled=False)])


@pytest.mark.parametrize("provider", sorted(VISION_PROVIDERS))
def test_read_image_model_supported_providers_are_accepted(tmp_path, provider):
    assert _load(tmp_path, [vision_model(provider=provider, enabled=False)]).task("ocr.read_page")


def test_read_image_task_cannot_pseudonymise(tmp_path):
    with pytest.raises(RegistryError, match="task 'ocr.read_page'.*pseudonymise"):
        _load(tmp_path, [vision_model()], [{**TASK, "pseudonymise": True}])


def test_pseudonymise_stays_allowed_on_other_operations(tmp_path):
    task = {"task": "proc.legal_qa", "operation": "generate", "priority": "live", "model": "m1",
            "pseudonymise": True}
    assert _load(tmp_path, [http_model("m1")], [task]).task("proc.legal_qa").pseudonymise


def test_other_operations_keep_their_clearance(tmp_path):
    # the rule is only about models that list read_image
    assert _load(tmp_path, [fake_model("m1", clearance="confidential")],
                 [{"task": "proc.legal_qa", "operation": "generate", "priority": "live", "model": "m1"}])


def test_shipped_vision_task_is_off():
    reg = load_registry(REGISTRY_FILE, allow_fake=False)
    task = reg.task("ocr.read_page")
    assert task.operation == "read_image"
    chain = reg.chain("ocr.read_page")
    assert [m.id for m in chain] == ["lunaroute.vision", "ollama.vision"]
    for m in chain:
        assert m.spec.enabled is False
        assert m.clearance == "public"
        assert m.spec.operations == ["read_image"]
        assert m.to_confirm is True


def test_vision_providers_agree_with_the_capability_map():
    from modules.inference.registry import PROVIDER_OPERATIONS
    assert VISION_PROVIDERS == {p for p, ops in PROVIDER_OPERATIONS.items() if "read_image" in ops}
    assert VISION_PROVIDERS == {"lunaroute", "ollama", "fake"}


@pytest.mark.parametrize("provider", ["anthropic", "openai"])
def test_fallback_provider_read_image_model_is_refused_at_load(tmp_path, provider):
    with pytest.raises(RegistryError, match=f"model 'v1'.*provider '{provider}'"):
        _load(tmp_path, [vision_model(provider=provider, enabled=False)])
