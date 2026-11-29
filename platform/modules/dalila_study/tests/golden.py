"""The sha256 of the PDF of the fixed sample study, per language.

Run `python -m modules.dalila_study.tests.golden` from `platform/`: it exits 0 and prints `golden ok` when the
bytes match, so a difference between environments (CI, the built image) fails loudly. After a deliberate change
of the renderer, a font or a pinned library, run `python -m modules.dalila_study.tests.golden --print` and copy
the three digests into GOLDEN.
"""
import hashlib
import sys

from modules.dalila_study.contract import LANGUAGES, render_study
from modules.dalila_study.tests.sample_study import sample_study

GOLDEN = {
    "fr": "2a958b4b776960fe6968a24e275134d04aaaffb81273d53627a728da2825be25",
    "ar": "b9cd02e994615410acdae63236196ef9faf6a0efa3d0ece49aed415614fcc5c8",
    "en": "71d313bfbae9422ac0ca9ffeb5eb636fac1a87266174e63662250690cc2cfabd",
}


def digests() -> dict[str, str]:
    study = sample_study()
    return {lang: hashlib.sha256(render_study(study, lang)).hexdigest() for lang in LANGUAGES}  # type: ignore[arg-type]


def main(argv: list[str] | None = None) -> int:
    actual = digests()
    if "--print" in (sys.argv[1:] if argv is None else argv):
        print("GOLDEN = {" + ", ".join(f'"{lang}": "{value}"' for lang, value in actual.items()) + "}")
        return 0
    for lang, value in actual.items():
        if GOLDEN.get(lang) != value:
            print(f"golden mismatch for {lang}: expected {GOLDEN.get(lang)}, got {value}", file=sys.stderr)
            return 1
    print("golden ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
