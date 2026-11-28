"""The Docker scripts, driven without Docker: the scripts take their client from the DOCKER variable, so a small
stub client (created in a temporary folder outside the repository) records every call and answers success.

The stub stands in for a builder: for `build` it records the files of the context folder it is given and writes
the tar of what a builder would send, applying the context's own .dockerignore with the Docker-free matcher
of this package. It never reads a file of data/: the contexts hold decoys only, and the stub records whether
each file starts like a decoy, never its content.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PLATFORM = REPO / "platform"
SCRIPTS = REPO / "scripts" / "docker"
CHECK_CONTEXTS = SCRIPTS / "check-contexts.sh"
BUILD_IMAGES = SCRIPTS / "build-images.sh"

STUB_SOURCE = '''#!{python}
import io, json, os, sys, tarfile

args = sys.argv[1:]
cfg = json.load(open(os.environ["STUB_CONFIG"]))
record = {{"args": args, "cwd": os.getcwd(),
          "env": {{k: os.environ.get(k) for k in ("AFI_ENV_FILE", "AFI_IMAGE_TAG")}}}}


def done(code=0):
    with open(cfg["log"], "a") as log:
        log.write(json.dumps(record) + "\\n")
    sys.exit(code)


joined = " ".join(args)
if any(joined.startswith(prefix) for prefix in cfg.get("fail", [])):
    done(1)
if args[:1] == ["build"]:
    sys.stdin.buffer.read()
    sys.path.insert(0, cfg["platform"])
    from ops_tests.dockerignore import is_excluded, read_patterns
    patterns = read_patterns(open(".dockerignore").read()) if os.path.exists(".dockerignore") else []
    files = []
    for folder, _, names in os.walk("."):
        for name in names:
            rel = os.path.relpath(os.path.join(folder, name), ".")
            with open(rel, "rb") as handle:
                head = handle.read(6)
            files.append({{"path": rel, "symlink": os.path.islink(rel), "decoy": head == b"decoy ",
                          "size": os.path.getsize(rel)}})
    record["files"] = sorted(files, key=lambda f: f["path"])
    if not cfg.get("empty_tar"):
        sent = [f["path"] for f in files if not (cfg.get("honor_ignore", True) and is_excluded(f["path"], patterns))]
        sent += cfg.get("extra_paths", [])
        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
            for path in sent:
                info = tarfile.TarInfo(path)
                info.size = 1
                tar.addfile(info, io.BytesIO(b"x"))
    else:
        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|"):
            pass
elif args[:2] == ["image", "inspect"] and "{{{{.Config.User}}}}" in args:
    print("root" if args[-1] in cfg.get("root_images", []) else "10001")
elif args[:2] == ["image", "inspect"] and "{{{{.Id}}}}" in args:
    print("sha256:" + "0" * 64)
elif args[:1] == ["ps"]:
    print(cfg.get("ps_output", ""))
elif args[:1] == ["run"]:
    print("0")
done(0)
'''


def make_stub(folder: Path, **config) -> tuple[dict[str, str], Path]:
    """A stub client in `folder` (outside the repository). Returns the environment to use and the call log."""
    folder.mkdir(parents=True, exist_ok=True)
    client = folder / "stub-docker"
    client.write_text(STUB_SOURCE.format(python=sys.executable), encoding="utf-8")
    client.chmod(0o755)
    log = folder / "calls.jsonl"
    settings = folder / "stub-config.json"
    settings.write_text(json.dumps({"log": str(log), "platform": str(PLATFORM), **config}), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("AFI_IMAGE_TAG", "COMPOSE_PROJECT_NAME", "WSLENV")}
    env.update(DOCKER=str(client), STUB_CONFIG=str(settings))
    return env, log


def calls(log: Path) -> list[dict]:
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def builds(log: Path) -> list[dict]:
    return [c for c in calls(log) if c["args"][:1] == ["build"]]


def run(script: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(script), *args], capture_output=True, text=True, env=env, timeout=180)


def scratch_leftovers(prefix: str) -> set[str]:
    return {p.name for p in REPO.parent.glob(f".{prefix}-*")}


def inside_repo(path: str) -> bool:
    return Path(path).resolve().is_relative_to(REPO.resolve())


# --- check-contexts.sh ---------------------------------------------------------------------------------------

def test_check_contexts_builds_only_decoy_contexts_outside_the_repository(tmp_path):
    env, log = make_stub(tmp_path / "client")
    before = scratch_leftovers("check-contexts")
    done = run(CHECK_CONTEXTS, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.strip().endswith("CONTEXTS OK")

    recorded = builds(log)
    assert len(recorded) == 3  # root, web, postgres
    for call in recorded:
        assert call["args"][-1] == "."  # the context is the working directory
        assert not inside_repo(call["cwd"]), "a build context is inside the repository"
        assert not Path(call["cwd"]).exists(), "the scratch context was not removed"
        files = {f["path"]: f for f in call["files"]}
        assert ".dockerignore" in files and any(Path(p).name == "Dockerfile" for p in files)
        assert not any(f["symlink"] for f in files.values())
        data = [f for path, f in files.items() if path.startswith("data/")]
        if Path(call["cwd"]).name == "root":
            assert data, "no decoy under data/ in the root context"
        # nothing under a real data folder was copied: every such file is a short decoy made by the script
        assert all(f["decoy"] and f["size"] < 200 for f in data)
    contexts = {Path(c["cwd"]).name for c in recorded}
    assert contexts == {"root", "web", "postgres"}
    assert scratch_leftovers("check-contexts") == before, "the scratch folder was left behind"


def test_check_contexts_reports_a_forbidden_path_that_a_builder_lets_through(tmp_path):
    env, log = make_stub(tmp_path / "client", extra_paths=["data/dalila/afi.sql"])
    before = scratch_leftovers("check-contexts")
    done = run(CHECK_CONTEXTS, env)
    assert done.returncode == 1
    assert "VIOLATION: contexte root: chemin interdit présent: data/dalila/afi.sql" in done.stdout
    assert "CONTEXTS KO" in done.stdout
    assert scratch_leftovers("check-contexts") == before


def test_check_contexts_fails_when_a_builder_sends_everything(tmp_path):
    env, _ = make_stub(tmp_path / "client", honor_ignore=False)
    done = run(CHECK_CONTEXTS, env)
    assert done.returncode == 1
    assert done.stdout.count("VIOLATION: contexte") > 3


def test_check_contexts_fails_when_the_canaries_are_missing(tmp_path):
    env, _ = make_stub(tmp_path / "client", empty_tar=True)
    done = run(CHECK_CONTEXTS, env)
    assert done.returncode == 1
    assert "témoin absent" in done.stdout


def test_check_contexts_fails_when_the_build_fails_and_still_cleans_up(tmp_path):
    env, log = make_stub(tmp_path / "client", fail=["build"])
    before = scratch_leftovers("check-contexts")
    done = run(CHECK_CONTEXTS, env)
    assert done.returncode == 1
    assert "la construction de sonde du contexte root a échoué" in done.stdout
    assert scratch_leftovers("check-contexts") == before


def test_check_contexts_without_a_docker_client_exits_four(tmp_path):
    env, _ = make_stub(tmp_path / "client", fail=["version"])
    done = run(CHECK_CONTEXTS, env)
    assert done.returncode == 4
    assert "UNAVAILABLE" in done.stdout


# --- build-images.sh -----------------------------------------------------------------------------------------

def test_build_images_succeeds_when_every_image_is_non_root(tmp_path):
    env, log = make_stub(tmp_path / "client")
    done = run(BUILD_IMAGES, env, "--tag", "stubbed")
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.count("IMAGES BUILT: afi-") == 3
    assert any(c["args"][:2] == ["compose", "build"] and c["env"]["AFI_IMAGE_TAG"] == "stubbed" for c in calls(log))
    assert all(not inside_repo(c["cwd"]) for c in builds(log))  # the context probe, never the repository


@pytest.mark.parametrize("image", ["afi-platform", "afi-web"])
def test_build_images_fails_when_an_image_runs_as_root(tmp_path, image):
    env, log = make_stub(tmp_path / "client", root_images=[f"{image}:stubbed"])
    done = run(BUILD_IMAGES, env, "--tag", "stubbed")
    assert done.returncode != 0
    assert f"ECHEC: {image}:stubbed s'exécute en root" in done.stdout
    assert "IMAGES KO" in done.stdout and "IMAGES BUILT" not in done.stdout


def test_build_images_stops_before_the_build_when_the_contexts_are_dirty(tmp_path):
    env, log = make_stub(tmp_path / "client", extra_paths=["data/dalila/afi.sql"])
    done = run(BUILD_IMAGES, env, "--tag", "stubbed")
    assert done.returncode == 1
    assert "CONTEXTS KO" in done.stdout
    assert not any(c["args"][:2] == ["compose", "build"] for c in calls(log))
