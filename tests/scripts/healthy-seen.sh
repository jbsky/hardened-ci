#!/usr/bin/env bash
# Test de healthy-seen.sh : chaque image eprouvee doit avoir eu au moins un
# conteneur `healthy` pendant le job, que le test passe par compose ou par le
# smoke du depot (bind9 n'a pas de compose_service : `Wait for healthy` du
# gabarit ne le voit pas, seul son scripts/test.sh le prouvait).
# Le flux d'evenements est enregistre EN DIRECT : l'historique du demon est
# borne et chaque sonde y ajoute 3 exec_* -- une relecture apres coup perdait
# des health_status (mesure le 2026-12-02). Docker requis.
set -euo pipefail
R="$(cd "$(dirname "$0")/../.." && pwd)"; S="$R/scripts"
T=$(mktemp -d)
fail=0
ok() { echo "ok   $*"; }
ko() { echo "FAIL $*"; fail=1; }
BASE="alpine:3.24@sha256:294b683cb724975bec92580e1e685676bd4b50bda910ddb8c51d4cabeaec77e6"
# shellcheck disable=SC2329  # appelee par le trap EXIT
cleanup() {
  [ -n "${REC:-}" ] && kill "$REC" 2>/dev/null || true
  docker rm -f hs-run-ok hs-run-ko >/dev/null 2>&1 || true
  docker rmi -f hs-ok:test hs-ok:retag hs-ko:test hs-never:test hs-sans:test >/dev/null 2>&1 || true
  rm -rf "$T"
}
trap cleanup EXIT

img() {  # $1 = tag, $2 = ligne HEALTHCHECK (vide = aucune)
  mkdir -p "$T/$1"
  printf 'FROM %s\n%s\nCMD ["sleep","60"]\n' "$BASE" "$2" > "$T/$1/Dockerfile"
  docker build -q -t "$1" "$T/$1" >/dev/null
}
img hs-ok:test    'HEALTHCHECK --interval=1s --start-period=1s CMD true'
img hs-ko:test    'HEALTHCHECK --interval=1s --start-period=1s --retries=1 CMD false'
img hs-never:test 'HEALTHCHECK --interval=1s CMD true'
img hs-sans:test  ''
# Le conteneur tourne sous un AUTRE nom que celui eprouve (retag, compose) :
# la correspondance doit se faire sur l'ID d'image.
docker tag hs-ok:test hs-ok:retag

"$S/healthy-seen.sh" record "$T/ev.jsonl" & REC=$!
sleep 1
docker run -d --name hs-run-ok hs-ok:retag >/dev/null
docker run -d --name hs-run-ko hs-ko:test  >/dev/null
for _ in $(seq 20); do
  [ "$(docker inspect -f '{{.State.Health.Status}}' hs-run-ok)" = healthy ] \
    && [ "$(docker inspect -f '{{.State.Health.Status}}' hs-run-ko)" = unhealthy ] && break
  sleep 1
done
docker rm -f hs-run-ok hs-run-ko >/dev/null
sleep 1; kill "$REC" 2>/dev/null || true; wait "$REC" 2>/dev/null || true; REC=""

if "$S/healthy-seen.sh" check "$T/ev.jsonl" hs-ok:test >"$T/o1" 2>&1; then ok "image vue healthy sous un autre tag : acceptee"
else ko "image healthy refusee"; cat "$T/o1"; fi

if "$S/healthy-seen.sh" check "$T/ev.jsonl" hs-ko:test >"$T/o2" 2>&1; then ko "image jamais healthy (sonde en echec) acceptee"; cat "$T/o2"
elif grep -q 'hs-ko:test' "$T/o2"; then ok "image unhealthy refusee (nommee)"
else ko "unhealthy refusee sans la nommer"; cat "$T/o2"; fi

if "$S/healthy-seen.sh" check "$T/ev.jsonl" hs-never:test >"$T/o3" 2>&1; then ko "image jamais demarree acceptee"; cat "$T/o3"
else ok "image jamais demarree refusee"; fi

if "$S/healthy-seen.sh" check "$T/ev.jsonl" hs-sans:test >"$T/o4" 2>&1; then ko "image sans HEALTHCHECK acceptee"; cat "$T/o4"
elif grep -q 'HEALTHCHECK' "$T/o4"; then ok "image sans HEALTHCHECK refusee (dit pourquoi)"
else ko "sans HEALTHCHECK refusee sans le dire"; cat "$T/o4"; fi

if "$S/healthy-seen.sh" check "$T/ev.jsonl" hs-ok:test hs-ko:test >"$T/o5" 2>&1; then ko "lot avec une image en echec accepte"
else ok "une image en echec fait echouer le lot"; fi

: > "$T/vide.jsonl"
if "$S/healthy-seen.sh" check "$T/vide.jsonl" hs-ok:test >"$T/o6" 2>&1; then ko "flux vide accepte"
else ok "flux vide refuse"; fi

# --- exemption declaree (healthcheck_exempt) ---
# Le gabarit n'a ni service ni HEALTHCHECK : il se declare exempte, avec une
# raison. L'exemption expire seule : une image exemptee qui porte un
# HEALTHCHECK est refusee (sinon une image nee du gabarit la garderait).
if "$S/healthy-seen.sh" exempt hs-sans:test >"$T/o7" 2>&1; then ok "exemption d'une image sans HEALTHCHECK acceptee"
else ko "exemption legitime refusee"; cat "$T/o7"; fi
if "$S/healthy-seen.sh" exempt hs-ok:test >"$T/o8" 2>&1; then ko "exemption d'une image AVEC HEALTHCHECK acceptee"; cat "$T/o8"
elif grep -q 'obsolete' "$T/o8"; then ok "exemption obsolete refusee (dit pourquoi)"
else ko "exemption obsolete refusee sans le dire"; cat "$T/o8"; fi

exit $fail
