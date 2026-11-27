"""Module boundaries (import-linter contracts in platform/pyproject.toml) are part of the test suite."""
from pathlib import Path

from importlinter.application.use_cases import lint_imports
from importlinter.configuration import configure

PYPROJECT = Path(__file__).resolve().parents[2] / "pyproject.toml"


def test_import_contracts_kept():
    configure()  # register import-linter's readers, as its CLI does
    assert lint_imports(config_filename=str(PYPROJECT)), "run `lint-imports` in platform/ for details"


def test_every_module_has_the_standard_shape():
    modules = Path(__file__).resolve().parents[2] / "modules"
    for d in sorted(p for p in modules.iterdir() if p.is_dir() and not p.name.startswith("_")):
        for f in ("__init__.py", "contract.py", "service.py", "tests/__init__.py"):
            assert (d / f).exists(), f"{d.name} is missing {f}"
