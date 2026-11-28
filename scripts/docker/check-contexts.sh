#!/usr/bin/env bash
# Usage : check-contexts.sh
#   Prouve qu'aucun fichier interdit n'entre dans un contexte de build (root, web, postgres),
#   sans jamais envoyer le dépôt réel à un constructeur : un dossier temporaire à côté du dépôt
#   reçoit le squelette des dossiers, les vrais fichiers d'exclusion et Dockerfile, et des leurres
#   (un par chemin de context-probe-paths.txt). Le contenu de data/ n'est jamais lu.
#   Codes de sortie : 0 conforme, 1 violation ou erreur, 4 Docker indisponible.
set -euo pipefail

case "${1:-}" in
  -h | --help)
    sed -n '2,7p' "${BASH_SOURCE[0]}"
    exit 0
    ;;
  "") ;;
  *)
    echo "ERREUR: argument inconnu (voir --help)" >&2
    exit 1
    ;;
esac

# shellcheck source=lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

ROOT="$(repo_root)"
PROBES="$ROOT/scripts/docker/context-probe-paths.txt"
[ -f "$PROBES" ] || { echo "ERREUR: liste de sondes absente" >&2; exit 1; }

docker_client

SCRATCH="$(scratch_dir check-contexts)"
case "$SCRATCH" in
  "$ROOT" | "$ROOT"/*) echo "ERREUR: dossier temporaire dans le dépôt" >&2; exit 1 ;;
esac
cleanup() {
  if [ -n "${SCRATCH:-}" ] && [ -d "$SCRATCH" ]; then
    rm -rf -- "$SCRATCH"
  fi
}
trap cleanup EXIT

# Fichiers réels copiés dans chaque squelette : <contexte> <exclusion> <Dockerfile> <dossier du Dockerfile dans le contexte>
ctx_files() {
  case "$1" in
    root) echo ".dockerignore platform/Dockerfile platform" ;;
    web) echo "web/.dockerignore web/Dockerfile ." ;;
    postgres) echo "docker/postgres/.dockerignore docker/postgres/Dockerfile ." ;;
    *) return 1 ;;
  esac
}

failures=0
for ctx in root web postgres; do
  read -r ignore_src dockerfile_src dockerfile_dir <<<"$(ctx_files "$ctx")"
  for f in "$ignore_src" "$dockerfile_src"; do
    if [ ! -f "$ROOT/$f" ]; then
      echo "VIOLATION: fichier réel absent pour le contexte $ctx: $f"
      failures=$((failures + 1))
      continue 2
    fi
  done
  skel="$SCRATCH/$ctx"
  out="$SCRATCH/out"
  mkdir -p "$skel/$dockerfile_dir" "$out"
  cp "$ROOT/$ignore_src" "$skel/.dockerignore"
  cp "$ROOT/$dockerfile_src" "$skel/$dockerfile_dir/Dockerfile"

  paths=0
  decoys=0
  canaries=0
  : >"$out/$ctx.deny"
  : >"$out/$ctx.allow"
  while read -r pctx kind path extra; do
    case "$pctx" in "" | "#"*) continue ;; esac
    [ "$pctx" = "$ctx" ] || continue
    if [ -n "$extra" ] || { [ "$kind" != deny ] && [ "$kind" != allow ]; }; then
      echo "VIOLATION: ligne de sonde mal formée pour $ctx"
      failures=$((failures + 1))
      continue
    fi
    case "$path" in /* | ../* | */../* | */.. | "")
      echo "VIOLATION: chemin de sonde non relatif pour $ctx"
      failures=$((failures + 1))
      continue
      ;;
    esac
    paths=$((paths + 1))
    # Le vrai Dockerfile d'un contexte est un témoin : on ne l'écrase pas.
    if [ ! -e "$skel/$path" ]; then
      mkdir -p "$skel/$(dirname "$path")"
      printf 'decoy %s %s\n' "$ctx" "$path" >"$skel/$path"
    fi
    printf '%s\n' "$path" >>"$out/$ctx.$kind"
  done <"$PROBES"

  if ! (
    cd "$skel"
    printf 'FROM scratch\nCOPY . /\n' |
      dk build --progress plain -f - --output type=tar,dest=- . >"$out/$ctx.tar" 2>"$out/$ctx.log"
  ); then
    echo "VIOLATION: la construction de sonde du contexte $ctx a échoué (dernières lignes) :"
    tail -n 20 "$out/$ctx.log" || true
    failures=$((failures + 1))
    continue
  fi
  tar -tf "$out/$ctx.tar" | sed -e 's#^\./##' -e 's#/$##' >"$out/$ctx.list"

  while IFS= read -r path; do
    if grep -Fxq -- "$path" "$out/$ctx.list"; then
      echo "VIOLATION: contexte $ctx: chemin interdit présent: $path"
      failures=$((failures + 1))
    else
      decoys=$((decoys + 1))
    fi
  done <"$out/$ctx.deny"
  while IFS= read -r path; do
    if grep -Fxq -- "$path" "$out/$ctx.list"; then
      canaries=$((canaries + 1))
    else
      echo "VIOLATION: contexte $ctx: témoin absent: $path"
      failures=$((failures + 1))
    fi
  done <"$out/$ctx.allow"
  echo "context $ctx: $paths paths, $decoys decoys excluded, $canaries canaries present"
done

if [ "$failures" -ne 0 ]; then
  echo "CONTEXTS KO: $failures violation(s)"
  exit 1
fi
echo "CONTEXTS OK"
