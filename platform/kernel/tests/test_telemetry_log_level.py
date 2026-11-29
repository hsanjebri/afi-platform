"""Hot log level per module: both namespaces, allowed values, validation, and survival of configure_logging."""
import io
import logging

import pytest

from kernel.telemetry import configure_logging
from kernel.telemetry import logs as logs_module
from kernel.telemetry.logs import LOG_LEVELS, module_log_level, set_module_log_level

MODULES = ("proc_or", "proc_legal", "proc_drafts")


def _logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


@pytest.fixture(autouse=True)
def _restore_levels():
    saved_overrides = dict(logs_module._level_overrides)
    names = [f"{namespace}.{module}" for namespace in ("modules", "afi") for module in MODULES]
    saved = {name: _logger(name).level for name in names}
    yield
    logs_module._level_overrides.clear()
    logs_module._level_overrides.update(saved_overrides)
    for name, level in saved.items():
        _logger(name).setLevel(level)


def test_set_level_applies_to_both_namespaces():
    set_module_log_level("proc_or", "WARNING")
    assert _logger("modules.proc_or").level == logging.WARNING
    assert _logger("afi.proc_or").level == logging.WARNING
    assert module_log_level("proc_or") == "WARNING"


@pytest.mark.parametrize("level", LOG_LEVELS)
def test_each_allowed_level(level):
    set_module_log_level("proc_legal", level)
    assert module_log_level("proc_legal") == level
    assert _logger("afi.proc_legal").level == logging.getLevelName(level)


@pytest.mark.parametrize("level", ["CRITICAL", "debug", "", "TRACE", "NOTSET"])
def test_invalid_level_rejected(level):
    before = module_log_level("proc_drafts")
    with pytest.raises(ValueError):
        set_module_log_level("proc_drafts", level)
    assert module_log_level("proc_drafts") == before
    assert "proc_drafts" not in logs_module._level_overrides


def test_sibling_module_untouched():
    before = module_log_level("proc_legal")
    set_module_log_level("proc_or", "DEBUG")
    assert module_log_level("proc_legal") == before
    assert _logger("modules.proc_legal").level != logging.DEBUG


def test_handler_untouched():
    root_handlers = list(_logger("").handlers)
    module_handlers = list(_logger("modules.proc_or").handlers)
    set_module_log_level("proc_or", "ERROR")
    assert list(_logger("").handlers) == root_handlers
    assert list(_logger("modules.proc_or").handlers) == module_handlers


def test_override_survives_configure_logging_rerun():
    set_module_log_level("proc_or", "DEBUG")
    configure_logging("api", level="INFO", stream=io.StringIO())
    assert module_log_level("proc_or") == "DEBUG"
    assert _logger("modules.proc_or").level == logging.DEBUG
    assert _logger("afi.proc_or").level == logging.DEBUG
    assert module_log_level("proc_legal") == "INFO"


@pytest.mark.parametrize("module", ["Proc_Or", "proc-or", "proc or", "", "../proc_or", "1proc", "proc_or\n"])
def test_invalid_module_name_rejected(module):
    with pytest.raises(ValueError):
        set_module_log_level(module, "INFO")
    with pytest.raises(ValueError):
        module_log_level(module)
