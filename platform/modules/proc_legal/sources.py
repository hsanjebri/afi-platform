"""Source files of the legal corpus: one YAML file per text, version and language. Refusals carry reasons, line
numbers and keys, never text. A source is refused at load when it holds an explicit YAML tag, a value of a type that
cannot be stored, a NUL or lone surrogate in a string, a non-finite number, or bytes that are not UTF-8."""
import datetime
import hashlib
import json
import math
from pathlib import Path

import yaml
from pydantic import ValidationError

from modules.proc_legal.articles import normalize_article_key, split_articles
from modules.proc_legal.contract import LegalSource, SourceRefused


class _ExplicitTag(Exception):
    pass


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader that refuses every explicit tag, before any constructor runs."""

    def compose_node(self, parent, index):
        if getattr(self.peek_event(), "tag", None) is not None:
            raise _ExplicitTag
        return super().compose_node(parent, index)


_ALLOWED_TYPES = (str, int, float, bool, type(None), datetime.date, list, dict)


def _refuse_unstorable(value) -> None:
    """Walk a parsed document: type allowlist, then strings, then floats. Refusals carry no key and no value."""
    if not isinstance(value, _ALLOWED_TYPES):
        raise SourceRefused("unsupported_value")
    if isinstance(value, str):
        if "\x00" in value:
            raise SourceRefused("unsupported_character")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            raise SourceRefused("unsupported_character") from None
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise SourceRefused("non_finite_number")
    elif isinstance(value, list):
        for item in value:
            _refuse_unstorable(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            _refuse_unstorable(key)
            _refuse_unstorable(item)


def _lf(value):
    if isinstance(value, str):
        return value.replace("\r\n", "\n").replace("\r", "\n")
    if isinstance(value, list):
        return [_lf(v) for v in value]
    if isinstance(value, dict):
        return {k: _lf(v) for k, v in value.items()}
    return value


def _safe_key(raw: str) -> str | None:
    """A raw key is echoed in a refusal only when short and storable."""
    try:
        raw.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return None if "\x00" in raw else raw[:32]


def load_source_file(path: Path | str) -> tuple[LegalSource, int]:
    """Read and validate one source file; returns the source and its preamble character count."""
    try:
        text = Path(path).read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise SourceRefused("not_utf8") from None
    except OSError:
        raise SourceRefused("unreadable") from None
    tagged = False
    try:
        doc = yaml.load(text, Loader=_StrictLoader)
    except _ExplicitTag:
        tagged = True
    except yaml.reader.ReaderError:
        raise SourceRefused("unsupported_character") from None
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        raise SourceRefused("invalid_yaml", line=mark.line + 1 if mark is not None else None) from None
    if tagged:
        raise SourceRefused("unsupported_value")
    _refuse_unstorable(doc)
    if not isinstance(doc, dict):
        raise SourceRefused("invalid_source")
    doc = _lf(doc)
    if ("articles" in doc) == ("body" in doc):
        raise SourceRefused("invalid_source")
    preamble = 0
    if "body" in doc:
        body = doc.pop("body")
        language = doc.get("language")
        if not isinstance(body, str) or language not in ("fr", "ar"):
            raise SourceRefused("invalid_source")
        articles, preamble = split_articles(body, language)
        doc["articles"] = [a.model_dump() for a in articles]
    else:
        items = doc["articles"]
        if not isinstance(items, list):
            raise SourceRefused("invalid_source")
        normalised = []
        for item in items:
            if isinstance(item, dict) and "key" in item:
                raw = item["key"]
                if isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
                    raise SourceRefused("invalid_source")
                raw = str(raw)
                key = normalize_article_key(raw)
                if key is None:
                    raise SourceRefused("bad_key", key=_safe_key(raw))
                item = {**item, "key": key}
            normalised.append(item)
        doc["articles"] = normalised
    try:
        return LegalSource(**doc), preamble
    except ValidationError:
        raise SourceRefused("invalid_source") from None
    except TypeError:
        raise SourceRefused("invalid_source") from None


def content_hash(source: LegalSource) -> str:
    """SHA-256 over the canonical JSON of the parsed source."""
    canonical = json.dumps(source.model_dump(mode="json"), sort_keys=True, ensure_ascii=False,
                           separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
