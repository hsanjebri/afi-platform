"""URLs wherever they start, bare domains, ordered numeric facts, month-name dates, handles; D pinned behaviour."""
import pytest

from modules.inference import contract as inference
from modules.language import arabizi, detection, inference_port, lexicon, rewrite, tokens
from modules.language.contract import Rewrite
from modules.language.tests.timing import bounded
from modules.language.detection import detect


def facts(text):
    return [f"{t.kind}:{t.canonical}" for t in tokens.fact_tokens(text, lexicon.ARABIZI_WORDS)]


def _result(text):
    usage = inference.CallUsage(provider="fake", model="fake-1", latency_ms=1, trace_id="t")
    return inference.GenerateResult(task="language.rewrite_reply", text=text, usage=usage)


def _run(monkeypatch, reply, output, language="fr", script="Latn"):
    monkeypatch.setattr(inference, "generate", lambda request: _result(output))
    return rewrite.rewrite_reply(reply, language, script)


def _rejected(out, reply, reason="facts_changed"):
    assert isinstance(out, Rewrite)
    assert out.text == reply and out.rewritten is False and out.reason == reason


# ------------------------------------------------------------------ B1 URLs

@pytest.mark.parametrize("text,url", [
    ("Voir:https://example.tn/accueil", "https://example.tn/accueil"),
    ("Voir:(https://example.tn/a)", "https://example.tn/a"),
    ("Voir[https://example.tn/a]", "https://example.tn/a"),
    ('Voir"https://example.tn/a"', "https://example.tn/a"),
    ("Voir:HTTPS://Example.TN/a", "HTTPS://Example.TN/a"),
    ("Voir:www.example.tn/a", "www.example.tn/a"),
    ("Voir WWW.Example.tn", "WWW.Example.tn"),
    ("Voir marches.gov.tn/ao/12", "marches.gov.tn/ao/12"),
    ("Voir example.com", "example.com"),
    ("Voir:example.org", "example.org"),
    ("Voir example.net, puis", "example.net"),
    ("Voir example.fr.", "example.fr"),
])
def test_url_recognised_wherever_it_starts(text, url):
    assert [(t.kind, t.raw) for t in tokens.fact_tokens(text, frozenset())] == [("url", url)]


def test_not_urls():
    for text in ("fin.Merci", "Bonjour.Madame", "version 1.5", "e.g. voir", "awww.b"):
        assert [t for t in tokens.fact_tokens(text, frozenset()) if t.kind == "url"] == [], text


def test_url_directly_after_colon_changed_is_rejected(monkeypatch):
    reply = "Voir:https://example.tn/accueil pour le dossier prêt."
    _rejected(_run(monkeypatch, reply, "See:https://example.tn/autre for the file that is ready.", "en"), reply)
    ok = _run(monkeypatch, reply, "See:https://example.tn/accueil for the file that is ready.", "en")
    assert ok.rewritten is True


def test_changed_bare_domain_is_rejected(monkeypatch):
    reply = "Le dossier est prêt, voir example.tn/accueil pour la suite."
    _rejected(_run(monkeypatch, reply, "The file is ready, see example.com/accueil for more.", "en"), reply)
    _rejected(_run(monkeypatch, reply, "The file is ready, see exemple.tn/accueil for more.", "en"), reply)
    assert _run(monkeypatch, reply, "The file is ready, see example.tn/accueil for more.", "en").rewritten is True


def test_bare_domain_scan_is_linear():
    for text in ("a.b." * 100000, ("ab." * 60000) + "tn", "x" * 200000 + ".tn", "http " * 100000, "www." * 100000):
        with bounded("bare_domain.%s" % text[:6]):
            tokens.fact_tokens(text, frozenset())


# ------------------------------------------------------------------ B2 order

SWAPS = [
    ("Le montant est 100 TND et le reste 200 TND.", "The amount is 200 TND and the rest 100 TND."),
    ("Le lot 4 coûte 15 dinars de plus que le lot 9.", "Lot 9 costs 15 dinars more than lot 4."),
    ("Ouverture le 12/03/2026 puis clôture le 20/03/2026.", "Opening on 20/03/2026 then closing on 12/03/2026."),
    ("Il y a 12 offres pour un budget de 5000 TND.", "There are 5000 offers for a budget of 12 TND."),
]


@pytest.mark.parametrize("reply,output", SWAPS)
def test_reordered_numeric_facts_are_rejected(monkeypatch, reply, output):
    _rejected(_run(monkeypatch, reply, output, "en"), reply)


