#!/usr/bin/env bash
# Build the platform image from a checkout, start the stack, run lint-imports and the full test suite
# inside the image, smoke-test the API, tear down. The mechanical part of /dockerize-local.
#
# Usage: image-tests.sh <checkout> [--keep]
# Exit: 0 image built, API answered, import contracts kept and tests passed; 1 a check failed;
#       4 Docker is unavailable (a stop, never a skip).
set -u
CO="$(cd "$1" && pwd)"; KEEP="${2:-}"

if docker version >/dev/null 2>&1; then D=docker
elif "/mnt/c/Program Files/Docker/Docker/resources/bin/docker.exe" version >/dev/null 2>&1; then
  D="/mnt/c/Program Files/Docker/Docker/resources/bin/docker.exe"
else echo "UNAVAILABLE: Docker is not running. Start Docker Desktop. The image tests did NOT run."; exit 4; fi

P="afi-$(basename "$CO" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9-' '-' | sed 's/-*$//')"
used="$("$D" ps --format '{{.Ports}}')"
# The probe is capped at one second: on WSL a closed port can time out instead of refusing, which made
# this step take minutes.
pick() { local p=$1; while echo "$used" | grep -q ":$p->" || timeout 1 bash -c "exec 3<>/dev/tcp/127.0.0.1/$p" 2>/dev/null; do p=$((p+1)); done; echo "$p"; }
export POSTGRES_HOST_PORT="$(pick 5443)" REDIS_HOST_PORT="$(pick 6389)" API_HOST_PORT="$(pick 8010)"

cd "$CO" || exit 1
echo "checkout=$CO commit=$(git rev-parse --short HEAD) uncommitted_files=$(git status --porcelain | wc -l)"
echo "project=$P ports: api=$API_HOST_PORT postgres=$POSTGRES_HOST_PORT redis=$REDIS_HOST_PORT"
FAIL=0
down() { [ "$KEEP" = "--keep" ] && { echo "stack kept: $D compose -p $P down -v to remove"; return; }; "$D" compose -p "$P" down -v >/dev/null 2>&1; echo "stack removed"; }

# build every service that has a build section, so a cached image never hides a broken Dockerfile
# One image at a time: api, worker and migrate share one image, and building them concurrently has raced
# in Docker's snapshot store ("failed to prepare extraction snapshot ... parent snapshot does not exist").
# A second attempt covers the case where the store was merely busy.
build() { COMPOSE_PARALLEL_LIMIT=1 "$D" compose -p "$P" build > /tmp/"$P"-build.log 2>&1; }
build || { echo "build failed once, retrying"; build; } || { echo "BUILD FAILED"; tail -30 /tmp/"$P"-build.log; exit 1; }
echo "images built: $("$D" compose -p "$P" config --images 2>/dev/null | tr '\n' ' ')"
"$D" compose -p "$P" up -d > /tmp/"$P"-up.log 2>&1 || { echo "UP FAILED"; tail -20 /tmp/"$P"-up.log; down; exit 1; }
code=000
for _ in $(seq 1 30); do
  code="$(curl -s -o /dev/null -w '%{http_code}' "http://localhost:$API_HOST_PORT/health")"; [ "$code" = 200 ] && break
  timeout 2 tail -f /dev/null
done
echo "--- services"; "$D" compose -p "$P" ps --format '{{.Service}} {{.State}} {{.Health}}'
"$D" compose -p "$P" ps --format '{{.State}}' | grep -qvE '^running$' && { echo "A SERVICE IS NOT RUNNING"; FAIL=1; }
echo "--- smoke: /health=$code /docs=$(curl -s -o /dev/null -w '%{http_code}' "http://localhost:$API_HOST_PORT/docs")"
[ "$code" = 200 ] || { FAIL=1; "$D" compose -p "$P" logs --tail=30 api; }
curl -s "http://localhost:$API_HOST_PORT/health"; echo

echo "--- inside the image: lint-imports, then pytest"
# AFI_TESTS_FORBID_SKIPS=1: with the skip gate (kernel/pytest_skip_gate.py), any skip other than the real-data-only
# checks fails the run. Branches without the gate ignore the variable.
# The image tag (afi-platform:dev) is shared by every checkout on this machine: another session building at the
# same time overwrites it. So the container first proves it holds THIS checkout's code: the list of Python files
# under modules/, app/ and kernel/ with their sizes must match the checkout's, or the run fails.
EXPECT="$(cd platform && git ls-files 'modules/*.py' 'modules/**/*.py' 'app/*.py' 'app/**/*.py' 'kernel/*.py' 'kernel/**/*.py' | sort -u | while read -r f; do [ -f "$f" ] && printf '%s %s\n' "$f" "$(wc -c < "$f")"; done | sha256sum | cut -c1-16)"
"$D" compose -p "$P" run --rm --user root -e AFI_TESTS_FORBID_SKIPS=1 -e AFI_EXPECT_TREE="$EXPECT" -v ./platform/conftest.py:/srv/platform/conftest.py:ro \
  api sh -c "GOT=\$(find modules app kernel -name '*.py' -not -path '*/__pycache__/*' | sort -u | while read -r f; do printf '%s %s\n' \"\$f\" \"\$(wc -c < \"\$f\")\"; done | sha256sum | cut -c1-16); [ \"\$GOT\" = \"\$AFI_EXPECT_TREE\" ] || { echo \"IMAGE DOES NOT HOLD THIS CHECKOUT (tree \$GOT, expected \$AFI_EXPECT_TREE): the shared image tag was overwritten by another build\"; exit 97; }; pip install -q -e '.[dev]' && lint-imports && pytest -rs -p no:cacheprovider" > /tmp/"$P"-tests.log 2>&1
rc=$?
grep -E "IMAGE DOES NOT HOLD" /tmp/"$P"-tests.log
grep -E "KEPT|BROKEN|Contracts:" /tmp/"$P"-tests.log
echo "skip reasons:"; grep -E "^SKIPPED" /tmp/"$P"-tests.log | sed -E 's/^SKIPPED \[[0-9]+\] [^ ]+ //' | sort | uniq -c
grep -E "^(FAILED|ERROR)" /tmp/"$P"-tests.log
tail -1 /tmp/"$P"-tests.log
[ "$rc" = 0 ] || { echo "CHECKS INSIDE THE IMAGE FAILED (exit $rc); full log: /tmp/$P-tests.log"; FAIL=1; }
down
[ "$FAIL" = 0 ] && echo "IMAGE TESTS PASSED" || echo "IMAGE TESTS FAILED"
exit "$FAIL"
