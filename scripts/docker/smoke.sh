#!/usr/bin/env bash
# Usage : smoke.sh [--no-build] [--keep] [--print-tag] [--print-env]
#   Prouve le chemin « machine vierge » et que les deux produits s'affichent, dans un projet Docker à lui
#   (afi-smoke-<8 hexa aléatoires>), avec un dossier de données vide : aucun projet ni aucune donnée du
#   poste n'est touché.
#   Phase A : environnement d'exemple, démarrage, santé, deux chargements, deux refus.
#   Phase B : super administrateur, invitation d'un utilisateur, rendu de /fr/rassed et /fr/dalila.
#   --no-build   ne construit rien : exige les trois images à l'étiquette retenue (sinon IMAGE ABSENT)
#   --keep       ne démonte rien et affiche la commande de démontage
#   --print-tag  affiche l'étiquette des images et sort ; --print-env affiche l'environnement retenu et sort
#   Étiquette : $AFI_IMAGE_TAG, sinon « dev » (la même que build-images.sh).
#   Dernière ligne : SMOKE OK ou SMOKE KO: <étape>. Codes de sortie : 0 conforme, 1 échec, 4 Docker indisponible.
set -euo pipefail

no_build=0
keep=0
print_tag=0
print_env=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    -h | --help)
      sed -n '2,12p' "${BASH_SOURCE[0]}"
      exit 0
      ;;
    --no-build) no_build=1 ;;
    --keep) keep=1 ;;
    --print-tag) print_tag=1 ;;
    --print-env) print_env=1 ;;
    *)
      echo "ERREUR: argument inconnu (voir --help)" >&2
      exit 1
      ;;
  esac
  shift
done

# shellcheck source=lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

# Le projet est toujours le nôtre : le nom du projet de l'appelant n'est jamais lu.
unset COMPOSE_PROJECT_NAME
readonly SMOKE_PROJECT="afi-smoke-$(od -An -tx1 -N4 /dev/urandom | tr -d ' \n')"
readonly SMOKE_TOKEN="$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')"

AFI_IMAGE_TAG="$(resolve_tag)" || exit 1
if [ "$print_tag" -eq 1 ]; then
  printf '%s\n' "$AFI_IMAGE_TAG"
  exit 0
fi
echo "smoke project: $SMOKE_PROJECT"

ROOT="$(repo_root)"
cd "$ROOT"

# Valeurs de l'appelant qui changeraient l'interpolation : le fichier d'exemple fait foi.
unset POSTGRES_USER POSTGRES_PASSWORD POSTGRES_DB FUSEKI_ADMIN_PASSWORD API_SESSION_COOKIE EVENTS_STREAM EVENTS_MAXLEN

CURRENT_STEP="setup"
MARKER_CREATED=0
D=""
DATA_ABS="$(scratch_dir smoke-data)"
# mktemp -d crée le dossier en 0700 ; le conteneur tourne en uid 10001 et doit pouvoir le lire
# (Docker Desktop ignore ces droits, pas un hôte Linux). Le dossier est toujours vide.
chmod 755 "$DATA_ABS"
ENV_ABS="$(scratch_dir smoke-env)"
AFI_ENV_FILE=".env.example"
# Dossier de données : toujours le dossier vide ci-dessus, quoi que dise l'environnement.
AFI_DATA_DIR="../$(basename "$DATA_ABS")"
AFI_BIND_ADDRESS="127.0.0.1"
API_HOST_PORT=0
WEB_HOST_PORT=0
REDIS_HOST_PORT=0
POSTGRES_HOST_PORT=0

if [ "$print_env" -eq 1 ]; then
  printf 'SMOKE_PROJECT=%s\nAFI_IMAGE_TAG=%s\nAFI_ENV_FILE=%s\nAFI_DATA_DIR=%s\n' \
    "$SMOKE_PROJECT" "$AFI_IMAGE_TAG" "$AFI_ENV_FILE" "$AFI_DATA_DIR"
  rm -rf -- "$DATA_ABS" "$ENV_ABS"
  exit 0
