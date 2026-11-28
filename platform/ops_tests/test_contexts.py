"""Docker-free checks of the three build contexts, on the real ignore files and Dockerfiles.

Only file names and ignore rules are read: nothing under data/ is ever opened.
"""

import json
import re
from pathlib import Path

import pytest

from ops_tests.dockerignore import CONTEXTS, Pattern, is_excluded, read_patterns

REPO = Path(__file__).resolve().parents[2]
PROBE_LIST = REPO / "scripts" / "docker" / "context-probe-paths.txt"

DOCKERFILES = {
    "root": REPO / "platform" / "Dockerfile",
    "web": REPO / "web" / "Dockerfile",
    "postgres": REPO / "docker" / "postgres" / "Dockerfile",
}

SECRET_BLOCK = [
    "**/.env",
    "**/.env.*",
    "**/*.pem",
    "**/*.key",
    "**/*.p12",
    "**/*.pfx",
    "**/id_*",
    "**/*.kdbx",
    "**/.git",
    "**/__pycache__",
    "**/*.pyc",
]

EXPECTED_ADMITTED = {
    "root": [
        "platform/pyproject.toml",
        "platform/conftest.py",
        "platform/app",
        "platform/kernel",
        "platform/modules",
        "platform/scripts",
        "data/rassed/rules",
        "eval",
    ],
    "web": [
        "package.json",
        "package-lock.json",
        ".npmrc",
        "next.config.ts",
        "tsconfig.json",
        "proxy.ts",
        "app",
        "components",
        "i18n",
        "lib",
        "messages",
        "public",
    ],
    "postgres": ["Dockerfile", "initdb/20-afi-stack-marker.sh"],
}

# Every path Approach section 2 names, as "<context> <path>" (all deny, plus the allow canaries by file)
REVIEWED_DENY = {
    "web": [
        "app/.env.local",
        "lib/.env.local",
        "private.pem",
        "app/zz/server.key",
        "public/id_ed25519",
        "node_modules/zz/index.js",
        ".next/zz",
        ".env.example",
        "tests/zz.test.ts",
    ],
    "root": [
        "data/dalila/afi.sql",
        "data/dalila/zz-probe.csv",
        "data/rassed/raw/zz-probe.xlsx",
        "data/rassed/clean/zz-probe.json",
        "data/rassed/DATA_NOTES.md",
        ".env",
        "platform/.env",
        "platform/modules/zz/.env.local",
        "platform/app/private.pem",
        "data/rassed/rules/.env",
        "eval/zz/private.pem",
        ".git/config",
        "platform/ops_tests/zz.py",
        "platform/.venv/zz",
        "mobile/zz",
        "widget/zz",
        "docs/zz.md",
    ],
    "postgres": [".env", "initdb/.env", "initdb/key.pem", "zz.sql"],
}


def read_probe_list(text: str) -> list[tuple[str, str, str]]:
    entries = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        context, kind, path = line.split(maxsplit=2)
        entries.append((context, kind, path))
    return entries


def ignore_text(context: str) -> str:
    return (REPO / CONTEXTS[context] / ".dockerignore").read_text(encoding="utf-8")


def probe_failures(
    entries: list[tuple[str, str, str]], patterns_by_context: dict[str, list[Pattern]]
) -> list[str]:
    """Lines of the probe list the matcher disagrees with."""
    failures = []
    for context, kind, path in entries:
        excluded = is_excluded(path, patterns_by_context[context])
        if (kind == "deny") != excluded:
            failures.append(f"{context} {kind} {path}")
    return failures


def allowlist_problems(context: str, text: str) -> list[str]:
    """Why an ignore file is not the expected allowlist (empty when it is)."""
    rules = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    problems = []
    if not rules or rules[0] != "*":
        problems.append("first rule is not '*'")
    admitted = [r[1:] for r in rules if r.startswith("!")]
    if admitted != EXPECTED_ADMITTED[context]:
        problems.append("admitted paths differ from the expected set")
    last_bang = max((i for i, r in enumerate(rules) if r.startswith("!")), default=-1)
    if rules[last_bang + 1 :] != SECRET_BLOCK:
        problems.append("the secret block does not follow the last '!' rule")
    if any(r.startswith("!") for r in rules[last_bang + 1 :]):
        problems.append("an exception follows the secret block")
    return problems


ENTRIES = read_probe_list(PROBE_LIST.read_text(encoding="utf-8"))
REAL_PATTERNS = {name: read_patterns(ignore_text(name)) for name in CONTEXTS}


def ids(kind: str) -> list[str]:
    return [f"{c}-{p}" for c, k, p in ENTRIES if k == kind]


def params(kind: str) -> list[tuple[str, str]]:
    return [(c, p) for c, k, p in ENTRIES if k == kind]


@pytest.mark.parametrize(("context", "path"), params("deny"), ids=ids("deny"))
def test_denied_path_is_excluded(context, path):
    assert is_excluded(path, REAL_PATTERNS[context])


