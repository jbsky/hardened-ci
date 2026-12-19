#!/usr/bin/env python3
"""Tests de python-watch.py -- la decision, sans reseau."""
import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location("python_watch", Path(__file__).with_name("python-watch.py"))
pw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pw)

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
ROUE = "pyyaml-{}-cp315-cp315-musllinux_1_2_x86_64.whl"


def fichier(nom, sha, jours, yanked=False):
    quand = (NOW - timedelta(days=jours)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return {"filename": nom, "digests": {"sha256": sha * 64}, "yanked": yanked, "upload_time_iso_8601": quand}


def decider(version, shas, releases, majeures=False):
    return pw.decider("pyyaml", version, [s * 64 for s in shas], releases, NOW, majeures)


class Decision(unittest.TestCase):
    base = {"6.0.4": [fichier(ROUE.format("6.0.4"), "a", 28), fichier("pyyaml-6.0.4.tar.gz", "9", 28)]}

    def avec(self, **versions):
        return {**self.base, **{v.replace("_", "."): f for v, f in versions.items()}}

    def test_version_mure_prise_avec_le_meme_fichier(self):
        r = self.avec(**{"6_0_5": [fichier(ROUE.format("6.0.5"), "b", 15), fichier("pyyaml-6.0.5.tar.gz", "8", 15)]})
        self.assertEqual(decider("6.0.4", "a", r), (("6.0.5", ["b" * 64]), []))

    def test_version_de_trois_jours_attend_sans_alerte(self):
        r = self.avec(**{"6_0_5": [fichier(ROUE.format("6.0.5"), "b", 3)]})
        self.assertEqual(decider("6.0.4", "a", r), (None, []))

    def test_delai_a_l_instant_pres(self):
        r = self.avec(**{"6_0_5": [fichier(ROUE.format("6.0.5"), "b", 13.9)]})
        self.assertEqual(decider("6.0.4", "a", r), (None, []))

    def test_fichier_ajoute_apres_coup_repart_de_zero(self):
        r = self.avec(**{"6_0_5": [fichier("pyyaml-6.0.5.tar.gz", "8", 40), fichier(ROUE.format("6.0.5"), "b", 2)]})
        self.assertEqual(decider("6.0.4", "a", r), (None, []))

    def test_la_plus_recente_des_mures(self):
        r = self.avec(**{v: [fichier(ROUE.format(v.replace("_", ".")), s, j)]
                         for v, s, j in (("6_0_9", "b", 20), ("6_0_10", "c", 16), ("6_0_11", "d", 1))})
        self.assertEqual(decider("6.0.4", "a", r)[0], ("6.0.10", ["c" * 64]))

    def test_majeure_signalee_jamais_prise(self):
        r = self.avec(**{"7_0_0": [fichier(ROUE.format("7.0.0"), "b", 30)]})
        cible, anomalies = decider("6.0.4", "a", r)
        self.assertIsNone(cible)
        self.assertIn("7.0.0", anomalies[0])

    def test_majeure_prise_pour_un_outil_de_build(self):
        r = self.avec(**{"7_0_0": [fichier(ROUE.format("7.0.0"), "b", 30)]})
        self.assertEqual(decider("6.0.4", "a", r, majeures=True), (("7.0.0", ["b" * 64]), []))

    def test_version_calendaire_n_est_pas_une_majeure(self):
        r = {"2026.6": [fichier("tz-2026.6-py2.py3-none-any.whl", "a", 90)],
             "2027.1": [fichier("tz-2027.1-py3-none-any.whl", "b", 20)]}
        self.assertEqual(decider("2026.6", "a", r), (("2027.1", ["b" * 64]), []))

    def test_retiree_et_preversion_ignorees(self):
        r = self.avec(**{"6_0_5": [fichier(ROUE.format("6.0.5"), "b", 20, yanked=True)],
                         "6_1_0rc1": [fichier(ROUE.format("6.1.0rc1"), "c", 20)]})
        self.assertEqual(decider("6.0.4", "a", r), (None, []))

    def test_roue_absente_est_une_anomalie(self):
        r = self.avec(**{"6_0_5": [fichier("pyyaml-6.0.5.tar.gz", "8", 20)]})
        cible, anomalies = decider("6.0.4", "a", r)
        self.assertIsNone(cible)
        self.assertIn("6.0.5", anomalies[0])

    def test_epingle_inconnue_de_pypi(self):
        with self.assertRaises(ValueError):
            decider("6.0.4", "f", self.base)

    def test_epingle_retiree_de_pypi_est_signalee(self):
        r = {"6.0.4": [fichier(ROUE.format("6.0.4"), "a", 28, yanked=True)]}
        self.assertIn("retiree", decider("6.0.4", "a", r)[1][0])


class Lockfile(unittest.TestCase):
    texte = ("# commentaire garde\npyyaml==6.0.4 \\\n    --hash=sha256:" + "a" * 64 + "\n"
             "six==1.17.0 \\\n    --hash=sha256:" + "c" * 64 + " \\\n    --hash=sha256:" + "d" * 64 + "\n")

    def test_lire(self):
        self.assertEqual(pw.lire(self.texte), [("pyyaml", "6.0.4", ["a" * 64]), ("six", "1.17.0", ["c" * 64, "d" * 64])])

    def test_epingle_sans_hash_refusee(self):
        for mauvais in ("pyyaml==6.0.4\n", "pyyaml>=6\n", "pyyaml\n"):
            with self.assertRaises(ValueError):
                pw.lire(self.texte + mauvais)

    def test_remplacer_ne_touche_que_le_paquet(self):
        neuf = pw.remplacer(self.texte, "pyyaml", "6.0.5", ["b" * 64])
        self.assertEqual(neuf, self.texte.replace("6.0.4", "6.0.5").replace("a" * 64, "b" * 64))


if __name__ == "__main__":
    unittest.main()
