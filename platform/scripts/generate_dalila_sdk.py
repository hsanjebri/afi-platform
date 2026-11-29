"""Regenerate the Python SDK models from the frozen OpenAPI spec.

`datamodel-code-generator` adds a timestamp to its header; it is dropped so the committed file is stable and the
drift test compares bytes. Run: `python platform/scripts/generate_dalila_sdk.py`.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[1]
REPO_ROOT = PLATFORM.parent
SPEC = REPO_ROOT / "sdk" / "openapi" / "dalila-public.json"
OUTPUT = REPO_ROOT / "sdk" / "python" / "dalila_client" / "models.py"


def render(spec: Path = SPEC) -> str:
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "models.py"
        subprocess.run(
            [sys.executable, "-m", "datamodel_code_generator", "--input", str(spec),
             "--input-file-type", "openapi", "--output", str(target),
             "--output-model-type", "pydantic_v2.BaseModel", "--target-python-version", "3.12",
             "--use-standard-collections", "--use-union-operator"],
            check=True, capture_output=True, text=True,
        )
        lines = [line for line in target.read_text(encoding="utf-8").splitlines()
                 if not line.startswith("#   timestamp:")]
    return "\n".join(lines) + "\n"


def main() -> int:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(render(), encoding="utf-8")
    print(f"wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
