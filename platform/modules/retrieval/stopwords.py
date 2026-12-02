"""Function words left out of the full-text half of a search (French, Arabic, English).

The full-text half ORs every word of the question; with the 'simple' configuration « quel est le plafond des
pénalités de retard » then ranks long passages full of « de », « le », « des » above the short passage that
answers. Only the lexical query is filtered; the vector half still reads the whole question, and a question made
only of function words keeps them all.
"""

FRENCH = frozenset("""
a à au aux avec ce ces cet cette d de des du elle en est et il ils je l la le les leur lui m ma mais me mes moi
mon n ne nos notre nous on ou où par pas pour qu que quel quelle quelles quels qui s sa se ses si son sont sur t
ta te tes toi ton tu un une vos votre vous y été être avoir ont sont faut peut comment combien quoi dans
""".split())

ARABIC = frozenset("""
في من إلى الى على عن مع هل ما ماذا متى كيف كم أي اي هو هي هم ذلك هذه هذا التي الذي الذين أو او و ثم قد لا لم لن
إن ان أن كان كانت يكون تكون عند بين كل بعد قبل حتى شنوة شنو قداش كيفاش وقتاش علاش
""".split())

ENGLISH = frozenset("""
a an and are as at be by do does for from how in is it of on or the to what when which who why with
""".split())

ALL = FRENCH | ARABIC | ENGLISH


def content_lexemes(lexemes: list[str]) -> list[str]:
    """The lexemes without function words; all of them when nothing else is left."""
    kept = [x for x in lexemes if x not in ALL]
    return kept or lexemes
