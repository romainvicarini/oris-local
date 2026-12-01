"""Contrats de sécurité hors ligne. Lancer dans un processus neuf avec python -B."""
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

if __name__ != "__main__":
    raise unittest.SkipTest("Ce script doit être lancé dans un processus neuf")
from codex_hors_ligne import isoler

isoler()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from oris_local import agent, db, outils, telegram as tg
from oris_local.declencheur import ouverture, sources
from oris_local.declencheur.agent import Agent
from oris_local.declencheur.regles import Element
from oris_local.outils import pc
from oris_local.timeparse import TZ


class Contrats(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, {"TELEGRAM_CHAT_ID": "42"}).start()
        self.transport = patch.object(tg, "_appel").start()
        self.execution = Mock(return_value="Terminé")
        lecture = outils.Outil("lecture", "", {}, (), lambda: "Note de réunion")
        ecriture = outils.Outil("fiche", "", {"libelle": {}}, ("libelle",), self.execution,
                                ecriture=True, apercu=lambda libelle: libelle)
        patch.dict(outils.REGISTRE, {"lecture": lecture, "fiche": ecriture}, clear=True).start()
        patch.object(outils, "charger").start()

    def demander(self, libelle):
        return outils.appeler("fiche", {"libelle": libelle}).confirmation

    def bouton(self, donnee, message=10):
        tg.traiter({"callback_query": {"id": "test", "data": donnee, "from": {"id": 42},
                                       "message": {"chat": {"id": 42, "type": "private"}, "message_id": message}}})

    def afficher(self, conf, message):
        self.transport.return_value = {"message_id": message}
        tg._demander_confirmation(conf)
        return [b["callback_data"] for b in self.transport.call_args.args[1]["reply_markup"]["inline_keyboard"][0]]

    def test_remplacement_et_double_validation(self):
        ancien, _ = self.afficher(self.demander("ancienne fiche"), 9)
        active, _ = self.afficher(self.demander("nouvelle fiche"), 10)
        self.bouton(ancien, message=9)
        self.execution.assert_not_called()
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(self.bouton, [active] * 2))
        self.execution.assert_called_once_with(libelle="nouvelle fiche")

    def test_annulation_puis_confirmation(self):
        confirmer, annuler = self.afficher(self.demander("annulée"), 10)
        self.bouton(annuler)
        self.bouton(confirmer)
        self.execution.assert_not_called()

    def test_validite_expiree(self):
        conf = self.demander("ancienne")
        confirmer, _ = self.afficher(conf, 10)
        db.ex("UPDATE confirmations SET cree_le=? WHERE id=?", ("2000-01-01", conf["id"]))
        self.bouton(confirmer)
        self.execution.assert_not_called()

    def test_journal_garde_les_metadonnees(self):
        marqueur = "texte-prive-de-fixture"
        self.demander(marqueur)
        details = db.q("SELECT detail FROM journal WHERE action='outil.confirmation.demandee' ORDER BY id DESC LIMIT 1")
        self.assertNotIn(marqueur, details[0]["detail"])

    def test_boutons_scelles_au_message_affiche(self):
        conf = self.demander("fiche")
        self.transport.return_value = {"message_id": 11}
        tg._demander_confirmation(conf)
        bouton = self.transport.call_args.args[1]["reply_markup"]["inline_keyboard"][0][0]
        self.bouton(bouton["callback_data"], message=10)
        self.execution.assert_not_called()

    def test_contrat_identifiant_prive(self):
        for valeur in ("", "inconnu", "0", "-100", "--10"):
            with self.subTest(valeur=valeur), patch.dict(os.environ, {"TELEGRAM_CHAT_ID": valeur}):
                self.assertIsNone(tg._chat())

    def test_apercu_multimessage(self):
        contenu = "a" * 3950 + "\n\n    texte indenté" + "b" * 200
        tg._demander_confirmation(self.demander(contenu))
        parties = [c.args[1] for c in self.transport.call_args_list]
        self.assertTrue(all("reply_markup" not in p for p in parties[:-1]))
        self.assertIn("reply_markup", parties[-1])
        self.assertTrue("".join(p["text"] for p in parties) == "À confirmer :\n" + contenu)

    def test_roles_et_confirmation(self):
        def reponse(nom, arguments):
            return {"message": {"tool_calls": [{"function": {"name": nom, "arguments": arguments}}]}}

        for source in ("mails_lire", "agenda_lire", "recherche_web", "daily_hq_lire"):
            with self.subTest(source=source), patch.dict(outils.REGISTRE, {source: outils.REGISTRE["lecture"]}):
                def modele(messages, **kwargs):
                    if messages[-1]["role"] == "user":
                        return reponse(source, {})
                    self.assertEqual(messages[-1]["role"], "tool")
                    self.assertIn("Note de réunion", messages[-1]["content"])
                    return reponse("fiche", {"libelle": "fiche de test"})
                with patch.object(agent.llm, "discuter", side_effect=modele):
                    sortie = agent.executer("Lis le document")
                self.assertEqual(sortie.confirmation["apercu"], "fiche de test")
                self.execution.assert_not_called()

    def test_pc_et_declencheur(self):
        with patch.dict(pc.CFG["pc"], {"applications": {"Calculatrice": "app-de-test"}}):
            with patch.object(pc, "_lancer") as lancer:
                pc.ouvrir_application("Calculatrice")
                lancer.assert_called_once_with("app-de-test")
                for valeur in ("../inconnu", "x & y", "x|y"):
                    with self.assertRaises(outils.ErreurOutil):
                        pc.ouvrir_application(valeur)
                    with self.assertRaises(ouverture.Refus):
                        ouverture.application_permise(valeur)
                self.assertEqual(lancer.call_count, 1)

    def test_relecture_proprietaire(self):
        maintenant = datetime.now(TZ)
        cours = Element("agenda", "exemple", "Cours", maintenant, maintenant, a_moi=False)
        instance = Agent(dry_run=True, agenda=lambda *_: [cours])
        avance = timedelta(minutes=instance.reglage["cours_visio_avance_minutes"])
        depart = Element("agenda", cours.id, cours.titre, maintenant - avance, maintenant, a_moi=True)
        self.assertFalse(instance._cours_maintenu(depart))

    def test_ics_sans_attestation(self):
        evenement = {"DTSTART": Mock(dt=datetime.now(TZ)), "UID": "fixture", "SUMMARY": "Lecture"}
        self.assertFalse(sources.depuis_ics(evenement).a_moi)


unittest.main(verbosity=2)
