#!/usr/bin/env bash
# =====================================================================
#  healthy-seen.sh -- chaque image eprouvee a-t-elle eu au moins un
#  conteneur `healthy` pendant le job ?
#
#  Pourquoi : `Wait for healthy` du gabarit ne voit que les services
#  compose. Un depot sans compose_service (bind9) ne prouvait son
#  HEALTHCHECK que si son smoke le testait -- vrai pour bind9, mais
#  rien ne le garantissait : un smoke qui l'oublie passait au vert.
#  Cette porte le prouve pour toutes les images, quel que soit le
#  chemin de test.
#
#  Methode : le flux `docker events` est enregistre EN DIRECT depuis
#  avant le demarrage des conteneurs. Le relire apres coup ne marche
#  pas : l'historique du demon est borne et chaque sonde y ajoute 3
#  exec_* -- des health_status s'y perdaient (mesure le 2026-12-02).
#  La correspondance se fait sur l'ID d'image, pas sur le nom : le
#  conteneur tourne sous le tag du compose ou d'un retag.
#
#  Usage :
#    healthy-seen.sh record <events.jsonl>          (au premier plan ; a lancer en &)
#    healthy-seen.sh check  <events.jsonl> <image>...
#    healthy-seen.sh exempt <image>...   (images declarees healthcheck_exempt)
#  check sort 0 si chaque image a ete vue healthy, 1 sinon. exempt sort 1 si
#  une image exemptee porte un HEALTHCHECK : l'exemption expire d'elle-meme.
# =====================================================================
set -euo pipefail

a_healthcheck() { [ "$(docker image inspect -f '{{if .Config.Healthcheck}}oui{{end}}' "$1")" = oui ]; }

case "${1:-}" in
  record)
    exec docker events --filter type=container --format '{{json .}}' > "${2:?fichier}"
    ;;
  exempt)
    shift; rc=0
    for img in "$@"; do
      if a_healthcheck "$img"; then
        echo "ECHEC -- $img : exemption obsolete, l'image porte un HEALTHCHECK -- retirer healthcheck_exempt de .github/hardened-ci.json"
        rc=1
      else
        echo "exempte -- $img : sans HEALTHCHECK, exemption declaree"
      fi
    done
    exit $rc
    ;;
  check) ;;
  *) echo "usage: $0 record <events.jsonl> | check <events.jsonl> <image>... | exempt <image>..." >&2; exit 2 ;;
esac

ev="${2:?fichier des evenements}"; shift 2
[ "$#" -gt 0 ] || { echo "usage: $0 check <events.jsonl> <image>..." >&2; exit 2; }
[ -f "$ev" ] || { echo "ECHEC -- flux d'evenements absent : $ev"; exit 1; }

# IDs des images dont un conteneur a emis `health_status: healthy`. Le nom
# porte par l'evenement est resolu en ID ici, tant que l'image est locale.
declare -A vus=()
while read -r ref; do
  [ -n "$ref" ] || continue
  id=$(docker image inspect -f '{{.Id}}' "$ref" 2>/dev/null) || continue
  vus[$id]=1
done < <(jq -r 'select(.Action == "health_status: healthy") | .Actor.Attributes.image' "$ev" | sort -u)

rc=0
for img in "$@"; do
  if ! id=$(docker image inspect -f '{{.Id}}' "$img" 2>/dev/null); then
    echo "ECHEC -- $img : image introuvable localement"; rc=1; continue
  fi
  if ! a_healthcheck "$img"; then
    echo "ECHEC -- $img : aucune instruction HEALTHCHECK (tier Platine : obligatoire)"; rc=1; continue
  fi
  if [ -n "${vus[$id]:-}" ]; then
    echo "OK -- $img : un conteneur de cette image a ete healthy pendant le job"
  else
    echo "ECHEC -- $img : aucun conteneur de cette image n'a ete healthy pendant le job"
    echo "         (compose_service absent ET smoke qui ne demarre pas l'image, ou HEALTHCHECK en echec)"
    rc=1
  fi
done
exit $rc
