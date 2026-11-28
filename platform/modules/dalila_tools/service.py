"""dalila_tools seams: the object the tools read from and the validated configuration, both substitutable in tests."""
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from modules.dalila_data import contract as _data_contract
from modules.dalila_tools import config as _config
from modules.dalila_tools.config import ToolsConfig
from modules.dalila_tools.models import ConfigRef

_reads: Any = _data_contract
_loaded: tuple[ToolsConfig, ConfigRef] | None = None


def reads() -> Any:
    """The object the tools read from: `modules.dalila_data.contract` unless a test substituted another."""
    return _reads


@contextmanager
def use_reads(obj: Any) -> Iterator[Any]:
    global _reads
    previous = _reads
    _reads = obj
    try:
        yield obj
    finally:
        _reads = previous


def config() -> tuple[ToolsConfig, ConfigRef]:
    """The validated configuration and its reference, loaded once from `config/tools.yaml`."""
    global _loaded
    if _loaded is None:
        _loaded = _config.load_config()
    return _loaded


@contextmanager
def use_config(cfg: ToolsConfig, ref: ConfigRef) -> Iterator[tuple[ToolsConfig, ConfigRef]]:
    global _loaded
    previous = _loaded
    _loaded = (cfg, ref)
    try:
        yield _loaded
    finally:
        _loaded = previous
