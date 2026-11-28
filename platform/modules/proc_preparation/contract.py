"""proc_preparation public contract: `prepare`, a pure read that asks the next question or prepares the answer."""
from modules.proc_preparation.models import (
    ORDER, SKIPPABLE, Choice, DocumentItem, Missing, PlannedStep, PreparationAnswer, PreparationInput,
    PreparationQuestion, PreparationSentence, Problem,
)
from modules.proc_preparation.service import prepare

SCHEMA = "proc_preparation"  # reserved: stores nothing

__all__ = ["ORDER", "SCHEMA", "SKIPPABLE", "Choice", "DocumentItem", "Missing", "PlannedStep", "PreparationAnswer",
           "PreparationInput", "PreparationQuestion", "PreparationSentence", "Problem", "prepare"]
