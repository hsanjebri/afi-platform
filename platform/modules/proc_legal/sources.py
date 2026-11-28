"""Source files of the legal corpus: one YAML file per text, version and language. Refusals carry reasons, line
numbers and keys, never text."""
import hashlib
import json
from pathlib import Path

import yaml
from pydantic import ValidationError

from modules.proc_legal.articles import normalize_article_key, split_articles
from modules.proc_legal.contract import LegalSource, SourceRefused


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
    except (OSError, UnicodeDecodeError):
        raise SourceRefused("unreadable") from None
    try:
        doc = yaml.safe_load(text)
    except yaml.reader.ReaderError:
        raise SourceRefused("unsupported_character") from None
    except yaml.YAMLError as error:
        mark = getattr(error, "problem_mark", None)
        raise SourceRefused("invalid_yaml", line=mark.line + 1 if mark is not None else None) from None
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
                           separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