@pytest.mark.parametrize(("context", "path"), params("allow"), ids=ids("allow"))
def test_allowed_path_is_included(context, path):
    assert not is_excluded(path, REAL_PATTERNS[context])


def test_probe_list_is_well_formed():
    assert {c for c, _, _ in ENTRIES} == set(CONTEXTS)
    assert {k for _, k, _ in ENTRIES} == {"deny", "allow"}
    counts = {
        c: (
            sum(1 for x, k, _ in ENTRIES if x == c and k == "deny"),
            sum(1 for x, k, _ in ENTRIES if x == c and k == "allow"),
        )
        for c in CONTEXTS
    }
    assert counts == {"root": (19, 8), "web": (9, 12), "postgres": (4, 2)}


def test_probe_list_covers_reviewed_cases():
    listed = {(c, p) for c, k, p in ENTRIES if k == "deny"}
    for context, paths in REVIEWED_DENY.items():
        for path in paths:
            assert (context, path) in listed, f"{context} {path} missing from the probe list"


def test_every_context_ignore_file_is_an_allowlist():
    for context in CONTEXTS:
        assert allowlist_problems(context, ignore_text(context)) == [], context


def test_no_dockerfile_specific_ignore_files():
    found = sorted(
        str(p.relative_to(REPO))
        for base in (REPO, REPO / "platform", REPO / "web", REPO / "docker" / "postgres")
        for p in base.glob("*.dockerignore")
        if p.name != ".dockerignore"
    )
    assert found == [], "a <Dockerfile>.dockerignore would override the context-root .dockerignore"
    for dockerfile in DOCKERFILES.values():
        assert not (dockerfile.parent / f"{dockerfile.name}.dockerignore").exists()


# ---- Dockerfile parsing


def instructions(text: str) -> list[str]:
    """Logical instruction lines: continuations joined, comments and blanks dropped."""
    logical, current = [], ""
    for raw in text.splitlines():
        line = raw.strip()
        if not current and (not line or line.startswith("#")):
            continue
        if current and line.startswith("#"):
            continue
        if line.endswith("\\"):
            current += line[:-1] + " "
            continue
        logical.append((current + line).strip())
        current = ""
    if current:
        logical.append(current.strip())
    return logical


def copy_problems(
    dockerfile_text: str, patterns: list[Pattern], context_prefix: str = ""
) -> list[str]:
    """Why a Dockerfile could receive something its context did not admit (empty when none)."""
    problems = []
    stages: set[str] = set()
    for line in instructions(dockerfile_text):
        keyword, _, rest = line.partition(" ")
        keyword = keyword.upper()
        if keyword == "FROM":
            match = re.search(r"\sAS\s+(\S+)\s*$", line, re.IGNORECASE)
            if match:
                stages.add(match.group(1))
        elif keyword == "ADD":
            problems.append(f"ADD is forbidden: {line}")
        elif keyword == "COPY":
            from_stage = None
            words = rest.split()
            while words and words[0].startswith("--"):
                flag = words.pop(0)
                if flag.startswith("--from="):
                    from_stage = flag[len("--from=") :]
            if rest.lstrip().startswith("["):
                words = json.loads(rest.strip())
            if len(words) < 2:
                problems.append(f"COPY without source and destination: {line}")
                continue
            sources = words[:-1]
            if from_stage is not None:
                if from_stage not in stages:
                    problems.append(f"COPY --from is not a stage of this file: {line}")
                continue
            for source in sources:
                clean = source.removeprefix("./")
                if clean in ("", ".", "/") or clean.startswith("/") or ".." in clean.split("/"):
                    problems.append(f"COPY source is not a named path: {source}")
                elif any(c in clean for c in "*?["):
                    problems.append(f"COPY source is a glob: {source}")
                elif is_excluded(clean, patterns):
                    problems.append(f"COPY source is not admitted by the ignore file: {source}")
    return problems


@pytest.mark.parametrize("context", sorted(CONTEXTS))
def test_copy_sources_are_named_paths_or_own_stages(context):
    text = DOCKERFILES[context].read_text(encoding="utf-8")
    assert copy_problems(text, REAL_PATTERNS[context]) == []
    assert re.search(r"^\s*COPY\s", text, re.MULTILINE), "no COPY found: the parser saw nothing"


def test_platform_copies_only_allowed_sources():
    text = DOCKERFILES["root"].read_text(encoding="utf-8")
    sources = [
        line.split()[1]
        for line in instructions(text)
        if line.upper().startswith("COPY ") and "--from=" not in line
    ]
    assert sources, "no COPY found"
    for source in sources:
        assert not is_excluded(source, REAL_PATTERNS["root"]), source
    assert not any(s.startswith("data/dalila") or s.startswith("data/rassed/raw") for s in sources)
    assert not any(s.startswith("data/rassed/clean") for s in sources)


