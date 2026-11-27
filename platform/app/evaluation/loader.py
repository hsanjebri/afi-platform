"""Chargeur validant des jeux d'évaluation `afi-eval/1`.

Le chargement s'arrête au premier fichier invalide et lève `SetValidationError`,
dont le message nomme le fichier, l'élément et la raison, en français.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from app.evaluation.models import (
    FORMAT,
    ITEM_MODELS,
    Context,
    Corpus,
    EvalSet,
    FactItem,
    LanguageEntry,
    LegalItem,
    NoAnswerItem,
    check_language_registry,
)
from app.evaluation.normalize import fact_present, normalize_text
from kernel.config import REPO_ROOT

HEADER = "en-tête"

_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
_DIGIT_RUN = re.compile(r"\d{8,}")
_ISO_DATE = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")
_DIGIT_GROUPS = re.compile(r"\d+(?:[ .\-]+\d+)+")
_DIGITS = str.maketrans(
    {chr(0x0660 + i): str(i) for i in range(10)} | {chr(0x06F0 + i): str(i) for i in range(10)}
)


class SetValidationError(Exception):
    """Un fichier de jeu est refusé : chemin, élément (ou None pour l'en-tête) et raison."""

    def __init__(
        self, path: Path, item_id: str | None, reason: str, root: Path | None = None
    ) -> None:
        self.path = path
        self.item_id = item_id
        self.reason = reason
        self.root = root
        super().__init__(f"{self._display()}: {item_id or HEADER}: {reason}")

    def _display(self) -> str:
        if self.root is not None:
            try:
                return self.path.relative_to(self.root).as_posix()
            except ValueError:
                pass
        return self.path.as_posix()


def _read_yaml(path: Path, root: Path | None) -> Any:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise SetValidationError(path, None, "fichier introuvable", root) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise SetValidationError(path, None, f"lecture impossible : {exc}", root) from None
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise SetValidationError(path, None, f"YAML invalide : {exc}", root) from None


def _reason(error: ValidationError) -> str:
    first = error.errors()[0]
    message = str(first["msg"]).removeprefix("Value error, ")
    loc = ".".join(str(part) for part in first["loc"])
    return f"{loc} : {message}" if loc else message


def _walk_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, inner in value.items():
            yield from _walk_strings(key)
            yield from _walk_strings(inner)
    elif isinstance(value, (list, tuple)):
        for inner in value:
            yield from _walk_strings(inner)


def _personal_data_reason(value: Any) -> str | None:
    for text in _walk_strings(value):
        if _EMAIL.search(text):
            return "donnée personnelle : adresse e-mail"
        if "+216" in text:
            return "donnée personnelle : numéro de téléphone (+216)"
        digits = text.translate(_DIGITS)
        if _DIGIT_RUN.search(digits):
            return "donnée personnelle : suite de 8 chiffres ou plus"
        for group in _DIGIT_GROUPS.findall(_ISO_DATE.sub(" ", digits)):
            if len(re.sub(r"\D", "", group)) >= 8:
                return "donnée personnelle : numéro groupé de 8 chiffres ou plus"
    return None


def _has_date(value: Any) -> bool:
    if isinstance(value, (date, datetime)):
        return True
    if isinstance(value, Mapping):
        return any(_has_date(k) or _has_date(v) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(_has_date(v) for v in value)
    return False


def load_languages(path: Path, *, root: Path | None = None) -> list[LanguageEntry]:
    data = _read_yaml(path, root)
    if not isinstance(data, Mapping) or not isinstance(data.get("languages"), list):
        raise SetValidationError(path, None, "le fichier doit contenir une liste « languages »", root)
    entries: list[LanguageEntry] = []
    for index, raw in enumerate(data["languages"]):
        code = raw.get("code") if isinstance(raw, Mapping) else None
        label = code if isinstance(code, str) else f"#{index}"
        try:
            entries.append(LanguageEntry.model_validate(raw))
        except ValidationError as exc:
            raise SetValidationError(path, label, _reason(exc), root) from None
    try:
        check_language_registry(entries)
    except ValueError as exc:
        raise SetValidationError(path, None, str(exc), root) from None
    return entries


def load_world(path: Path, *, root: Path | None = None) -> dict[str, Context]:
    data = _read_yaml(path, root)
    if not isinstance(data, Mapping) or not isinstance(data.get("contexts"), Mapping):
        raise SetValidationError(path, None, "le fichier doit contenir un mapping « contexts »", root)
    world: dict[str, Context] = {}
    for key, raw in data["contexts"].items():
        facts = raw.get("facts") if isinstance(raw, Mapping) else None
        if isinstance(facts, Mapping):
            for name, value in facts.items():
                if isinstance(value, float):
                    raise SetValidationError(
                        path, str(key), f"nombre à virgule interdit pour {name!r} : entiers seulement", root
                    )
        try:
            world[str(key)] = Context.model_validate(raw)
        except ValidationError as exc:
            raise SetValidationError(path, str(key), _reason(exc), root) from None
        reason = _personal_data_reason(raw)
        if reason is not None:
            raise SetValidationError(path, str(key), reason, root)
    return world


def _check_item(
    item: Any,
    *,
    path: Path,
    root: Path | None,
    language_codes: set[str],
    set_id: str,
    world: Mapping[str, Context],
    repo_root: Path,
) -> None:
    def refuse(reason: str) -> SetValidationError:
        return SetValidationError(path, item.id, reason, root)

    language = getattr(item, "language", None)
    if language is not None and language not in language_codes:
        raise refuse(f"langue inconnue du registre : {language!r}")
    file_language = set_id.rsplit(".", 1)[-1]
    if language is not None and file_language.lower() != language.lower():
        raise refuse(
            f"langue {language!r} différente de celle du fichier {path.name!r} "
            f"({file_language!r}) : une question doit être écrite dans la langue de son jeu"
        )
    if isinstance(item, (FactItem, NoAnswerItem)) and item.context_ref not in world:
        raise refuse(f"context_ref inconnu du monde fictif : {item.context_ref!r}")
    if isinstance(item, FactItem):
        context = world[item.context_ref].render()
        for fact in item.required_facts:
            if normalize_text(fact) == "":
                raise refuse(f"fait attendu vide : {fact!r}")
            if not fact_present(fact, context):
                raise refuse(f"fait attendu absent du contexte {item.context_ref} : {fact!r}")
    if isinstance(item, LegalItem):
        source = Path(item.source_path)
        resolved = (repo_root / source).resolve()
        inside = source.is_absolute() is False and resolved.is_relative_to(repo_root.resolve())
        if not inside or not resolved.exists():
            raise refuse(f"source_path introuvable dans le dépôt : {item.source_path!r}")


def load_set(
    path: Path,
    *,
    languages: list[LanguageEntry] | tuple[LanguageEntry, ...],
    world: Mapping[str, Context],
    repo_root: Path = REPO_ROOT,
    root: Path | None = None,
) -> EvalSet:
    data = _read_yaml(path, root)
    if not isinstance(data, Mapping):
        raise SetValidationError(path, None, "le fichier doit contenir un mapping", root)

    def header(reason: str) -> SetValidationError:
        return SetValidationError(path, None, reason, root)

    if data.get("format") != FORMAT:
        raise header(f"format inconnu : {data.get('format')!r} (attendu : {FORMAT})")
    raw_items = data.get("items", [])
    if not isinstance(raw_items, list):
        raise header("items doit être une liste")
    task = data.get("task")
    model = ITEM_MODELS.get(task) if isinstance(task, str) else None

    # Header first, with no items, so that a header fault is never blamed on an item.
    try:
        EvalSet.model_validate({**data, "items": [], "status": "pending"})
    except ValidationError as exc:
        raise header(_reason(exc)) from None
    if data.get("status") == "active" and not raw_items:
        raise header("un jeu actif doit contenir au moins un élément")
    assert model is not None  # the header check above guarantees a known task

    language_codes = {entry.code for entry in languages}
    items = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_items):
        raw_id = raw.get("id") if isinstance(raw, Mapping) else None
        label = raw_id if isinstance(raw_id, str) else f"#{index}"
        if raw_id in seen:
            raise SetValidationError(path, label, "identifiant d'élément en double", root)
        if isinstance(raw_id, str):
            seen.add(raw_id)
        if task == "calculation" and _has_date(raw):
            raise SetValidationError(
                path, label, "date non citée : écrire les dates entre guillemets (« 2026-01-15 »)", root
            )
        reason = _personal_data_reason(raw)
        if reason is not None:
            raise SetValidationError(path, label, reason, root)
        try:
            item = model.model_validate(raw)
        except ValidationError as exc:
            raise SetValidationError(path, label, _reason(exc), root) from None
        _check_item(
            item,
            path=path,
            root=root,
            language_codes=language_codes,
            set_id=str(data["set_id"]),
            world=world,
            repo_root=repo_root,
        )
        items.append(item)

    reason = _personal_data_reason({k: v for k, v in data.items() if k != "items"})
    if reason is not None:
        raise header(reason)
    try:
        return EvalSet.model_validate({**data, "items": items})
    except ValidationError as exc:
        raise header(_reason(exc)) from None


def _discover(root: Path) -> list[Path]:
    found: list[Path] = []
    for folder in ("dalila", "rassed"):
        base = root / folder
        if base.is_dir():
            found.extend(base.rglob("*.yaml"))
    return sorted(found, key=lambda p: p.relative_to(root).as_posix())


def load_all(root: Path = REPO_ROOT / "eval", *, repo_root: Path = REPO_ROOT) -> Corpus:
    languages = load_languages(root / "languages.yaml", root=root)
    world = load_world(root / "worlds" / "dalila.yaml", root=root)
    paths = _discover(root)
    if not paths:
        raise SetValidationError(root, None, "aucun jeu trouvé", root)
    sets: dict[str, tuple[Path, EvalSet]] = {}
    for path in paths:
        loaded = load_set(path, languages=languages, world=world, repo_root=repo_root, root=root)
        if loaded.set_id in sets:
            other = sets[loaded.set_id][0].relative_to(root).as_posix()
            raise SetValidationError(
                path, None, f"set_id en double : {loaded.set_id!r} déjà défini dans {other}", root
            )
        sets[loaded.set_id] = (path, loaded)
    ordered = tuple(sets[key][1] for key in sorted(sets))
    return Corpus(root=root, languages=tuple(languages), world=world, sets=ordered)


__all__ = [
    "SetValidationError",
    "load_all",
    "load_languages",
    "load_set",
    "load_world",
]
