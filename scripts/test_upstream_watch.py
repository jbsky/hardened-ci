#!/usr/bin/env python3
"""Tests de upstream-watch.py -- la decision pure, sans reseau.

Chaque cas est un defaut vecu ou evite de peu le 2026-12-06 : varnish lisait
un depot archive et se disait a jour, puis aurait retrograde 8.0.2 en 8.0.0 ;
haproxy n'avait pas de veille."""
import importlib.util
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "upstream_watch", Path(__file__).resolve().parent / "upstream-watch.py")
uw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(uw)


class Decision(unittest.TestCase):
    def test_correctif_de_la_branche(self):
        self.assertEqual(uw.decide("3.4.6", ["3.4.6", "3.4.9", "3.4.10"]), ("3.4.10", []))

    def test_a_jour(self):
        self.assertEqual(uw.decide("3.4.9", ["3.4.6", "3.4.9"]), (None, []))

    def test_une_autre_branche_n_est_jamais_une_cible(self):
        self.assertEqual(uw.decide("8.0.2", ["8.0.2", "9.1.0", "8.1.0"]), (None, []))

    def test_ne_retrograde_jamais(self):
        cible, err = uw.decide("8.0.2", ["8.0.0"])
        self.assertIsNone(cible)
        self.assertIn("plus ancien", err[0])

    def test_branche_absente_de_l_amont(self):
        cible, err = uw.decide("8.0.2", ["9.1.0"])
        self.assertIsNone(cible)
        self.assertIn("aucune version", err[0])

    def test_source_muette(self):
        self.assertTrue(uw.decide("8.0.2", [])[1])

    def test_les_preversions_sont_ignorees(self):
        self.assertEqual(uw.decide("3.4.9", ["3.4-dev1", "3.4.9", "3.4.10-rc1"]), (None, []))


class Depot(unittest.TestCase):
    def test_archive(self):
        self.assertIn("archive", uw.repo_errors({"archived": True, "full_name": "a/b"}, "a/b")[0])

    def test_renomme(self):
        self.assertIn("a/c", uw.repo_errors({"archived": False, "full_name": "a/c"}, "a/b")[0])

    def test_vivant(self):
        self.assertEqual(uw.repo_errors({"archived": False, "full_name": "A/b"}, "a/b"), [])


class FinDeVie(unittest.TestCase):
    R = [{"name": "9.1", "isEol": False, "latest": {"name": "9.1.0"}}, {"name": "8.0", "isEol": True}]

    def test_branche_morte(self):
        err = uw.eol_errors("8.0.2", self.R, "varnish")
        self.assertIn("fin de vie", err[0])
        self.assertIn("9.1", err[0])

    def test_branche_vivante(self):
        self.assertEqual(uw.eol_errors("9.1.0", self.R, "varnish"), [])

    def test_branche_inconnue(self):
        self.assertTrue(uw.eol_errors("7.0.0", self.R, "varnish"))


class Config(unittest.TestCase):
    def test_absente(self):
        with self.assertRaises(SystemExit):
            uw.check_spec(None)

    def test_source_inconnue(self):
        with self.assertRaises(SystemExit):
            uw.check_spec({"key": "x", "eol": "x", "source": "ftp"})

    def test_github_exige_ses_champs(self):
        with self.assertRaises(SystemExit):
            uw.check_spec({"key": "x", "eol": "x", "source": "github"})


if __name__ == "__main__":
    unittest.main()
