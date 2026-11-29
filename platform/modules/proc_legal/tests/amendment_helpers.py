"""Fictitious corpus for the amendment and note tests: invented text, memory store."""
from datetime import date

import pytest

from modules.proc_legal import service
from modules.proc_legal.contract import LegalSource, SourceArticle, import_source

TEXT = "fictif-amend"


def version(name: str, effective: date, text: str = "Texte fictif.") -> LegalSource:
    return LegalSource(
        text_id=TEXT, title="Texte fictif pour amendements (invente)", rank="decree", label="legal", version=name,
        effective_date=effective, language="fr", fictitious=True,
        articles=[SourceArticle(key="1", heading="Article 1", text=f"{text} {name}")])


@pytest.fixture
def corpus():
    """Three fictitious versions: v1 (2020-01-01), v2 (2021-06-01), v3 (2022-03-15)."""
    service._reset_memory()
    for name, day in (("v1", date(2020, 1, 1)), ("v2", date(2021, 6, 1)), ("v3", date(2022, 3, 15))):
        import_source(version(name, day))
    yield
    service._reset_memory()
