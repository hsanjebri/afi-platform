import time
from pathlib import Path

import pytest

from modules.dalila_activities import clauses, vocabulary
from modules.dalila_activities.clauses import classify, propose, segment
from modules.dalila_activities.contract import ProposedRow
from modules.dalila_activities.vocabulary import load_vocabulary, normalise

SHIPPED = Path(vocabulary.__file__).parent / "config" / "activities.yaml"


@pytest.fixture(scope="module")
def vocab():
    return load_vocabulary(SHIPPED)


def rows_of(vocab, text, page=1):
    return propose(vocab, text, page)


def triples(proposal):
    return [(r.kind, r.activity_id, r.other_activity_id, r.status) for r in proposal.rows]


# ---------------------------------------------------------------- statuses

def test_forbidden_sentence(vocab):
    p = rows_of(vocab, "Les industries chimiques sont interdites dans la zone industrielle.", page=4)
    assert triples(p) == [("activity", "chemical", None, "forbidden")]
    assert p.rows[0].page == 4 and p.rows[0].condition is None and p.skipped == {}


def test_negated_allowed_is_forbidden(vocab):
    p = rows_of(vocab, "Les activités de cimenterie ne sont pas autorisées dans la zone.")
    assert triples(p) == [("activity", "building_materials", None, "forbidden")]
    p = rows_of(vocab, "Une briqueterie n'est pas admise dans cette zone d'activités.")
    assert triples(p) == [("activity", "building_materials", None, "forbidden")]
    p = rows_of(vocab, "Les activités de tannerie sont non autorisées dans la zone.")
    assert triples(p) == [("activity", "leather_footwear", None, "forbidden")]


def test_allowed_sentence(vocab):
    p = rows_of(vocab, "Les entrepôts sont autorisés dans la zone.")
    assert triples(p) == [("activity", "logistics_storage", None, "allowed")]
    p = rows_of(vocab, "Les huileries peuvent être implantées dans les lots du nord.")
    assert triples(p) == [("activity", "agro_food", None, "allowed")]


def test_conditional_keeps_the_condition_text(vocab):
    text = "Les industries textiles sont autorisées sous réserve d’un traitement des eaux usées avant rejet."
    p = rows_of(vocab, text)
    assert triples(p) == [("activity", "textile_clothing", None, "conditional")]
    assert p.rows[0].condition == "sous réserve d’un traitement des eaux usées avant rejet."
    assert p.rows[0].condition in text


def test_forbidden_except_is_conditional(vocab):
    p = rows_of(vocab, "Les tanneries sont interdites sauf dans le lot réservé à cet usage.")
    assert triples(p) == [("activity", "leather_footwear", None, "conditional")]
    assert p.rows[0].condition == "sauf dans le lot réservé à cet usage."


def test_conditional_cue_alone_is_conditional(vocab):
    p = rows_of(vocab, "Les fonderies sont soumises à autorisation préalable de la direction.")
    assert p.rows[0].status == "conditional"
    assert p.rows[0].condition.startswith("soumises à autorisation")


def test_both_cues_is_skipped_ambiguous(vocab):
    p = rows_of(vocab, "Les fonderies sont autorisées et les menuiseries sont interdites dans le même îlot.")
    assert p.rows == [] and p.skipped == {"ambiguous": 1}


def test_activity_without_cue_is_skipped(vocab):
    p = rows_of(vocab, "La cimenterie occupe une surface de deux hectares dans la zone.")
    assert p.rows == [] and p.skipped == {"no_status_cue": 1}


def test_clause_without_activity_is_ignored(vocab):
    p = rows_of(vocab, "Le stationnement des véhicules est interdit sur les voies de desserte.")
    assert p.rows == [] and p.skipped == {}


def test_two_activities_give_two_rows(vocab):
    p = rows_of(vocab, "Les imprimeries et les papeteries sont autorisées dans la zone.")
    assert triples(p) == [("activity", "miscellaneous_industry", None, "allowed")]  # same activity: one row
    p = rows_of(vocab, "Les imprimeries et les tanneries sont autorisées dans la zone.")
    assert triples(p) == [("activity", "miscellaneous_industry", None, "allowed"),
                          ("activity", "leather_footwear", None, "allowed")]
    assert p.rows[0].quote == p.rows[1].quote


