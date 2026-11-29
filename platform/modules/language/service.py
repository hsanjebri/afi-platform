"""language implementation: each function delegates lazily to the module that implements it."""


def detect(text, *, level=None, use_model=True):
    from modules.language import detection
    return detection.detect(text, level=level, use_model=use_model)


def normalize_arabic(text):
    from modules.language import normalize
    return normalize.normalize_arabic(text)


def fact_tokens(text):
    from modules.language import lexicon, tokens
    return [f"{t.kind}:{t.canonical}" for t in tokens.fact_tokens(text, lexicon.ARABIZI_WORDS)]


def arabizi_to_arabic(text, *, level=None, refine=False):
    from modules.language import arabizi
    return arabizi.to_arabic(text, level=level, refine=refine)


def rewrite_reply(reply, language, script, *, source_language=None, source_script=None, level=None):
    from modules.language import rewrite
    return rewrite.rewrite_reply(reply, language, script, source_language=source_language,
                                 source_script=source_script, level=level)


def evaluate_detection(items, *, use_model=False, level=None):
    from modules.language import evaluation
    return evaluation.evaluate_detection(items, use_model=use_model, level=level)


def compare_adoption_policies(items, *, level=None):
    from modules.language import evaluation
    return evaluation.compare_adoption_policies(items, level=level)


def select_adoption_policy(comparison):
    from modules.language import evaluation
    return evaluation.select_adoption_policy(comparison)