fi

sc() { "$D" compose -p "$SMOKE_PROJECT" --env-file .env.example "$@"; }

step() { CURRENT_STEP="$1"; }
pass() { echo "PASS $CURRENT_STEP"; }
fail() { echo "FAIL $CURRENT_STEP: $1"; exit 1; }

teardown() {
  local rc=$? token
  trap - EXIT
  set +e
  if [ "$keep" -eq 1 ]; then
    if [ "$MARKER_CREATED" -eq 1 ]; then
      echo "démontage manuel : $D compose -p $SMOKE_PROJECT --env-file .env.example down -v --remove-orphans && $D volume rm $SMOKE_PROJECT-smoke-marker"
    fi
  elif [ "$MARKER_CREATED" -eq 1 ]; then
    token="$("$D" volume inspect -f '{{index .Labels "afi.smoke.token"}}' "$SMOKE_PROJECT-smoke-marker" 2>/dev/null | tr -d '\r')"
    if [ -n "$token" ] && [ "$token" = "$SMOKE_TOKEN" ]; then
      sc down -v --remove-orphans >/dev/null 2>&1
      "$D" volume rm "$SMOKE_PROJECT-smoke-marker" >/dev/null 2>&1
    else
      echo "TEARDOWN REFUSED: marker missing or foreign"
    fi
  fi
  rm -rf -- "$DATA_ABS" "$ENV_ABS"
  if [ "$rc" -eq 0 ]; then
    echo "SMOKE OK"
  else
    echo "SMOKE KO: $CURRENT_STEP"
  fi
  exit "$rc"
}
trap teardown EXIT

pass_env AFI_IMAGE_TAG AFI_ENV_FILE AFI_DATA_DIR AFI_BIND_ADDRESS API_HOST_PORT WEB_HOST_PORT REDIS_HOST_PORT POSTGRES_HOST_PORT

# --- 1. images -----------------------------------------------------------------------------------------------
step "images"
docker_client
D="$DOCKER_CMD"
if [ "$no_build" -eq 1 ]; then
  for image in afi-platform afi-postgres afi-web; do
    if ! "$D" image inspect "$image:$AFI_IMAGE_TAG" >/dev/null 2>&1; then
      echo "IMAGE ABSENT: $image:$AFI_IMAGE_TAG"
      exit 1
    fi
  done
else
  "$ROOT/scripts/docker/build-images.sh" >/dev/null || fail "build-images.sh"
fi
pass

# --- garde et marqueur ---------------------------------------------------------------------------------------
step "project guard"
if [ -n "$("$D" ps -a -q --filter "label=com.docker.compose.project=$SMOKE_PROJECT" | tr -d '\r')" ] ||
  [ -n "$("$D" volume ls -q --filter "label=com.docker.compose.project=$SMOKE_PROJECT" | tr -d '\r')" ]; then
  echo "PROJECT EXISTS"
  exit 1
fi
"$D" volume create --label "afi.smoke.token=$SMOKE_TOKEN" "$SMOKE_PROJECT-smoke-marker" >/dev/null || fail "marker volume"
MARKER_CREATED=1
if [ -n "$(find "$DATA_ABS" -mindepth 1 -print -quit)" ]; then
  fail "data folder is not empty"
fi
pass

