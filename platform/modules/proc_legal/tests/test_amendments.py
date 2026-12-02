"""Amendment links between versions of one text: refusals, append-only, effective on the amending version's date."""
from datetime import date

import pytest

from modules.proc_legal.contract import (
    AmendmentRefused,
    add_amendment_link,
    get_article_with_amendments,
    list_amendments,
)
from modules.proc_legal.tests.amendment_helpers import TEXT, corpus  # noqa: F401


def link(frm, to, kind="amends"):
    return add_amendment_link(TEXT, frm, to, kind, "legal.admin")


def refused(frm, to, kind="amends", text=TEXT):
    with pytest.raises(AmendmentRefused) as exc:
        add_amendment_link(text, frm, to, kind, "legal.admin")
    return exc.value.reason


def test_link_is_stored_with_kind_and_effective_date(corpus):
    stored = link("v1", "v2", "supersedes")
    assert (stored.from_version, stored.to_version, stored.kind) == ("v1", "v2", "supersedes")
    assert stored.effective_on == date(2021, 6, 1) and stored.link_id == 1 and stored.at is not None


def test_unknown_version_and_text_and_kind_are_refused(corpus):
    assert refused("v1", "v9") == "unknown_version"
    assert refused("v9", "v1") == "unknown_version"
    assert refused("v1", "v2", text="absent") == "unknown_text"
    assert refused("v1", "v2", kind="deletes") == "unknown_kind"
    assert list_amendments(TEXT) == []


def test_self_link_is_refused(corpus):
    assert refused("v2", "v2") == "same_version"


def test_cycle_is_refused_directly_and_through_a_chain(corpus):
    link("v1", "v2")
    assert refused("v2", "v1") == "cycle"
    link("v2", "v3")
    assert refused("v3", "v1") == "cycle"
    assert [(l.from_version, l.to_version) for l in list_amendments(TEXT)] == [("v1", "v2"), ("v2", "v3")]


def test_a_diamond_is_not_a_cycle(corpus):
    link("v1", "v2")
    link("v1", "v3")
    link("v2", "v3")
    assert len(list_amendments(TEXT)) == 3


def test_duplicate_link_is_refused(corpus):
    link("v1", "v2")
    assert refused("v1", "v2", "repeals") == "duplicate_link"


def test_link_takes_effect_on_the_amending_versions_effective_date(corpus):
    link("v1", "v2")
    assert list_amendments(TEXT, at=date(2021, 5, 31)) == []          # the day before
    assert len(list_amendments(TEXT, at=date(2021, 6, 1))) == 1        # the day of
    assert len(list_amendments(TEXT, at=date(2021, 6, 2))) == 1


def test_article_with_amendments_separates_all_links_from_those_in_force(corpus):
    link("v1", "v2")
    link("v2", "v3")
    before = get_article_with_amendments(TEXT, "1", at=date(2021, 5, 31))
    assert before.article.version == "v1"
    assert len(before.amendments) == 2 and before.in_force == []
    day = get_article_with_amendments(TEXT, "1", at=date(2021, 6, 1))
    assert day.article.version == "v2" and [l.to_version for l in day.in_force] == ["v2"]
    unknown = get_article_with_amendments(TEXT, "99")
    assert unknown.article is None and len(unknown.amendments) == 2


def test_links_are_append_only_in_the_store(corpus):
    from modules.proc_legal import notes
    link("v1", "v2")
    store = notes.store()
    assert not hasattr(store, "update_amendment") and not hasattr(store, "delete_amendment")
    first = list_amendments(TEXT)[0]
    link("v2", "v3")
    assert list_amendments(TEXT)[0] == first
