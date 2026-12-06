#!/usr/bin/env python3
"""upstream-watch.py -- monte versions.json vers le dernier correctif amont.

    upstream-watch.py [--update]     rapport JSON sur stdout

Lit `upstream` dans .github/hardened-ci.json :

    {"key": "haproxy", "source": "haproxy", "eol": "haproxy"}
    {"key": "varnish", "source": "github", "eol": "varnish",
     "repo": "varnish/varnish", "tag": "varnish-{version}",
     "asset": "varnish-{version}.tar.gz"}

key     cle de versions.json ; <key>_sha256 est reecrit dans le meme geste
source  haproxy (releases.json de haproxy.org) ou github (releases d'un depot)
eol     produit endoflife.date, qui dit si la branche est encore maintenue

Seul un correctif de la MEME branche (X.Y) est une cible : changer de branche
reste une decision humaine, reclamee par une anomalie quand la notre meurt.
Le rapport porte `target` (null si a jour) et `errors`. Les deux peuvent etre
remplis : le dernier correctif d'une branche morte se prend quand meme.
Une source archivee, renommee ou muette est une anomalie, jamais « a jour ».

Aucune dependance hors stdlib. A lancer a la racine du depot d'image.
"""
import hashlib
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
CHAMPS = {"haproxy": (), "github": ("repo", "tag", "asset")}


def cle(v):
    return tuple(int(x) for x in v.split("."))


def branche(v):
    return v.rsplit(".", 1)[0]


def decide(current, versions):
    """(cible ou None, anomalies)."""
    notres = [v for v in versions if VERSION_RE.match(v) and branche(v) == branche(current)]
    if not notres:
        return None, [f"aucune version {branche(current)}.x chez l'amont : source morte ou branche retiree"]
    derniere = max(notres, key=cle)
    if cle(derniere) < cle(current):
        return None, [f"l'amont ({derniere}) est plus ancien que versions.json ({current}) : mauvaise source ?"]
    return (None if derniere == current else derniere), []


def repo_errors(repo, declare):
    if repo["full_name"].lower() != declare.lower():
        return [f"{declare} a ete renomme {repo['full_name']} : corriger upstream.repo"]
    if repo["archived"]:
        return [f"{declare} est archive : le projet vit ailleurs"]
    return []


def eol_errors(version, releases, produit):
    b = branche(version)
    for r in releases:
        if r["name"] == b:
            if not r["isEol"]:
                return []
            vivantes = ", ".join(x["name"] for x in releases if not x["isEol"])
            return [f"{produit} {b} est en fin de vie ; branches maintenues : {vivantes}"]
    return [f"{produit} {b} inconnue d'endoflife.date"]


def check_spec(spec):
    if not isinstance(spec, dict):
        raise SystemExit("upstream-watch: .github/hardened-ci.json ne declare pas `upstream`")
    if spec.get("source") not in CHAMPS:
        raise SystemExit(f"upstream-watch: source {spec.get('source')!r} inconnue ({', '.join(CHAMPS)})")
    manquants = [k for k in ("key", "eol", *CHAMPS[spec["source"]]) if not spec.get(k)]
    if manquants:
        raise SystemExit(f"upstream-watch: champs absents de `upstream` : {', '.join(manquants)}")
    return spec


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "upstream-watch"})
    # Anonyme, l'API GitHub partage 60 requetes/h avec tout le runner (403 du
    # 2026-11-28). Entete « unredirected » : le jeton ne suit aucune redirection.
    if url.startswith("https://api.github.com/") and os.environ.get("GH_TOKEN"):
        req.add_unredirected_header("Authorization", f"Bearer {os.environ['GH_TOKEN']}")
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def source_haproxy(spec, current):
    base = f"https://www.haproxy.org/download/{branche(current)}/src"
    rel = json.loads(fetch(f"{base}/releases.json"))["releases"]

    def archive(v):
        return f"{base}/{rel[v]['file']}", rel[v]["sha256"]
    return list(rel), archive, []


def source_github(spec, current):
    api = f"https://api.github.com/repos/{spec['repo']}"
    errors = repo_errors(json.loads(fetch(api)), spec["repo"])
    avant, apres = spec["tag"].split("{version}")
    rel = {}
    for r in json.loads(fetch(f"{api}/releases?per_page=100")):
        t = r["tag_name"]
        if not (r["prerelease"] or r["draft"]) and t.startswith(avant) and t.endswith(apres):
            rel[t[len(avant):len(t) - len(apres)]] = r

    def archive(v):
        nom = spec["asset"].format(version=v)
        for a in rel[v]["assets"]:
            if a["name"] == nom:
                return a["browser_download_url"], (a.get("digest") or "").removeprefix("sha256:")
        raise SystemExit(f"upstream-watch: {nom} absent de la release {v}")
    return list(rel), archive, errors


SOURCES = {"haproxy": source_haproxy, "github": source_github}


def empreinte(url, annonce):
    """sha256 de l'archive reellement telechargee, confronte a celui annonce."""
    h = hashlib.sha256(fetch(url)).hexdigest()
    if annonce and annonce != h:
        raise SystemExit(f"upstream-watch: {url} : sha256 {h}, {annonce} annonce par l'amont")
    return h


def main(argv):
    spec = check_spec(json.loads(Path(".github/hardened-ci.json").read_text()).get("upstream"))
    vj = Path("versions.json")
    versions = json.loads(vj.read_text())
    key = spec["key"]
    current = versions[key]
    connues, archive, errors = SOURCES[spec["source"]](spec, current)
    # Rien ne se monte depuis une source qui n'est plus celle du projet.
    target, e = (None, []) if errors else decide(current, connues)
    errors += e
    eol = json.loads(fetch(f"https://endoflife.date/api/v1/products/{spec['eol']}/"))
    errors += eol_errors(current, eol["result"]["releases"], spec["eol"])
    if target and "--update" in argv:
        sha = empreinte(*archive(target))
        # Remplacement des deux valeurs : la mise en forme du fichier reste.
        texte = vj.read_text()
        for k, v in ((key, target), (f"{key}_sha256", sha)):
            texte, n = re.subn(rf'("{re.escape(k)}"\s*:\s*")[^"]*"', rf'\g<1>{v}"', texte)
            if n != 1:
                raise SystemExit(f"upstream-watch: {n} cle(s) {k} dans versions.json, une attendue")
        vj.write_text(texte)
    json.dump({"key": key, "current": current, "target": target, "errors": errors}, sys.stdout)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