def test_identifiers_keep_the_multiset_comparison(monkeypatch):
    reply = "Le lot7 coûte 100 TND et le lot8 coûte 200 TND."
    # identifiers may move, the numbers keep their order
    assert _run(monkeypatch, reply, "The lot8 and lot7 cost 100 TND and 200 TND.", "en").rewritten is True
    _rejected(_run(monkeypatch, reply, "The lot8 costs 200 TND and lot7 costs 100 TND.", "en"), reply)
    _rejected(_run(monkeypatch, reply, "The lot7 and lot7 cost 100 TND and 200 TND.", "en"), reply)


# ------------------------------------------------------------------ B3 month-name dates

SAME_DATE = ["27 novembre 2026", "27 November 2026", "November 27, 2026", "27. November 2026", "27 Kasım 2026",
             "٢٧ نوفمبر ٢٠٢٦", "27 نوفمبر 2026", "le 27 NOVEMBRE 2026"]


def test_same_date_in_five_languages_has_one_canonical_value():
    for text in SAME_DATE:
        assert [f for f in facts(text) if f.startswith("date:")] == ["date:2026-11-27"], text
        assert facts(text) == ["date:2026-11-27"], text


def test_different_month_or_day_differs():
    assert facts("27 décembre 2026") == ["date:2026-12-27"] != facts("27 novembre 2026")
    assert facts("28 novembre 2026") != facts("27 novembre 2026")
    assert facts("27 novembre 2027") != facts("27 novembre 2026")


MONTHS_BY_LANGUAGE = {
    "fr": "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
    "en": "January February March April May June July August September October November December",
    "de": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember",
    "tr": "Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık",
    "ar": "يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر",
    "ar-maghreb": "جانفي فيفري مارس أفريل ماي جوان جويلية أوت سبتمبر أكتوبر نوفمبر ديسمبر",
}


@pytest.mark.parametrize("language", sorted(MONTHS_BY_LANGUAGE))
def test_month_tables_give_the_month_number(language):
    for number, name in enumerate(MONTHS_BY_LANGUAGE[language].split(), start=1):
        assert facts(f"15 {name} 2026") == [f"date:2026-{number:02d}-15"], (language, name)


def test_month_name_without_day_or_year_is_not_a_fact():
    for text in ("en novembre", "November is cold", "mai", "ماي", "le mois de mars est long"):
        assert facts(text) == [], text


def test_partial_dates_are_facts_with_placeholders():
    assert facts("le 27 mars") == ["date:XXXX-03-27"]
    assert facts("en mars 2026") == ["date:2026-03-XX"]
    assert facts("5 mai 2026 et 6 juin 2027") == ["date:2026-05-05", "date:2027-06-06"]


def test_month_name_date_in_rewrite_both_directions(monkeypatch):
    reply = "La date limite est le 27 novembre 2026 pour le dépôt."
    ok = _run(monkeypatch, reply, "The deadline is 27 November 2026 for the filing.", "en")
    assert ok.rewritten is True
    ok = _run(monkeypatch, reply, "آخر أجل هو ٢٧ نوفمبر ٢٠٢٦ للإيداع.", "ar", "Arab")
    assert ok.rewritten is True
    _rejected(_run(monkeypatch, reply, "The deadline is 27 December 2026 for the filing.", "en"), reply)
    _rejected(_run(monkeypatch, reply, "The deadline is 28 November 2026 for the filing.", "en"), reply)
    _rejected(_run(monkeypatch, reply, "The deadline is in November for the filing.", "en"), reply)


# ------------------------------------------------------------------ B4 separators

def test_equal_value_separator_reformat_is_accepted(monkeypatch):
    reply = "Le montant est de 12,50 TND pour le dossier."
    assert _run(monkeypatch, reply, "The amount is 12.50 TND for the file.", "en").rewritten is True


# ------------------------------------------------------------------ B5 handles

def test_changed_handle_rejected_in_rewrite(monkeypatch):
    reply = "Écrivez à @user pour le dossier prêt."
    _rejected(_run(monkeypatch, reply, "Write to @usr for the file that is ready.", "en"), reply)
    _rejected(_run(monkeypatch, reply, "Write to for the file that is ready.", "en"), reply)
    assert _run(monkeypatch, reply, "Write to @user for the file that is ready.", "en").rewritten is True


def test_changed_hashtag_rejected_in_rewrite(monkeypatch):
    reply = "Voir #appel pour le dossier prêt."
    _rejected(_run(monkeypatch, reply, "See #appels for the file that is ready.", "en"), reply)


