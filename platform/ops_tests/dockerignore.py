"""Docker-free reimplementation of Docker's .dockerignore matching (moby patternmatcher).

Pure Python, no dependency. A path is excluded when the last pattern that matches it, or any of
its parent directories, is not an exception (`!`).
"""

import posixpath
import re
from dataclasses import dataclass

CONTEXTS = {"root": ".", "web": "web", "postgres": "docker/postgres"}


@dataclass(frozen=True)
class Pattern:
    text: str  # cleaned pattern, without the leading "!"
    exclusion: bool  # True for a "!" line: the path is admitted
    regex: re.Pattern[str]

    def matches(self, path: str) -> bool:
        return self.regex.fullmatch(path) is not None


def _clean(value: str) -> str:
    """Like Go filepath.Clean, then drop leading slashes (a pattern is always context-relative)."""
    cleaned = posixpath.normpath(value) if value else "."
    return cleaned.lstrip("/")


def _compile(pattern: str) -> re.Pattern[str]:
    out: list[str] = []
    i, n = 0, len(pattern)
    while i < n:
        char = pattern[i]
        if char == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                i += 1
                while i + 1 < n and pattern[i + 1] == "*":
                    i += 1
                if i + 1 < n and pattern[i + 1] == "/":
                    i += 1
                    out.append("(.*/)?")  # "**/" matches zero or more directories
                else:
                    out.append(".*")
            else:
                out.append("[^/]*")
        elif char == "?":
            out.append("[^/]")
        elif char == "[":
            end = pattern.find("]", i + 2)
            if end == -1:
                out.append(re.escape(char))
            else:
                out.append(pattern[i : end + 1])
                i = end
        elif char == "\\":
            i += 1
            if i < n:
                out.append(re.escape(pattern[i]))
            else:
                out.append(re.escape("\\"))
        else:
            out.append(re.escape(char))
        i += 1
    return re.compile("".join(out), re.DOTALL)


def read_patterns(text: str) -> list[Pattern]:
    patterns: list[Pattern] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        exclusion = line.startswith("!")
        if exclusion:
            line = line[1:].strip()
        cleaned = _clean(line)
        if cleaned in ("", "."):
            continue
        patterns.append(Pattern(cleaned, exclusion, _compile(cleaned)))
    return patterns


def is_excluded(path: str, patterns: list[Pattern]) -> bool:
    """True when `path` (relative to the context) does not enter the build context."""
    path = _clean(path)
    parts = path.split("/")
    candidates = ["/".join(parts[: k + 1]) for k in range(len(parts))]  # parents first, path last
    excluded = False
    for pattern in patterns:
        if any(pattern.matches(candidate) for candidate in candidates):
            excluded = not pattern.exclusion
    return excluded