def test_adjacency_pair_and_single(vocab):
    p = rows_of(vocab, "Les industries chimiques sont interdites à proximité des industries agroalimentaires.")
    assert triples(p) == [("adjacency", "chemical", "agro_food", "forbidden")]
    p = rows_of(vocab, "Les abattoirs sont interdits à proximité des limites de la zone.")
    assert triples(p) == [("adjacency", "agro_food", None, "forbidden")]
    p = rows_of(vocab, "Les fonderies sont interdites voisines des tanneries et des textiles, sauf accord écrit.")
    assert triples(p) == [("adjacency", "mechanical_metal", "leather_footwear", "conditional"),
                          ("adjacency", "mechanical_metal", "textile_clothing", "conditional")]
    assert all(r.condition == "sauf accord écrit." for r in p.rows)


def test_allowed_adjacency_is_skipped(vocab):
    p = rows_of(vocab, "Les entrepôts sont autorisés à proximité des imprimeries.")
    assert p.rows == [] and p.skipped == {"allowed_adjacency": 1}


def test_text_that_only_resembles_a_cue_proposes_nothing(vocab):
    for text in [
        "La préautorisation des travaux de la cimenterie est suivie par le service technique.",
        "Le tracé de la voie qui dessert la cimenterie est inadmissible sur ce plan.",
        "L’autorité de gestion examine l’implantation de la cimenterie chaque année.",
        "La cimenterie existante est une entreprise nommée Sauvegarde et Cie.",
    ]:
        p = rows_of(vocab, text)
        assert p.rows == [], text


def test_classify_unit(vocab):
    cues = vocab.cues
    assert classify(normalise("interdit"), cues) == "forbidden"
    assert classify(normalise("non autorisé"), cues) == "forbidden"
    assert classify(normalise("autorisé"), cues) == "allowed"
    assert classify(normalise("autorisé mais interdit"), cues) == "ambiguous"
    assert classify(normalise("rien"), cues) == "no_status_cue"
    assert classify(normalise("interdit sauf accord"), cues) == "conditional"


def test_duplicates_within_a_page_are_dropped(vocab):
    text = ("Les tanneries sont interdites dans la zone.\n\nLes tanneries sont interdites dans la zone nord.\n\n"
            "Les tanneries sont autorisées dans la zone sud.")
    p = rows_of(vocab, text)
    assert triples(p) == [("activity", "leather_footwear", None, "forbidden"),
                          ("activity", "leather_footwear", None, "allowed")]


# ---------------------------------------------------------------- the quote (rule R2)

PAGE = (
    "CAHIER DES CHARGES  \n\n  Article 4 : activités \n"
    "- Les industries chimiques sont interdites dans la zone ;\n"
    "- Les entrepôts frigorifiques sont autorisés   sous réserve d’un\navis du gestionnaire.  Les tanneries "
    "sont interdites.\n3) Les céramiques sont admises au sud.\n\n"
    "Les huileries ne peuvent être implantées\nà moins de 100 mètres des habitations voisines.\n"
)


def test_quote_is_an_exact_slice_of_the_page(vocab):
    p = rows_of(vocab, PAGE, page=7)
    assert len(p.rows) >= 5
    for row in p.rows:
        assert isinstance(row, ProposedRow) and row.page == 7
        assert row.quote in PAGE  # byte for byte, with its original spacing, accents and apostrophes
        start = PAGE.index(row.quote)
        assert PAGE[start:start + len(row.quote)] == row.quote == row.quote.strip()
        assert 10 <= len(row.quote) <= 1000
        if row.condition is not None:
            assert row.condition in row.quote
    quotes = {r.quote for r in p.rows}
    assert "Les entrepôts frigorifiques sont autorisés   sous réserve d’un\navis du gestionnaire." in quotes


def test_every_status_is_valid_on_the_row(vocab):
    p = rows_of(vocab, PAGE)
    for row in p.rows:
        assert (row.status == "conditional") == (row.condition is not None and row.condition.strip() != "")
        assert not (row.kind == "adjacency" and row.status == "allowed")


# ---------------------------------------------------------------- segmentation

def test_clause_of_9_chars_dropped_10_kept():
    assert segment("abcdefghi") == []
    assert segment("abcdefghij") == [(0, 10)]
    assert segment("ab cd ef gh i") == []
    assert segment("ab cd ef gh ij") == [(0, 14)]