# --- 2. démarrage --------------------------------------------------------------------------------------------
step "start"
LOG_FILE="$ENV_ABS/step.log"
DEADLINE=$((SECONDS + 420))
services_state() {
  local line service state health code bad=0 seen=""
  while IFS='|' read -r service state health code; do
    [ -n "$service" ] || continue
    seen="$seen $service"
    case "$service" in
      migrate) [ "$state" = "exited" ] && [ "${code:-1}" = "0" ] || bad=1 ;;
      *) [ "$state" = "running" ] && [ "$health" = "healthy" ] || bad=1 ;;
    esac
  done < <(sc ps -a --format '{{.Service}}|{{.State}}|{{.Health}}|{{.ExitCode}}' 2>/dev/null | tr -d '\r')
  for line in api worker voice web postgres redis fuseki migrate; do
    case " $seen " in *" $line "*) ;; *) bad=1 ;; esac
  done
  return "$bad"
}
up_ok=1
sc up -d --wait --wait-timeout 420 >"$LOG_FILE" 2>&1 || up_ok=0
if [ "$up_ok" -eq 0 ]; then
  # Some versions of the tool refuse an exited one-shot service under --wait: poll the same bound.
  until services_state; do
    [ "$SECONDS" -lt "$DEADLINE" ] || { tail -n 15 "$LOG_FILE" || true; fail "services not healthy within 420 s"; }
    sleep 5
  done
fi
services_state || fail "a service is not healthy, or migrate did not exit 0"
pass

# --- 3. santé depuis le réseau -------------------------------------------------------------------------------
step "health"
for svc in api voice worker; do
  sc exec -T "$svc" python -m app.healthcheck "$svc" >/dev/null || fail "healthcheck $svc"
done
ready="$(sc exec -T api python -c "
import urllib.request
r = urllib.request.urlopen('http://127.0.0.1:8000/ready', timeout=10)
print(r.status, r.read().decode())
" | tr -d '\r')"
[ "$(printf '%s' "$ready" | python3 -c 'import json,sys; s,_,b=sys.stdin.read().strip().partition(" "); print(s, json.loads(b) == {"ready": True, "failed": []})')" = "200 True" ] ||
  fail "/ready is not exactly ready with no failure"
web_check="$(sc exec -T api python -c "
import urllib.request
h = urllib.request.urlopen('http://web:3000/api/health', timeout=10).status
w = urllib.request.urlopen('http://web:3000/widget.js', timeout=10)
print(h, w.status, 'javascript' in w.headers.get('Content-Type', ''))
" | tr -d '\r')"
[ "$web_check" = "200 200 True" ] || fail "web health or widget.js"
pass

# --- 4. ports publiés ----------------------------------------------------------------------------------------
step "published ports"
case "$(sc port api 8000 | tr -d '\r')" in 127.0.0.1:*) ;; *) fail "api port is not on 127.0.0.1" ;; esac
case "$(sc port web 3000 | tr -d '\r')" in 127.0.0.1:*) ;; *) fail "web port is not on 127.0.0.1" ;; esac
pass

# --- 5. deux chargements -------------------------------------------------------------------------------------
step "load twice"
for run_no in 1 2; do
  out="$(sc run --rm -T load --json 2>"$LOG_FILE" | tr -d '\r' | grep '^{' | tail -n 1 || true)"
  [ -n "$out" ] || { tail -n 5 "$LOG_FILE" || true; fail "load $run_no printed no result"; }
  verdict="$(printf '%s' "$out" | python3 -c '
import json, sys
d = json.loads(sys.stdin.read())
ok = d.get("origin") == "synthetic" and d.get("form") == "clean" and d.get("provenance") == "generated" and d.get("tender_lots") == 21
print("yes" if ok else "no")
')"
  [ "$verdict" = "yes" ] || fail "load $run_no did not report synthetic, clean, generated, 21 lots"
done
pass

# --- 5b. ontologie ---------------------------------------------------------------------------------------------
step "ontology"
sc exec -T api python -m modules.dalila_ontology reasoner-selftest >/dev/null 2>"$LOG_FILE" ||
  { tail -n 5 "$LOG_FILE" || true; fail "reasoner-selftest"; }
