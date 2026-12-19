#!/usr/bin/env python3
"""Tests de fleet-check.py : un depot conforme, puis un defaut a la fois."""
import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

_spec = importlib.util.spec_from_file_location("fleet_check", Path(__file__).resolve().parent / "fleet-check.py")
fc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fc)

SHA, VIEUX = "a" * 40, "b" * 40
RELEASE = {"tag": "v9.9.9", "sha": SHA}
U = "    uses: jbsky/hardened-ci/.github/workflows/"
CRON = "on:\n  schedule:\n    - cron: '0 6 * * *'\n"
CONFORME = {
    "build-push.yml": f"{U}build-push.yml@{SHA} # v9.9.9\n",
    "version-watch.yml": f"{CRON}{U}version-watch.yml@{SHA} # v9.9.9\n",
    "python-watch.yml": f"{CRON}{U}python-watch.yml@{SHA} # v9.9.9\n",
    "base-watch.yml": f"{CRON}{U}base-watch.yml@{SHA}\n{U}watch-notify.yml@{SHA}\n",
    "security-audit.yml": f"{CRON}{U}security-audit.yml@{SHA}\n",
}
JOUR = timedelta(days=1)


class Fichiers(unittest.TestCase):
    def ecarts(self, age=2 * JOUR, **change):
        w = {**CONFORME, **{k.replace("_", "-") + ".yml": v for k, v in change.items()}}
        return fc.check_files({k: v for k, v in w.items() if v is not None}, RELEASE, age)

    def seul(self, motif, **kw):
        e = self.ecarts(**kw)
        self.assertEqual(len(e), 1, e)
        self.assertIn(motif, e[0])

    def test_conforme(self):
        self.assertEqual(self.ecarts(), [])

    def test_sans_veille(self):
        self.seul("aucune veille", version_watch=None)

    def test_veille_jamais_planifiee(self):
        self.seul("aucune veille", version_watch=f"on: workflow_dispatch\n{U}version-watch.yml@{SHA}\n")

    def test_cron_en_commentaire(self):
        self.seul("aucune veille", version_watch="#    - cron: '0 6 * * *'\n")

    def test_sans_alerte(self):
        self.seul("base-watch.yml : un echec", base_watch=f"{CRON}{U}base-watch.yml@{SHA}\n")

    def test_alerte_en_commentaire(self):
        self.seul("un echec", base_watch=f"{CRON}#{U}watch-notify.yml@{SHA}\n")

    def test_epingle_perimee(self):
        self.seul("pas a v9.9.9", build_push=f"{U}build-push.yml@{VIEUX}\n")

    def test_epingle_perimee_dans_la_grace(self):
        self.assertEqual(self.ecarts(age=JOUR / 2, build_push=f"{U}build-push.yml@{VIEUX}\n"), [])

    def test_epingle_flottante(self):
        self.seul("pas a v9.9.9", build_push=f"{U}build-push.yml@main\n")

    def test_commande_qui_lit_l_epingle(self):
        self.assertEqual(self.ecarts(x=r"          sha=$(sed -nE 's|^ *uses: jbsky/hardened-ci/\.github/workflows/build-push\.yml@([0-9a-f]{40}).*|\1|p' f)" + "\n"), [])

    def test_epingle_perimee_d_une_action(self):
        self.seul("pas a v9.9.9", x=f"      - uses: jbsky/hardened-ci/versions@{VIEUX}\n")

    def test_copie_d_epingle(self):
        self.seul("copie", x=f"          repository: jbsky/hardened-ci\n          ref: {SHA} # v9.9.9\n")

    def test_epingle_lue(self):
        self.assertEqual(self.ecarts(x="repository: jbsky/hardened-ci\n  ref: ${{ steps.hci.outputs.sha }}\n"), [])

    def test_push_sans_reprise(self):
        self.seul("sans reprise", x="          git push\n")

    def test_push_avec_reprise(self):
        self.assertEqual(self.ecarts(x="if git push; then\ngit pull --rebase --autostash\n"), [])


class Planning(unittest.TestCase):
    T = datetime(2026, 12, 6, tzinfo=timezone.utc)

    def ecarts(self, age, cron="0 6 * * *", etat="active"):
        return fc.check_schedule("x.yml", cron, etat, self.T - age, self.T)

    def test_quotidien(self):
        self.assertEqual(self.ecarts(1.5 * JOUR), [])
        self.assertIn("3 jours", self.ecarts(3 * JOUR)[0])

    def test_hebdomadaire(self):
        self.assertEqual(self.ecarts(8 * JOUR, cron="0 6 * * 1"), [])
        self.assertTrue(self.ecarts(10 * JOUR, cron="0 6 * * 1"))

    def test_desactive(self):
        self.assertIn("desactive", self.ecarts(JOUR, etat="disabled_inactivity")[0])


if __name__ == "__main__":
    unittest.main()