def test_long_clause_cut_at_1000():
    word = "mot "
    text = word * 500  # 2000 characters, one clause
    parts = segment(text)
    assert len(parts) == 2
    first = text[parts[0][0]:parts[0][1]]
    assert len(first) <= 1000 and parts[0][1] > 990
    assert text[parts[0][1]].isspace()
    assert all(text[s:e] == text[s:e].strip() for s, e in parts)
    exact = ("a" * 99 + " ") * 10  # 1000 characters, trims to 999: not cut
    assert len(segment(exact)) == 1
    assert segment("a" * 1010) == [(0, 1000), (1000, 1010)]  # no whitespace: hard cut at 1000
    assert segment("a" * 1009) == [(0, 1000)]  # the 9-character rest is dropped


def test_bullets_and_semicolons_split():
    text = ("Premier alinéa de la liste\n- deuxième élément de liste\n• troisième élément ici\n"
            "a) quatrième élément ici\n1. cinquième élément ici\nI. sixième élément ici; septième élément ici")
    got = [text[s:e] for s, e in segment(text)]
    assert got == ["Premier alinéa de la liste", "deuxième élément de liste", "troisième élément ici",
                   "quatrième élément ici", "cinquième élément ici", "sixième élément ici", "septième élément ici"]


def test_blank_lines_and_sentences_split():
    text = "Première phrase du texte. Deuxième phrase du texte.\n\nTroisième bloc du texte. 12 lots restent libres."
    got = [text[s:e] for s, e in segment(text)]
    assert got == ["Première phrase du texte.", "Deuxième phrase du texte.", "Troisième bloc du texte.",
                   "12 lots restent libres."]
    flat = "la surface est de 5.5 hectares en tout. ensuite la suite"
    assert [flat[s:e] for s, e in segment(flat)] == [flat]


def test_sentence_end_then_line_break_cuts_like_a_space(vocab):
    text = "Les tanneries sont interdites dans la zone.\nLes entrepôts sont autorisés dans la zone."
    assert [text[s:e] for s, e in segment(text)] == [
        "Les tanneries sont interdites dans la zone.", "Les entrepôts sont autorisés dans la zone."]
    p = rows_of(vocab, text)
    assert triples(p) == [("activity", "leather_footwear", None, "forbidden"),
                          ("activity", "logistics_storage", None, "allowed")]
    assert p.skipped == {}
    spaced = "Les tanneries sont interdites dans la zone. \n  Les entrepôts sont autorisés dans la zone."
    assert triples(rows_of(vocab, spaced)) == triples(p)


def test_line_break_inside_a_sentence_does_not_cut():
    text = "Les entrepôts sont autorisés\ndans la zone nord\navec une surface limitée."
    assert [text[s:e] for s, e in segment(text)] == [text]


# ---------------------------------------------------------------- linear time

def _cpu(fn, *args) -> float:
    best = float("inf")
    for _ in range(3):
        t = time.process_time()
        fn(*args)
        best = min(best, time.process_time() - t)
    return best


CRAFTED = {
    "dots": lambda n: ". " * n,
    "dots_and_spaces": lambda n: ".  " + " " * n + "x",
    "blank_lines": lambda n: "\n \n" * n,
    "bullets": lambda n: "- a)\n" * n,
    "semicolons": lambda n: ";" * n,
    "spaces_then_newline": lambda n: "\n" + " " * n,
    "no_whitespace": lambda n: "a" * n,
    "cue_stream": lambda n: "interdit autorisé sauf voisin " * n,
    "clauses": lambda n: "Les tanneries sont interdites à proximité des fonderies sauf accord. " * n,
    "accents": lambda n: "é́ " * n,
}


@pytest.mark.parametrize("name", sorted(CRAFTED))
def test_patterns_run_in_linear_time(vocab, name):
    small_n, big_n = 2_000, 16_000
    small_text, big_text = CRAFTED[name](small_n), CRAFTED[name](big_n)
    t_small = max(_cpu(propose, vocab, small_text, 1), 0.005)
    t_big = _cpu(propose, vocab, big_text, 1)
    # linear growth is about 8x; quadratic would be about 64x
    assert t_big < 25 * t_small, (name, t_small, t_big)
    assert t_big < 10.0