def test_changed_handle_rejected_in_refinement(monkeypatch):
    def generate(request):
        usage = inference.CallUsage(provider="fake", model="fake-1", latency_ms=1, trace_id="t")
        return inference.GenerateResult(task="language.arabizi_refine", text="نحب @usr", usage=usage)

    monkeypatch.setattr(inference, "generate", generate)
    out = arabizi.to_arabic("n7eb @user", refine=True)
    assert out.text == "نحب @user" and out.refined is False and out.model_status == "rejected"


# ------------------------------------------------------------------ D pinned behaviour

def test_convert_lexicon_letter_only_words_convert():
    out = arabizi.to_arabic("barcha behi lazem")
    assert out.text == "بارشا بهي لازم" and out.converted_words == 3
    assert {"barcha", "behi", "lazem"} <= lexicon.CONVERT_LEXICON


def test_script_share_ignores_fact_tokens(monkeypatch):
    ident = "TEST-LONG-IDENTIFIER-0042-ABCDEFGHIJKLMNOP"
    reply = f"The tender {ident} is ready today for the committee."
    output = f"المناقصة {ident} جاهزة اليوم للجنة."
    out = _run(monkeypatch, reply, output, "ar", "Arab")
    assert out.rewritten is True and out.reason == "rewritten"
    # without the identifier the Latin letters would dominate the output; the share is read outside fact tokens
    arabic, latin = tokens.letter_counts(output)
    assert latin / (arabic + latin) > 0.4


def test_dollar_prefix_and_euro_with_space():
    assert facts("$5") == ["num:5 USD"] == facts("5 USD") == facts("5 dollars")
    assert facts("€ 5") == ["num:5 EUR"] == facts("€5") == facts("5 €")
    assert facts("$ 5") == ["num:5 USD"]


def test_lone_cues_s_cedilla_and_oe_ligature():
    assert detection._char_cues("ş") == {"tr": 2}
    assert detection._char_cues("œ") == {"fr": 1}
    assert detect("şehir şehir şehir şehir", use_model=False).language == "tr"
    assert detect("cœur œuvre", use_model=False).language == "fr"


def test_detection_reads_only_the_first_10000_characters():
    assert detection.MAX_DETECT_CHARS == 10000
    head = "nous avons besoin du délai pour cette offre merci "
    head = (head * 300)[:10000]
    tail = " 3aslema barcha 3andi ya5i sba7 3lech" * 300
    assert detect(head + tail, use_model=False) == detect(head, use_model=False)
    assert detect(head + tail, use_model=False).language == "fr"


def test_only_500_characters_go_to_the_model(monkeypatch):
    assert detection.MODEL_TEXT_CHARS == 500
    seen = []

    def decide(request):
        seen.append(request)
        raise RuntimeError("no model")

    monkeypatch.setattr(inference, "decide", decide)
    text = "mkdj qsdf " * 400
    detect(text)
    assert len(seen) == 1 and seen[0].messages[1].content == text[:500]


def test_particle_strip_floor(monkeypatch):
    # a cue of one letter exists only in this experiment: the strip never leaves fewer than two letters
    monkeypatch.setitem(detection._ARAB["ayl"], "ش", 1)
    assert detection._arab_lookup("ش") == {"ayl": 1}
    assert detection._arab_lookup("وش") == {}
    assert detection._arab_lookup("ومش") == {"ayl": 1}  # two letters left: stripped
    assert detection._arab_lookup("وفش") == {}  # a one-letter cue behind two particles is not read


def _decision(choice, probabilities):
    class Fake:
        pass

    d = Fake()
    d.choice, d.probabilities = choice, probabilities
    return d


def test_model_choice_outside_the_options_is_rejected(monkeypatch):
    monkeypatch.setattr(inference_port, "call_decide",
                        lambda *a, **k: (_decision("de", {"de": 0.99, "fr": 0.01}), "used"))
    found = detect("3aslema nous avons besoin du délai pour cette offre merci")  # options: aeb and fr only
    assert found.model_status == "rejected" and found.decided_by == "code" and found.model_choice is None


def test_refinement_of_a_text_with_no_letters_makes_no_call(monkeypatch):
    seen = []
    monkeypatch.setattr(inference, "generate", lambda request: seen.append(request))
    out = arabizi.to_arabic("12 34 !!", refine=True)
    assert seen == [] and out.refined is False and out.model_status == "not_needed" and out.text == "12 34 !!"
