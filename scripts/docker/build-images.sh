#!/usr/bin/env bash
# Usage : build-images.sh [--tag ETIQUETTE] [--print-tag]
#   Construit toutes les images comme le fait la CI : vérifie d'abord les contextes
#   (check-contexts.sh), puis « compose build » une image à la fois, puis inspecte les images
#   (utilisateur non root, aucune donnée, aucun secret). Ne prend aucun secret en argument.
#   Étiquette : --tag, sinon $AFI_IMAGE_TAG, sinon « dev ».
#   --print-tag affiche l'étiquette retenue et sort sans appeler Docker.
#   Codes de sortie : 0 conforme, 1 échec, 4 Docker indisponible.
set -euo pipefail

print_only=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    -h | --help)
      sed -n '2,9p' "${BASH_SOURCE[0]}"
      exit 0
      ;;
    --print-tag) print_only=1 ;;
    --tag)
      [ "$#" -ge 2 ] || { echo "ERREUR: --tag demande une valeur" >&2; exit 1; }
      AFI_IMAGE_TAG="$2"
      shift
      ;;
    *)
      echo "ERREUR: argument inconnu (voir --help)" >&2
      exit 1
      ;;
  esac
  shift
done

# shellcheck source=lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

TAG="$(resolve_tag)" || exit 1
if [ "$print_only" -eq 1 ]; then
  printf '%s\n' "$TAG"
  exit 0
fi

ROOT="$(repo_root)"
cd "$ROOT"
docker_client
AFI_IMAGE_TAG="$TAG"
COMPOSE_PARALLEL_LIMIT=1
pass_env AFI_IMAGE_TAG COMPOSE_PARALLEL_LIMIT

"$ROOT/scripts/docker/check-contexts.sh"

LOG="$(mktemp)"
trap 'rm -f -- "$LOG"' EXIT
echo "build: tag $TAG"
if ! dk compose build --progress plain >"$LOG" 2>&1; then
  echo "ECHEC: compose build (dernières lignes) :"
  tail -n 40 "$LOG" || true
  exit 1
fi

IMAGES=("afi-platform:$TAG" "afi-postgres:$TAG" "afi-web:$TAG")
failures=0

for ref in "${IMAGES[@]}"; do
  if ! dk image inspect "$ref" >/dev/null 2>&1; then
    echo "ECHEC: image absente après la construction: $ref"
    failures=$((failures + 1))
  fi
done
if [ "$failures" -ne 0 ]; then
  exit 1
fi

# Dans une image : /srv/data ne contient que rassed/rules ; aucun .env*, *.pem, *.key sous /srv ou /app.
data_check='if [ -d /srv/data ]; then find /srv/data -mindepth 1 ! -path /srv/data/rassed ! -path /srv/data/rassed/rules ! -path "/srv/data/rassed/rules/*" -print 2>/dev/null | wc -l; else echo 0; fi'
secret_check='find /srv /app \( -name ".env" -o -name ".env.*" -o -name "*.pem" -o -name "*.key" \) -print 2>/dev/null | wc -l'

for ref in "afi-platform:$TAG" "afi-web:$TAG"; do
  user="$(dk image inspect -f '{{.Config.User}}' "$ref" | tr -d '\r')"
  case "$user" in
    "" | root | 0 | 0:* | root:*)
      echo "ECHEC: $ref s'exécute en root"
      failures=$((failures + 1))
      ;;
  esac
  n="$(dk run --rm --pull never --network none --entrypoint sh "$ref" -c "$data_check" | tr -d '\r[:space:]')"
  if [ "${n:-1}" != "0" ]; then
    echo "ECHEC: $ref: $n élément(s) inattendu(s) sous /srv/data"
    failures=$((failures + 1))
  fi
  n="$(dk run --rm --pull never --network none --entrypoint sh "$ref" -c "$secret_check" | tr -d '\r[:space:]')"
  if [ "${n:-1}" != "0" ]; then
    echo "ECHEC: $ref: $n fichier(s) de secret sous /srv ou /app"
    failures=$((failures + 1))
  fi
done

for ref in "${IMAGES[@]}"; do
  if dk history --no-trunc --format '{{.CreatedBy}}' "$ref" | grep -Eiq 'password|secret|token|api_key'; then
    echo "ECHEC: $ref: l'historique des couches contient un mot de secret"
    failures=$((failures + 1))
  fi
done

if [ "$failures" -ne 0 ]; then
  echo "IMAGES KO: $failures problème(s)"
  exit 1
fi

for ref in "${IMAGES[@]}"; do
  id="$(dk image inspect -f '{{.Id}}' "$ref" | tr -d '\r')"
  echo "IMAGES BUILT: $ref $id"
done
