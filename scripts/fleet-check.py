#!/usr/bin/env python3
"""fleet-check.py -- chaque depot d'image du parc respecte-t-il les regles ?

    fleet-check.py <proprietaire>     une ligne par ecart ; code 1 s'il y en a

Ce qu'aucune CI de depot ne voit, parce que c'est une ABSENCE : le 2026-12-06,
haproxy n'avait pas de veille de version (trois correctifs de retard, tout
vert) et le parc etait partage entre deux versions du gabarit.

Les depots sont decouverts (`*-hardened`, ni archives ni forks), jamais listes :
un depot neuf est controle des sa creation.

  veille     une veille de version planifiee
  alerte     toute veille planifiee ouvre une issue en cas d'echec
  epingle    hardened-ci a sa derniere release (24 h de grace)
  copie      aucune copie d'epingle hors d'un `uses:`
  push       tout `git push` sait se rejouer apres un rebase
  planning   aucun workflow planifie desactive ou muet

Aucune dependance hors stdlib. GH_TOKEN dans l'environnement.
"""
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

GRACE = timedelta(hours=24)
# GitHub lance les crons jusqu'a neuf heures en retard (2026-12-04).
MUET = {"quotidien": timedelta(hours=48), "hebdomadaire": timedelta(days=9)}
VEILLES = ("version-watch.yml", "version-check.yml")
# security-audit ouvre sa propre issue, une par image.
SANS_ALERTE = ("security-audit.yml",)
APPEL = r"jbsky/hardened-ci/\.github/workflows/"
# Ancre en debut de ligne : une commande qui LIT l'epingle n'en est pas une.
USES_RE = re.compile(r"^\s*(?:- )?uses:\s*jbsky/hardened-ci/\S*@(\S+)", re.M)
CRON_RE = re.compile(r"cron:\s*['\"]([^'\"]+)['\"]")


def code(texte):
    """Le workflow sans ses lignes de commentaire."""
    return "\n".join(l for l in texte.splitlines() if not l.lstrip().startswith("#"))


def rythme(cron):
    """Quotidien si jour du mois, mois et jour de semaine sont libres."""
    return "quotidien" if cron.split()[2:] == ["*", "*", "*"] else "hebdomadaire"


def check_files(workflows, release, release_age):
    """Ecarts lisibles dans les fichiers. workflows : {nom: texte}."""
    ecarts = []
    planifies = {n: t for n, t in ((n, code(t)) for n, t in workflows.items()) if CRON_RE.search(t)}
    if not any(v in planifies for v in VEILLES):
        ecarts.append("aucune veille de version planifiee")
    perimes = set()
    for nom, brut in sorted(workflows.items()):
        t = code(brut)
        if nom in planifies and nom not in SANS_ALERTE \
                and not re.search(APPEL + r"(watch-notify|version-watch|python-watch)\.yml@", t):
            ecarts.append(f"{nom} : un echec n'ouvre aucune issue (watch-notify absent)")
        perimes |= {s for s in USES_RE.findall(t) if s != release["sha"]}
        if re.search(r"repository:\s*jbsky/hardened-ci\s*\n\s*ref:\s*[0-9a-f]{40}", t):
            ecarts.append(f"{nom} : copie de l'epingle hardened-ci (la lire dans build-push.yml)")
        if re.search(r"\bgit push\b", t) and "git pull --rebase" not in t:
            ecarts.append(f"{nom} : git push sans reprise")
    if perimes and release_age > GRACE:
        ecarts.append(f"hardened-ci pas a {release['tag']} ({', '.join(sorted(s[:7] for s in perimes))})")
    return ecarts


def check_schedule(nom, cron, etat, dernier, maintenant):
    """Ecart d'un workflow planifie ; `dernier` : son dernier run planifie, ou
    a defaut sa creation."""
    if etat != "active":
        return [f"{nom} : workflow desactive ({etat})"]
    age = maintenant - dernier
    if age > MUET[rythme(cron)]:
        return [f"{nom} : aucun run planifie depuis {age.days} jours"]
    return []


def api(chemin, brut=False):
    req = urllib.request.Request(f"https://api.github.com/{chemin}", headers={
        "Accept": "application/vnd.github.raw+json" if brut else "application/vnd.github+json"})
    if os.environ.get("GH_TOKEN"):
        req.add_unredirected_header("Authorization", f"Bearer {os.environ['GH_TOKEN']}")
    with urllib.request.urlopen(req, timeout=60) as r:
        d = r.read().decode()
    return d if brut else json.loads(d)


def pages(chemin):
    n = 1
    while lot := api(f"{chemin}?per_page=100&page={n}"):
        yield from lot
        n += 1


def date(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def check_repo(depot, release, maintenant):
    dossier = f"repos/{depot}/contents/.github/workflows"
    workflows = {f["name"]: api(f"{dossier}/{f['name']}", brut=True)
                 for f in api(dossier) if f["name"].endswith((".yml", ".yaml"))}
    ecarts = check_files(workflows, release, maintenant - release["date"])
    connus = {w["path"].rsplit("/", 1)[-1]: w
              for w in api(f"repos/{depot}/actions/workflows?per_page=100")["workflows"]}
    for nom, texte in sorted(workflows.items()):
        m = CRON_RE.search(code(texte))
        if not m:
            continue
        w = connus.get(nom)
        if w is None:
            ecarts.append(f"{nom} : inconnu de GitHub Actions")
            continue
        runs = api(f"repos/{depot}/actions/workflows/{w['id']}/runs?event=schedule&per_page=1")["workflow_runs"]
        dernier = date(runs[0]["created_at"] if runs else w["created_at"])
        ecarts += check_schedule(nom, m.group(1), w["state"], dernier, maintenant)
    return ecarts


def main(argv):
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    proprio = argv[0]
    r = api(f"repos/{proprio}/hardened-ci/releases/latest")
    release = {"tag": r["tag_name"], "date": date(r["published_at"]),
               "sha": api(f"repos/{proprio}/hardened-ci/commits/{r['tag_name']}")["sha"]}
    depots = sorted(d["full_name"] for d in pages(f"users/{proprio}/repos")
                    if d["name"].endswith("-hardened") and not d["archived"] and not d["fork"])
    if not depots:
        print("aucun depot *-hardened trouve : decouverte cassee")
        return 1
    maintenant = datetime.now(timezone.utc)
    ecarts = [f"- {d.split('/')[1]} : {e}" for d in depots for e in check_repo(d, release, maintenant)]
    print("\n".join(ecarts) if ecarts else f"{len(depots)} depots conformes, hardened-ci {release['tag']}")
    return 1 if ecarts else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
