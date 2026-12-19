#!/usr/bin/env python3
"""python-watch.py -- monte les paquets Python epingles d'un depot d'image.

    python-watch.py [--update]     rapport JSON sur stdout

Lit requirements.txt (embarque dans l'image) et requirements-build.txt (outils
de build, jamais embarques) a la racine : `nom==version` + sha256, rien d'autre.

Une version est prise quand elle est stable, non retiree, et que le meme
fichier (roue ou archive) est en ligne depuis AGE_MIN : une version compromise
est en general retiree avant. Une nouvelle majeure d'un paquet embarque reste
une decision humaine ; elle est signalee, jamais prise.

Les dependances ne sont pas resolues ici : le build installe avec --no-deps
puis `pip check`, qui refuse un arbre incomplet AVANT le commit.

Rapport : `changed` ({name, old, new, file}), `errors`, `subject`.
Aucune dependance hors stdlib.
"""
import json
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

AGE_MIN = timedelta(days=14)
# {fichier: les nouvelles majeures sont-elles prises ?}
LOCKS = {"requirements.txt": False, "requirements-build.txt": True}
BLOC_RE = re.compile(r"^([A-Za-z0-9][\w.-]*)==([^\s;\\]+)((?: \\\n    --hash=sha256:[0-9a-f]{64})+)$", re.M)
STABLE_RE = re.compile(r"^\d+(\.\d+)*$")


def cle(v):
    return tuple(map(int, v.split(".")))


def lire(texte):
    """[(nom, version, sha256s)] ; refuse toute ligne qui n'est pas epinglee."""
    reste = [l for l in BLOC_RE.sub("", texte).splitlines() if l.strip() and not l.startswith("#")]
    if reste:
        raise ValueError(f"epingle sans la forme nom==version + sha256 : {reste[0]!r}")
    return [(n, v, re.findall(r"[0-9a-f]{64}", h)) for n, v, h in BLOC_RE.findall(texte)]


def remplacer(texte, nom, version, shas):
    bloc = f"{nom}=={version}" + "".join(f" \\\n    --hash=sha256:{s}" for s in shas)
    return BLOC_RE.sub(lambda m: bloc if m[1] == nom else m[0], texte)


def homologue(nom_fichier, ancienne, nouvelle, fichiers):
    """Le fichier de `nouvelle` qui correspond a `nom_fichier`, ou None."""
    voulu = nom_fichier.replace(f"-{ancienne}", f"-{nouvelle}", 1)
    for f in fichiers:
        if f["filename"] == voulu:
            return f
    # py2.py3-none-any devient py3-none-any : la meme roue universelle.
    universelles = [f for f in fichiers if f["filename"].endswith("-none-any.whl")]
    if nom_fichier.endswith("-none-any.whl") and len(universelles) == 1:
        return universelles[0]
    return None


def publie(f):
    return datetime.fromisoformat(f["upload_time_iso_8601"].replace("Z", "+00:00"))


def decider(nom, version, shas, releases, maintenant, majeures):
    """((version, sha256s) ou None, anomalies)."""
    par_sha = {f["digests"]["sha256"]: f for f in releases.get(version, [])}
    if not STABLE_RE.match(version) or any(s not in par_sha for s in shas):
        raise ValueError(f"{nom} {version} : epingle inconnue de PyPI")
    actuels = [par_sha[s] for s in shas]
    anomalies = []
    if any(f["yanked"] for f in actuels):
        anomalies.append(f"{nom} {version} : version retiree de PyPI par son auteur")

    cible, majeure = None, None
    montees = [v for v in releases if STABLE_RE.match(v) and cle(v) > cle(version)]
    for v in sorted(montees, key=cle):
        fichiers = [f for f in releases[v] if not f["yanked"]]
        # Murs d'abord : une roue peut arriver des heures apres l'archive.
        if not fichiers or maintenant - max(map(publie, fichiers)) < AGE_MIN:
            continue
        # 2026 -> 2027 (tzdata, pytz) est une date, pas une majeure.
        if cle(v)[0] != cle(version)[0] and cle(version)[0] < 2000 and not majeures:
            majeure = v
            continue
        homologues = [homologue(f["filename"], version, v, fichiers) for f in actuels]
        if None in homologues:
            anomalies.append(f"{nom} {v} : pas de fichier equivalent a {actuels[homologues.index(None)]['filename']}")
            continue
        cible = (v, [f["digests"]["sha256"] for f in homologues])
    if majeure:
        anomalies.append(f"{nom} {version} : nouvelle majeure {majeure}, montee humaine")
    return cible, anomalies


def releases_pypi(nom):
    with urllib.request.urlopen(f"https://pypi.org/pypi/{nom}/json", timeout=60) as r:
        return json.load(r)["releases"]


def main(argv):
    if argv not in ([], ["--update"]):
        print(__doc__, file=sys.stderr)
        return 2
    locks = [Path(f) for f in LOCKS if Path(f).is_file()]
    if not locks:
        raise ValueError(f"aucun de {', '.join(LOCKS)} : rien a veiller")
    changed, errors, maintenant = [], [], datetime.now(timezone.utc)
    for lock in locks:
        texte = lock.read_text()
        for nom, version, shas in lire(texte):
            cible, anomalies = decider(nom, version, shas, releases_pypi(nom), maintenant, LOCKS[lock.name])
            errors += anomalies
            if cible:
                texte = remplacer(texte, nom, *cible)
                changed.append({"name": nom, "old": version, "new": cible[0], "file": lock.name})
        if argv:
            lock.write_text(texte)
    subject = "build(py): " + ", ".join(f"{c['name']} {c['old']} -> {c['new']}" for c in changed)
    print(json.dumps({"changed": changed, "errors": errors, "subject": subject}, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, OSError) as e:
        print(f"python-watch: {e}", file=sys.stderr)
        sys.exit(1)
