"""Facts in English: the citation names the language of its source text, never the reply language."""
from modules.proc_legal_assistant.facts import article_facts, cite, search_facts
from modules.proc_legal_assistant.models import Citation
from modules.proc_legal_assistant.texts import TEXTS
from modules.proc_legal_assistant.tests.test_facts import AS_OF, FR_TEXT, Recorder, hit, lookup, state

RULE = "article_50_thresholds"
EN_REMARK = TEXTS["remark_excerpt_other_language"]["en"]


def _bound():
    return Recorder(corpus_text_id=lambda key: "fictif-decret")


def test_article_citation_in_english():
    rec = _bound()
    rec.articles = {("fictif-decret", "50"): lookup()}
    facts = cite(RULE, state(), lang="en", as_of=AS_OF, ports=rec.ports)
    citation = facts.citations[0]
    assert citation.language == "fr" and citation.excerpt == FR_TEXT
    assert facts.remarks == [EN_REMARK]
    assert facts.sentences[0].text.startswith("Article 50, version v1 (")


def test_article_facts_in_english_cite_the_french_text():
    rec = _bound()
    rec.articles = {("fictif-decret", "50"): lookup()}
    facts = article_facts("50", lang="en", as_of=AS_OF, ports=rec.ports)
    assert facts.citations[0].language == "fr" and facts.remarks == [EN_REMARK]
    assert facts.sentences[0].text == TEXTS["article"]["en"].format(article="50", version="v1")


def test_arabic_only_text_in_english():
    rec = _bound()
    rec.articles = {("fictif-decret", "50"): lookup(fr=None, ar="نص قصير")}
    facts = cite(RULE, state(), lang="en", as_of=AS_OF, ports=rec.ports)
    assert facts.citations[0].language == "ar" and facts.citations[0].excerpt == "نص قصير"
    assert facts.remarks == [EN_REMARK]


def test_french_wins_over_arabic_in_english():
    rec = _bound()
    rec.articles = {("fictif-decret", "50"): lookup(ar="نص")}
    assert cite(RULE, state(), lang="en", as_of=AS_OF, ports=rec.ports).citations[0].language == "fr"


def test_arabic_reply_prefers_arabic_without_remark():
    rec = _bound()
    rec.articles = {("fictif-decret", "50"): lookup(ar="نص")}
    facts = cite(RULE, state(), lang="ar", as_of=AS_OF, ports=rec.ports)
    assert facts.citations[0].language == "ar" and facts.remarks == []


def test_both_texts_missing_names_the_first_source_not_the_reply_language():
    rec = _bound()
    rec.articles = {("fictif-decret", "50"): lookup(fr=None)}
    citation = cite(RULE, state(), lang="en", as_of=AS_OF, ports=rec.ports).citations[0]
    assert citation.language == "fr" and citation.excerpt is None


def test_missing_article_citation_in_english():
    rec = _bound()  # the text id is known, the article is absent
    facts = cite(RULE, state(), lang="en", as_of=AS_OF, ports=rec.ports)
    citation = facts.citations[0]
    assert isinstance(citation, Citation) and citation.language == "fr" and citation.excerpt is None
    assert [c.kind for c in facts.conflicts] == ["citation_missing"]
    assert facts.sentences[0].text.startswith("Article 50 (")
    assert "en" not in {c.language for c in facts.citations}


def test_unloaded_corpus_citation_in_english():
    facts = cite(RULE, state(), lang="en", as_of=AS_OF, ports=Recorder().ports)
    citation = facts.citations[0]
    assert citation.language == "fr" and citation.version_basis == "not_loaded"
    assert facts.remarks == [TEXTS["remark_decree_not_loaded"]["en"]]
    assert facts.sentences[0].text.startswith("Article 50 (")


def test_search_uses_french_corpus_for_english():
    rec = Recorder(search=lambda query, **kw: rec.search_calls.append({"query": query, **kw}) or [hit()])
    facts = search_facts("a question", lang="en", ports=rec.ports)
    assert rec.search_calls[0]["language"] == "fr"
    assert facts.citations[0].language == "fr"
