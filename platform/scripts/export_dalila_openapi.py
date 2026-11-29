"""Regenerate `sdk/openapi/dalila-public.json` from the dalila_api router alone.

The sub-application deliberately carries no staff route: an integrator's contract must not describe the internal
API. Run from anywhere: `python platform/scripts/export_dalila_openapi.py`.
"""
import json
import sys
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[1]
if str(PLATFORM) not in sys.path:
    sys.path.insert(0, str(PLATFORM))

from fastapi import FastAPI  # noqa: E402

from modules.dalila_api.adapters.http import router  # noqa: E402

REPO_ROOT = PLATFORM.parent
OUTPUT = REPO_ROOT / "sdk" / "openapi" / "dalila-public.json"


def build_app() -> FastAPI:
    app = FastAPI(
        title="Dalila public API",
        version="1.0.0",
        description=(
            "Dalila for external integrators. One key per integrator, limited by domain and rate. "
            "Facts come from code; every reply is validated by the grounding gate before it is returned. "
            "The API only converses: it never awards, approves, signs, notifies or pays (BF18)."
        ),
    )
    app.include_router(router)
    return app


def generate() -> dict:
    return build_app().openapi()


def render(spec: dict) -> str:
    return json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> int:
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(render(generate()), encoding="utf-8")
    print(f"wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
