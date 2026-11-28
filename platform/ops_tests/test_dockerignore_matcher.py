"""The matcher's own rules, each with a case that tells it apart from the naive reading."""

import pytest

from ops_tests.dockerignore import CONTEXTS, is_excluded, read_patterns


def excluded(text: str, path: str) -> bool:
    return is_excluded(path, read_patterns(text))


def test_contexts_constant():
    assert CONTEXTS == {"root": ".", "web": "web", "postgres": "docker/postgres"}


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("somedir/temporary.txt", True),
        ("somedir/temp", True),
        ("temp", False),  # the first segment is "*", so a bare "temp" has no directory
        ("a/b/temp", False),  # "*" does not cross a slash
    ],
)
def test_star_does_not_cross_directories(path, expected):
    assert excluded("*/temp*", path) is expected


def test_two_levels_of_star():
    assert excluded("*/*/temp*", "somedir/subdir/temporary.txt")
    assert not excluded("*/*/temp*", "somedir/temporary.txt")


def test_question_mark_is_exactly_one_character():
    assert excluded("temp?", "tempa")
    assert not excluded("temp?", "tempab")
    assert not excluded("temp?", "temp")
    assert not excluded("a?b", "a/b")  # "?" never matches a slash


def test_double_star_matches_zero_or_more_directories():
    assert excluded("**/*.go", "a.go")
    assert excluded("**/*.go", "x/y/z.go")
    assert not excluded("**/*.go", "x/y/z.gox")


def test_double_star_is_anchored_by_its_suffix():
    # "**/.env" is nested or root, but must not catch a file merely ending in ".env"
    assert excluded("**/.env", ".env")
    assert excluded("**/.env", "a/b/.env")
    assert not excluded("**/.env", "a/b/not.env")


def test_root_env_versus_nested_env_pattern():
    # ".env" is anchored at the root; only "**/.env*" reaches nested files
    assert excluded(".env", ".env")
    assert not excluded(".env", "app/.env")
    assert excluded("**/.env*", "app/.env.local")
    assert excluded("**/.env*", ".env.local")
    assert not excluded("**/.env*", "app/env")


def test_trailing_double_star_matches_everything_below():
    assert excluded("data/**", "data/x/y.txt")
    assert not excluded("data/**", "other/x.txt")


def test_exception_readmits_a_file():
    assert not excluded("*.md\n!README.md", "README.md")
    assert excluded("*.md\n!README.md", "notes.md")


def test_exception_pattern_is_not_a_prefix_match():
    text = "*.md\n!README*.md\nREADME-secret.md"
    assert excluded(text, "README-secret.md")
    assert not excluded(text, "README-other.md")


def test_exception_before_exclusion_loses():
    # order matters: the later "*.md" wins over the earlier "!README.md"
    assert excluded("!README.md\n*.md", "README.md")


def test_last_matching_pattern_wins_both_ways():
    assert excluded("a\n!a\na", "a")
    assert not excluded("a\na\n!a", "a")


def test_pattern_matching_a_directory_matches_what_is_under_it():
    assert excluded("data", "data/x/y.txt")
    assert excluded("data", "data")
    assert not excluded("data", "database/x.txt")  # a name prefix is not a parent


def test_allowlist_admits_children_of_an_admitted_directory_only():
    text = "*\n!platform/app"
    assert not excluded(text, "platform/app/x.py")
    assert not excluded(text, "platform/app/deep/er/x.py")
    assert excluded(text, "platform/kernel/y.py")
    assert excluded(text, "platform/application.py")
    assert excluded(text, "data/dalila/afi.sql")


def test_admitted_directory_with_an_excluded_file_inside():
    text = "*\n!platform/app\nplatform/app/secret.txt"
    assert not excluded(text, "platform/app/x.py")
    assert excluded(text, "platform/app/secret.txt")


def test_secret_block_after_admission_beats_the_parent_admission():
    text = "*\n!app\n**/.env\n**/*.pem"
    assert not excluded(text, "app/x.py")
    assert excluded(text, "app/.env")
    assert excluded(text, "app/deep/key.pem")


def test_readmission_after_the_block_would_resurrect_the_secret():
    # the same rules in the wrong order: this is why the secret block must come last
    text = "*\n**/.env\n!app"
    assert not excluded(text, "app/.env")


def test_admitting_a_single_file_does_not_admit_its_siblings():
    assert excluded("*\n!app/x.py", "app/y.py")
    assert not excluded("*\n!app/x.py", "app/x.py")


def test_leading_slash_is_ignored():
    assert excluded("/foo", "foo")
    assert not excluded("/foo", "bar/foo")
    assert read_patterns("/foo")[0].text == read_patterns("foo")[0].text


def test_trailing_slash_and_dot_segments_are_cleaned():
    assert excluded("foo/", "foo")
    assert excluded("foo/", "foo/bar")
    assert excluded("./foo", "foo")
    assert excluded("a/../foo", "foo")


def test_comments_and_blank_lines_are_ignored():
    text = "# header\n\n   \n  # indented comment\n*.log\n"
    patterns = read_patterns(text)
    assert [p.text for p in patterns] == ["*.log"]
    assert excluded(text, "x.log")
    assert not excluded(text, "# header")


def test_lines_are_trimmed():
    assert excluded("  *.log  \n", "x.log")
    assert not excluded("*\n  !keep  ", "keep")


def test_bang_marks_an_exception_only_at_line_start():
    patterns = read_patterns("*\n!keep\na!b")
    assert [p.exclusion for p in patterns] == [False, True, False]


def test_character_class_and_escape():
    assert excluded("file[0-9].txt", "file7.txt")
    assert not excluded("file[0-9].txt", "filex.txt")
    assert excluded(r"a\*b", "a*b")
    assert not excluded(r"a\*b", "axb")


def test_regex_metacharacters_are_literal():
    assert excluded("a.b", "a.b")
    assert not excluded("a.b", "axb")
    assert excluded("a+b(c)", "a+b(c)")


def test_empty_ignore_file_excludes_nothing():
    assert not excluded("", "anything/at/all")
