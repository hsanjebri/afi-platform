from pathlib import Path

import modules
from modules.admin_console.registry import MODULE_NAMES


def _disk() -> set[str]:
    root = Path(modules.__file__).resolve().parent
    return {p.parent.name for p in root.glob("*/contract.py")}


def test_registry_matches_every_module_with_a_contract():
    assert set(MODULE_NAMES) == _disk()


def test_registry_has_no_duplicate_and_includes_itself():
    assert len(MODULE_NAMES) == len(set(MODULE_NAMES))
    assert "admin_console" in MODULE_NAMES