def test_web_copies_only_allowed_sources():
    text = DOCKERFILES["web"].read_text(encoding="utf-8")
    stages = {m.group(1) for m in re.finditer(r"^FROM\s.*\sAS\s+(\S+)", text, re.M | re.I)}
    assert {"deps", "build", "run"} <= stages
    copied = []
    for line in instructions(text):
        if line.upper().startswith("COPY ") and "--from=" not in line:
            copied += [w for w in line.split()[1:-1] if not w.startswith("--")]
    assert copied
    for source in copied:
        assert not is_excluded(source, REAL_PATTERNS["web"]), source
    assert "." not in copied and "./" not in copied


# ---- The protections fail when removed (the same functions, fed altered input in memory)


def mutated(context: str, transform) -> dict[str, list[Pattern]]:
    result = dict(REAL_PATTERNS)
    result[context] = read_patterns(transform(ignore_text(context)))
    return result


def without_secret_block(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if line.strip() not in SECRET_BLOCK)


def without_allowlist_start(text: str) -> str:
    lines = text.splitlines()
    lines.remove("*")
    return "\n".join(lines)


def test_probe_fails_without_the_secret_block():
    # postgres admits no directory, so its block is only a second line of defence: the allowlist
    # check (test_allowlist_check_rejects_broken_files) covers it
    for context in ("root", "web"):
        failures = probe_failures(ENTRIES, mutated(context, without_secret_block))
        assert any("deny" in f and f.startswith(context) for f in failures), context
    web = probe_failures(ENTRIES, mutated("web", without_secret_block))
    assert "web deny app/.env.local" in web
    assert "web deny lib/.env.local" in web


def test_probe_fails_when_the_data_folder_is_admitted():
    failures = probe_failures(ENTRIES, mutated("root", lambda t: t.replace("!eval", "!eval\n!data")))
    assert "root deny data/dalila/afi.sql" in failures
    assert "root deny data/rassed/raw/zz-probe.xlsx" in failures
    assert "root deny data/rassed/clean/zz-probe.json" in failures


def test_probe_fails_when_the_allowlist_start_is_removed():
    failures = probe_failures(ENTRIES, mutated("root", without_allowlist_start))
    assert "root deny docs/zz.md" in failures


def test_probe_fails_when_a_canary_is_not_admitted():
    failures = probe_failures(ENTRIES, mutated("web", lambda t: t.replace("!lib\n", "")))
    assert "web allow lib/zz.ts" in failures


def test_probe_fails_when_the_block_comes_before_a_readmission():
    def reorder(text: str) -> str:
        admits = [line for line in text.splitlines() if line.startswith("!")]
        return "\n".join(["*", *SECRET_BLOCK, *admits])

    failures = probe_failures(ENTRIES, mutated("web", reorder))
    assert "web deny app/.env.local" in failures


def test_allowlist_check_rejects_broken_files():
    for context in CONTEXTS:
        text = ignore_text(context)
        assert allowlist_problems(context, without_secret_block(text))
        assert allowlist_problems(context, without_allowlist_start(text))
        assert allowlist_problems(context, text.replace("!", "!zz/", 1))
        assert allowlist_problems(context, text + "\n!extra\n")
        assert allowlist_problems(context, text.replace("**/*.pem\n", ""))


def test_allowlist_check_rejects_an_extra_admitted_data_folder():
    assert allowlist_problems("root", ignore_text("root").replace("!eval", "!eval\n!data"))


def test_copy_check_rejects_whole_context_adds_and_foreign_stages():
    root = REAL_PATTERNS["root"]
    assert copy_problems("FROM x\nCOPY . .\n", root)
    assert copy_problems("FROM x\nCOPY . /app\n", root)
    assert copy_problems("FROM x\nADD platform/app /app\n", root)
    assert copy_problems("FROM x\nCOPY --from=other /a /b\n", root)
    assert copy_problems("FROM x\nCOPY data/dalila /srv\n", root)
    assert copy_problems("FROM x\nCOPY data/rassed/clean /srv\n", root)
    assert copy_problems("FROM x\nCOPY platform/* /srv\n", root)
    assert copy_problems("FROM x\nCOPY platform/app/.env /srv\n", root)
    assert copy_problems("FROM x\nCOPY --chown=1:1 \\\n  . /app\n", root)
    assert copy_problems('FROM x\nCOPY [".", "/app"]\n', root)
    assert copy_problems("FROM x\nCOPY *.json ./\n", REAL_PATTERNS["web"])


def test_copy_check_accepts_named_paths_and_own_stages():
    root = REAL_PATTERNS["root"]
    assert copy_problems("FROM x AS a\nCOPY platform/app ./app\n", root) == []
    assert copy_problems("FROM x AS a\nFROM y\nCOPY --from=a /out /out\n", root) == []
    assert copy_problems("FROM x\nCOPY --chown=1:1 platform/app \\\n ./app\n", root) == []


def test_copy_check_rejects_a_source_the_ignore_file_would_drop():
    without_data = read_patterns(ignore_text("root").replace("!data/rassed/rules\n", ""))
    assert copy_problems("FROM x\nCOPY data/rassed/rules /srv\n", without_data)
