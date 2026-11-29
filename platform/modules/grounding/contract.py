"""Public door of the grounding module: pure checks, no state, no model call."""

from modules.grounding.numerals import is_number_word, word_problems
from modules.grounding.reply import PROBLEM_KINDS, SEPARATORS, grounding_problems
from modules.grounding.source import SOURCE_PROBLEM_KINDS, SourceFact, extract_facts, source_problems

__all__ = [
    "PROBLEM_KINDS",
    "SEPARATORS",
    "SOURCE_PROBLEM_KINDS",
    "SourceFact",
    "extract_facts",
    "grounding_problems",
    "is_number_word",
    "source_problems",
    "word_problems",
]
