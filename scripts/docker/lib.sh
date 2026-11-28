#!/usr/bin/env bash
# Fonctions partagées par les scripts de scripts/docker. À sourcer, pas à exécuter.
# Aucune fonction ici n'appelle Docker, sauf docker_client (détection du client).

# Racine du dépôt (deux niveaux au-dessus de ce fichier), chemin physique.
repo_root() {
  local here
  here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
  (cd "$here/../.." && pwd -P)
}

# Choisit le client Docker et le met dans DOCKER_CMD (appeler sans sous-shell).
# Ordre : $DOCKER, puis « docker » s'il répond, puis docker.exe (Docker Desktop sous WSL).
# Aucun client utilisable : affiche UNAVAILABLE et sort avec le code 4.
docker_client() {
  local candidate
  if [ -n "${DOCKER:-}" ]; then
    DOCKER_CMD="$DOCKER"
  elif command -v docker >/dev/null 2>&1 && docker version >/dev/null 2>&1; then
    DOCKER_CMD="docker"
  else
    DOCKER_CMD=""
    for candidate in \
      "$(command -v docker.exe 2>/dev/null || true)" \
      "/mnt/c/Program Files/Docker/Docker/resources/bin/docker.exe"; do
      if [ -n "$candidate" ] && [ -x "$candidate" ] && "$candidate" version >/dev/null 2>&1; then
        DOCKER_CMD="$candidate"
        break
      fi
    done
  fi
  if [ -z "$DOCKER_CMD" ] || ! "$DOCKER_CMD" version >/dev/null 2>&1; then
    echo "UNAVAILABLE: aucun client Docker utilisable (variable DOCKER, docker, docker.exe)"
    exit 4
  fi
  export DOCKER_CMD
}

# Appelle le client choisi par docker_client.
dk() {
  "$DOCKER_CMD" "$@"
}

# pass_env NOM... : exporte les variables ; avec docker.exe, les ajoute une fois à WSLENV
# pour qu'elles atteignent le client Windows.
pass_env() {
  local name
  for name in "$@"; do
    export "${name?}"
    case "$(basename "${DOCKER_CMD:-docker}")" in
      docker.exe)
        case ":${WSLENV:-}:" in
          *":$name:"* | *":$name/"*) ;;
          *) export WSLENV="${WSLENV:+$WSLENV:}$name" ;;
        esac
        ;;
    esac
  done
}

# Étiquette d'image : $AFI_IMAGE_TAG, sinon « dev », validée. N'appelle jamais Docker.
resolve_tag() {
  local tag="${AFI_IMAGE_TAG:-dev}"
  if [[ ! "$tag" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$ ]]; then
    echo "ERREUR: étiquette d'image invalide (attendu : [A-Za-z0-9_][A-Za-z0-9_.-]{0,127})" >&2
    return 1
  fi
  printf '%s\n' "$tag"
}

# checkout_slug <dossier> : nom du dossier réduit à [a-z0-9-], 40 caractères au plus,
# jamais vide, ne commence ni ne finit par « - ».
checkout_slug() {
  local base slug
  base="$(basename "$1")"
  slug="$(printf '%s' "$base" | LC_ALL=C tr 'A-Z' 'a-z' | LC_ALL=C sed -e 's/[^a-z0-9][^a-z0-9]*/-/g' -e 's/^-//' -e 's/-$//')"
  slug="$(printf '%s' "$slug" | cut -c1-40 | LC_ALL=C sed -e 's/^-//' -e 's/-$//')"
  if [ -z "$slug" ]; then
    slug="checkout"
  fi
  printf '%s\n' "$slug"
}

# scratch_dir <préfixe> : dossier temporaire à côté du dépôt (même disque que lui,
# nécessaire à docker.exe). Affiche son chemin.
scratch_dir() {
  mktemp -d "$(dirname "$(repo_root)")/.${1}-XXXXXX"
}
