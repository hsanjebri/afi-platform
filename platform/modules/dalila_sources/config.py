"""Source list configuration: the file is the whole list of sources the module may read.

The whole file is refused when anything in it is wrong. Messages carry the problem code and the entry position only,
never a URL or any other content of the file.
"""
import os
import stat
from pathlib import Path

import yaml
from pydantic import ValidationError

from modules.dalila_sources.adapters.address import AddressRefused, check_url
from modules.dalila_sources.contract import SourceConfigInvalid, SourceSpec

MAX_FILE_BYTES = 1024 * 1024  # 1 MiB
SUPPORTED_VERSION = 1


def _read(path: Path) -> bytes:
    try:
        if not stat.S_ISREG(os.stat(path).st_mode):  # follows a symlink: a link to a regular file is allowed
            raise SourceConfigInvalid("unreadable")
        with path.open("rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        raise SourceConfigInvalid("unreadable") from None
    if len(data) > MAX_FILE_BYTES:
        raise SourceConfigInvalid("too_large")
    return data


def _parse(data: bytes) -> object:
    try:
        return yaml.safe_load(data.decode("utf-8"))
    except Exception:  # YAMLError, UnicodeDecodeError, RecursionError: the content never reaches the message
        raise SourceConfigInvalid("bad_yaml") from None


def load_sources(path: Path | None) -> list[SourceSpec]:
    """Return the configured sources in file order; ``None`` means no sources."""
    if path is None:
        return []
    document = _parse(_read(path))
    if not isinstance(document, dict) or set(document) != {"version", "sources"}:
        raise SourceConfigInvalid("bad_shape")
    version = document["version"]
    if type(version) is not int or version != SUPPORTED_VERSION:
        raise SourceConfigInvalid("bad_version")
    entries = document["sources"]
    if not isinstance(entries, list):
        raise SourceConfigInvalid("bad_shape")

    sources: list[SourceSpec] = []
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    for position, entry in enumerate(entries):
        if not isinstance(entry, dict) or not all(isinstance(key, str) for key in entry):
            raise SourceConfigInvalid("bad_entry", position)
        try:
            spec = SourceSpec(**entry)
            target = check_url(spec.url)
        except (ValidationError, AddressRefused):
            raise SourceConfigInvalid("bad_entry", position) from None
        if spec.id in seen_ids:
            raise SourceConfigInvalid("duplicate_id", position)
        if spec.url in seen_urls or target.url in seen_urls:
            raise SourceConfigInvalid("duplicate_url", position)
        seen_ids.add(spec.id)
        seen_urls.update((spec.url, target.url))
        sources.append(spec)
    return sources
