"""Docker-free checks that the platform image and the CI install the OCR tools at build time, and that the
services which can read a scan run under tini. Files are located as in test_build_files.py."""

import re
import tomllib

import yaml

from ops_tests.test_build_files import COMPOSE_FILE, PLATFORM_DOCKERFILE, REPO, instructions

OCR_PACKAGES = (
    "tesseract-ocr", "tesseract-ocr-ara", "tesseract-ocr-fra", "poppler-utils",
    "libfribidi0", "fonts-dejavu-core", "fonts-hosny-amiri",
)
WORKFLOW = REPO / ".github" / "workflows" / "tests.yml"
PYPROJECT = REPO / "platform" / "pyproject.toml"
LOAD_DATA = REPO / "platform" / "app" / "load_data.py"
TINI_ENTRYPOINT = '["/usr/bin/tini", "--"]'
ENTRYPOINT_ALLOW_LIST = {"load"}


def package_words(command: str) -> set[str]:
    return set(re.findall(r"[a-z0-9][a-z0-9.+-]*", command))


def installs(command: str, packages) -> bool:
    return "apt-get install" in command and set(packages) <= package_words(command)


def test_platform_image_installs_ocr_tools_at_build_time():
    steps = instructions(PLATFORM_DOCKERFILE.read_text(encoding="utf-8"))
    user_at = max(i for i, (keyword, _) in enumerate(steps) if keyword == "USER")
    first_copy = min(i for i, (keyword, _) in enumerate(steps) if keyword == "COPY")
    installing = [i for i, (keyword, rest) in enumerate(steps) if keyword == "RUN" and installs(rest, OCR_PACKAGES)]
    assert installing, "no RUN installs all seven OCR packages"
    assert installing[0] < first_copy and installing[0] < user_at
    run = steps[installing[0]][1]
    assert "--no-install-recommends" in run and "rm -rf /var/lib/apt/lists/*" in run
    for keyword, rest in steps:
        assert keyword != "ADD"
        assert not re.search(r"\b(curl|wget)\b|tessdata|https?://", rest, re.IGNORECASE), f"{keyword} {rest}"


def test_platform_image_runs_under_tini():
    steps = instructions(PLATFORM_DOCKERFILE.read_text(encoding="utf-8"))
    assert any(keyword == "RUN" and installs(rest, ("tini",)) for keyword, rest in steps)
    entrypoints = [rest for keyword, rest in steps if keyword == "ENTRYPOINT"]
    assert entrypoints == [TINI_ENTRYPOINT]
    order = [keyword for keyword, _ in steps]
    assert order.index("ENTRYPOINT") < order.index("CMD")


def test_ci_installs_the_same_tools():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["platform"]["steps"]
    install_at = [i for i, step in enumerate(steps) if installs(step.get("run", ""), OCR_PACKAGES)]
    assert install_at, "the platform job installs no OCR package set"
    pytest_at = [i for i, step in enumerate(steps) if re.search(r"\bpytest\b", step.get("run", ""))]
    assert pytest_at and install_at[0] < pytest_at[0]
    assert "apt-get update" in steps[install_at[0]]["run"]


def test_ci_installs_tini():
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = workflow["jobs"]["platform"]["steps"]
    install_at = [i for i, step in enumerate(steps) if installs(step.get("run", ""), OCR_PACKAGES)]
    assert install_at, "the platform job installs no OCR package set"
    assert installs(steps[install_at[0]]["run"], ("tini",)), "the OCR install step does not install tini"


def test_pillow_is_a_runtime_dependency():
    project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
    names = [re.split(r"[<>=!~\[ ;]", dep.strip(), maxsplit=1)[0].lower() for dep in project["dependencies"]]
    assert "pillow" in names


def test_ocr_capable_services_run_under_tini():
    compose = yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))
    platform_image = compose["x-platform"]["image"]
    services = {name: svc for name, svc in compose["services"].items() if svc.get("image") == platform_image}
    assert {"api", "worker"} <= set(services), "the platform services were not found"
    for name, svc in services.items():
        if name not in ENTRYPOINT_ALLOW_LIST:
            assert "entrypoint" not in svc, f"{name} overrides the image entrypoint, so tini is not PID 1"
    assert "modules.ocr" not in LOAD_DATA.read_text(encoding="utf-8"), "the loader reads scans: drop it from the allow-list"