versions=""
for run_no in 1 2; do
  out="$(sc exec -T api python -m modules.dalila_ontology rebuild --json 2>"$LOG_FILE" | tr -d '\r' | grep '^{' | tail -n 1 || true)"
  [ -n "$out" ] || { tail -n 5 "$LOG_FILE" || true; fail "ontology rebuild $run_no printed no result"; }
  version="$(printf '%s' "$out" | python3 -c '
import json, sys
d = json.loads(sys.stdin.read())
ok = d.get("loaded") is True and d.get("consistency", {}).get("consistent") is True and bool(d.get("version"))
print(d["version"] if ok else "no")
')"
  [ "$version" != "no" ] || fail "ontology rebuild $run_no was not loaded and consistent"
  versions="$versions $version"
done
# shellcheck disable=SC2086
[ "$(printf '%s\n' $versions | sort -u | wc -l | tr -d ' ')" = "1" ] || fail "the two ontology rebuilds gave different versions"
sc exec -T api python -m modules.dalila_ontology verify >/dev/null 2>"$LOG_FILE" ||
  { tail -n 5 "$LOG_FILE" || true; fail "ontology verify"; }
pass

# --- 5c. étude PDF -------------------------------------------------------------------------------------------
step "study pdf"
sc exec -T api python -m modules.dalila_study.tests.golden >/dev/null 2>"$LOG_FILE" ||
  { tail -n 5 "$LOG_FILE" || true; fail "study pdf golden"; }
pass

# --- 6. refus ------------------------------------------------------------------------------------------------
step "refusals"
env_value() { grep -m1 "^$1=" .env.example | cut -d= -f2-; }
pg_user="$(env_value POSTGRES_USER)"
pg_pass="$(env_value POSTGRES_PASSWORD)"
pg_db="$(env_value POSTGRES_DB)"
stack_url_other="postgresql+psycopg://$pg_user:$pg_pass@postgres:5432/afi_not_stack"
stack_url_forged="postgresql+psycopg://$pg_user:$pg_pass@postgres:5432/$pg_db?options=-c%20afi.stack%3Dcompose"
sc exec -T postgres sh -c 'createdb -U "$POSTGRES_USER" afi_not_stack' >/dev/null || fail "create second database"
rc=0
sc run --rm -T -e "DATABASE_URL=$stack_url_other" load >/dev/null 2>&1 || rc=$?
[ "$rc" -eq 2 ] || fail "unmarked database: exit $rc, expected 2"
schemas="$(printf '%s\n' "select count(*) from pg_namespace where nspname = 'proc_contracts';" |
  sc exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d afi_not_stack -tA' | tr -d '\r[:space:]')"
[ "$schemas" = "0" ] || fail "the refused load left a proc_contracts schema"
rc=0
sc run --rm -T -e "DATABASE_URL=$stack_url_forged" load >/dev/null 2>&1 || rc=$?
[ "$rc" -eq 4 ] || fail "forged option: exit $rc, expected 4"
unset stack_url_other stack_url_forged pg_pass
pass

# --- 7. phase B : les deux produits ---------------------------------------------------------------------------
step "products"
ADMIN_EMAIL="smoke-admin@example.com"
USER_EMAIL="smoke-user@example.com"
ADMIN_PW="$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')"
USER_PW="$(od -An -tx1 -N16 /dev/urandom | tr -d ' \n')"
TOTP_KEY="$(python3 -I -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
ENV_REL="../$(basename "$ENV_ABS")/phase-b.env"
{
  grep -v -e '^IDENTITY_SUPERADMIN_EMAIL=' -e '^IDENTITY_SUPERADMIN_PASSWORD=' -e '^IDENTITY_TOTP_KEY=' \
    -e '^IDENTITY_INVITE_URL=' -e '^SMTP_' .env.example
  printf 'IDENTITY_SUPERADMIN_EMAIL=%s\n' "$ADMIN_EMAIL"
  printf 'IDENTITY_SUPERADMIN_PASSWORD=%s\n' "$ADMIN_PW"
  printf 'IDENTITY_TOTP_KEY=%s\n' "$TOTP_KEY"
  # same address as WEB in smoke_pages.py: the e-mailed link is fetched as is
  printf 'IDENTITY_INVITE_URL=%s\n' 'http://web:3000/fr/invitation'
  # the SMTP sink runs inside the api container during the smoke only; it is not a Compose service
  printf 'SMTP_HOST=127.0.0.1\nSMTP_PORT=2525\nSMTP_TLS=none\nSMTP_FROM=smoke@example.test\n'
} >"$ENV_ABS/phase-b.env"
chmod 600 "$ENV_ABS/phase-b.env" 2>/dev/null || true
AFI_ENV_FILE="$ENV_REL"
sc up -d --wait --wait-timeout 420 api >"$LOG_FILE" 2>&1 || { tail -n 15 "$LOG_FILE" || true; fail "api did not restart healthy with the super admin"; }

