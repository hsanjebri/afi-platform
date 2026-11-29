"""The committed SDK models must equal a fresh generation from the frozen spec."""
import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = REPO_ROOT / "platform" / "scripts" / "generate_dalila_sdk.py"
MODELS = REPO_ROOT / "sdk" / "python" / "dalila_client" / "models.py"


def load_generator():
    spec = importlib.util.spec_from_file_location("generate_dalila_sdk", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_python_sdk_models_are_generated_from_the_spec():
    assert MODELS.read_text(encoding="utf-8") == load_generator().render(), (
        "regenerate sdk/python/dalila_client/models.py with platform/scripts/generate_dalila_sdk.py"
    )
