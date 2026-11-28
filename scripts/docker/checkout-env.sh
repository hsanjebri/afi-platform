#!/usr/bin/env bash
# Usage : checkout-env.sh [<dossier-du-dépôt>]
#   Affiche deux lignes évaluables, propres à ce dépôt (stables pour lui, distinctes entre deux) :
#     AFI_IMAGE_TAG=<slug>-<hash8>
#     COMPOSE_PROJECT_NAME=afi-<slug>-<hash8>
#   Rien n'est exporté. Exemple : export $(scripts/docker/checkout-env.sh "$PWD")
set -euo pipefail

case "${1:-}" in
  -h | --help)
    sed -n '2,6p' "${BASH_SOURCE[0]}"
    exit 0
    ;;
esac

# shellcheck source=lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

target="${1:-$(repo_root)}"
if [ ! -d "$target" ]; then
  echo "ERREUR: dossier introuvable" >&2
  exit 1
fi
target="$(cd "$target" && pwd -P)"
slug="$(checkout_slug "$target")"
hash8="$(printf '%s' "$target" | sha256sum | cut -c1-8)"
printf 'AFI_IMAGE_TAG=%s-%s\n' "$slug" "$hash8"
printf 'COMPOSE_PROJECT_NAME=afi-%s-%s\n' "$slug" "$hash8"