config="$(SMOKE_ADMIN_EMAIL="$ADMIN_EMAIL" SMOKE_USER_EMAIL="$USER_EMAIL" SMOKE_ADMIN_PW="$ADMIN_PW" SMOKE_USER_PW="$USER_PW" \
  python3 -I -c '
import json, os
fr = json.load(open("web/messages/fr.json", encoding="utf-8"))
ar = json.load(open("web/messages/ar.json", encoding="utf-8"))
TITLES = ("timeline", "signed", "durations", "planGap", "watchlist")


def rassed_texts(m):
    return [m["dashboard"]["inProgress"], m["dashboard"]["ofTotal"].replace("{total}", "21")] \
        + [m["charts"][name]["title"] for name in TITLES] + [m["charts"]["simulated"]]


print(json.dumps({
    "admin_email": os.environ["SMOKE_ADMIN_EMAIL"],
    "admin_password": os.environ["SMOKE_ADMIN_PW"],
    "user_email": os.environ["SMOKE_USER_EMAIL"],
    "user_password": os.environ["SMOKE_USER_PW"],
    "texts": {
        "rassed": rassed_texts(fr),
        "ar_rassed": rassed_texts(ar),
        "invitation": [fr["invitation"]["title"]],
        "dalila": [fr["dalila"]["conversation"]["title"]],  # the guided conversation screen (#30) replaced the placeholder
    },
}))
')"
case "$config" in *"'''"*) fail "a configuration value contains three quotes" ;; esac
pages_out="$({
  printf 'import json\nSMOKE_CONFIG = json.loads(r%s%s%s)\n' "'''" "$config" "'''"
  cat scripts/docker/smoke_pages.py
} | sc exec -T api python - 2>&1 | tr -d '\r')" || true
unset config
printf '%s\n' "$pages_out" | grep -E '^(PASS|FAIL) ' || true
if printf '%s\n' "$pages_out" | grep -q '^FAIL '; then
  fail "a product page check failed"
fi
[ "$(printf '%s\n' "$pages_out" | grep -c '^PASS ')" -eq 13 ] || fail "the page checks did not all run"
pass

# --- 8. journaux -----------------------------------------------------------------------------------------------
step "logs"
PATTERNS="$ENV_ABS/patterns"
{
  printf '%s\n' 'admin=' 'Randomly generated admin password' "$ADMIN_PW" "$USER_PW" "$TOTP_KEY"
  [ -z "$(env_value POSTGRES_PASSWORD)" ] || env_value POSTGRES_PASSWORD
} >"$PATTERNS"
sc logs --no-color >"$ENV_ABS/all.log" 2>&1 || true
if grep -q -F -f "$PATTERNS" "$ENV_ABS/all.log"; then
  fail "the logs hold a forbidden string ($(grep -c -F -f "$PATTERNS" "$ENV_ABS/all.log") line(s))"
fi
pass

# --- 9. démontage par le trap ----------------------------------------------------------------------------------
step "teardown"
