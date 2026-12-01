"""La boucle : lire, décider, ouvrir une seule fois, garder la trace.

En simulation (`dry_run`), rien n'est ouvert, notifié, journalisé ni marqué traité : tout est affiché.
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from .. import db, integrations
from ..config import CFG
from ..timeparse import TZ
from . import contacts, cours, ecran, ouverture, redaction_mail, sources
from .regles import Action, Element, LigneInvalide, action_pour, ne_pas_deranger, plat


def etat(nom: str, defaut: str = "") -> str:
    r = db.q("SELECT valeur FROM declencheur_etat WHERE nom=?", (nom,))
    return r[0]["valeur"] if r else defaut


def regler(nom: str, valeur: str) -> None:
    db.ex("INSERT OR REPLACE INTO declencheur_etat(nom, valeur) VALUES (?,?)", (nom, valeur))


def _brouillon_simule(e: Element, params: dict) -> dict:
    """Simulation sans appel à Claude : le texte à trous montre le contexte et la signature retenus."""
    return redaction_mail.rediger(e, params, claude=lambda *_: "")


class Agent:
    def __init__(self, dry_run: bool = False, *, ouvrir=None, notifier=None, rediger=None, agenda=None, taches=None,
                 destinataire=None, confirmer=None, afficher=print, en_fil: bool = False):
        # fenêtre « Ouvrir maintenant ? » : seulement pour l'agent réel en arrière-plan, sauf injection
        self.confirmer = confirmer or (ouverture.confirmer if en_fil and not dry_run else None)
        self.verrou_question = threading.Lock()   # une seule fenêtre à la fois
        self.dry_run = dry_run
        self.reglage = CFG["declencheur"]
        self.ouvrir = ouvrir or ouverture.ouvrir_devant
        self.verrou_ecran = threading.Lock()      # deux ouvertures à la même heure ne se disputent pas l'écran
        self.horloge = lambda: datetime.now(TZ)
        self.dormir = time.sleep
        self.verrouillee = ecran.verrouillee
        self.garder_eveille = ecran.garder_eveille
        self.notifier = notifier or ouverture.notifier
        self.rediger = rediger or (_brouillon_simule if dry_run else redaction_mail.rediger)
        self.destinataire = destinataire or (contacts.sans_demander if dry_run else contacts.ou_demander)
        self.agenda = agenda or sources.agenda
        self.taches = taches or sources.taches
        self.afficher = afficher
        self.en_fil = en_fil
        self.vus: dict[str, str] = {}   # mémoire de la simulation seulement
        self.panne = ""                 # dernière panne d'agenda déjà journalisée

    # --- trace ----------------------------------------------------------------
    def _journal(self, action: str, detail: str, ok: bool = True) -> None:
        if self.dry_run:
            self.afficher(f"[simulation] journal {action} : {detail}")
        else:
            db.journaliser(f"declencheur.{action}", detail, ok)

    def _prevenir(self, titre: str, texte: str) -> None:
        if self.dry_run:
            self.afficher(f"[simulation] NOTIFIERAIT « {titre} » : {texte}")
            return
        try:
            self.notifier(titre, texte)
        except Exception as exc:  # noqa: BLE001
            self._journal("notification", type(exc).__name__, ok=False)

    def _deja(self, cle: str, empreinte: str) -> bool:
        if self.dry_run:
            return cle in self.vus or empreinte in self.vus.values()
        return bool(db.q("SELECT 1 FROM declencheur WHERE cle=? OR empreinte=?", (cle, empreinte)))

    def _reserver(self, cle: str, empreinte: str, e: Element, statut: str) -> bool:
        """Marque AVANT d'agir : au pire une action est perdue, jamais doublée."""
        if self.dry_run:
            self.vus[cle] = empreinte
            return True
        with db._LOCK:
            cur = db._CONN.execute(
                "INSERT OR IGNORE INTO declencheur(cle, empreinte, titre, debut, statut, donnees, maj) VALUES (?,?,?,?,?,?,?)",
                (cle, empreinte, e.titre, e.debut.isoformat(), statut,
                 json.dumps(e.vers_dict(), ensure_ascii=False), db.maintenant()))
            return cur.rowcount == 1

    def _statut(self, cle: str, statut: str, detail: str = "") -> None:
        if not self.dry_run:
            db.ex("UPDATE declencheur SET statut=?, detail=?, maj=? WHERE cle=?", (statut, detail[:500], db.maintenant(), cle))

    # --- exécution --------------------------------------------------------------
    def attendre_l_heure(self, e: Element) -> str:
        """Attend l'heure pile, puis une session déverrouillée. Renvoie « pause », « perime » ou rien."""
        limite = e.debut + timedelta(minutes=self.reglage["rattrapage_minutes"])
        self.garder_eveille(True)
        try:
            while True:
                maintenant = self.horloge()
                if etat("pause") or etat("arret"):
                    return "pause"
                if maintenant > limite:
                    return "perime"
                reste = (e.debut - maintenant).total_seconds()
                if reste <= 0:
                    if not self.verrouillee():
                        return ""
                    self.garder_eveille(False)   # verrouillé à l'heure dite : le PC peut dormir
                self.dormir(min(reste, 1.0) if reste > 0 else 5.0)
        finally:
            self.garder_eveille(False)

    def _cours_maintenu(self, e: Element) -> bool:
        """Relit l'agenda juste avant d'envoyer quoi que ce soit. `e.debut` est l'heure de départ (avant le cours)."""
        prevu = e.debut + timedelta(minutes=self.reglage["cours_visio_avance_minutes"])
        try:
            actuels = self.agenda(prevu - timedelta(minutes=1), prevu + timedelta(minutes=1))
        except Exception as exc:  # noqa: BLE001 — sans confirmation, on n'envoie pas
            self._journal("agenda", f"relecture avant visio : {type(exc).__name__}", ok=False)
            return False
        return any(x.id == e.id and x.debut == prevu and x.titre == e.titre for x in actuels)

    def executer(self, cle: str, e: Element, action: Action, elements: list[Element], *, demande: bool = False) -> str:
        """Prépare puis ouvre. `demande` : rattrapage voulu par Romain, les créneaux ne s'appliquent pas."""
        try:
            o = ouverture.preparer(action, e, self.rediger, self.destinataire)
            if self.dry_run:
                voie = f" via {ouverture.voies_mail()[0]}" if o.genre == "mail" else f" : {o.cible}"
                resume = o.resume
                if self.rediger is _brouillon_simule:
                    resume = resume.replace("texte à compléter : pas de rédaction Claude",
                                            "Claude non appelé en simulation, --rediger pour l'appeler")
                self.afficher(f"[simulation] OUVRIRAIT {resume}{voie}")
                if o.genre == "mail":
                    self.afficher(f"[simulation] contexte {o.mail['contexte']}\n{o.mail['corps']}")
                return "fait"
            if not demande:   # préparé en avance : on attend l'heure, puis on revérifie pause et créneaux
                raison = ""
                if self.en_fil:
                    self._statut(cle, "attente", o.resume)
                    raison = self.attendre_l_heure(e)
                    if raison == "perime":
                        self._statut(cle, "perime")
                        self._journal("perime", e.titre)
                        return "perime"
                    raison = raison or ne_pas_deranger(self.horloge(), elements, self.reglage)
                if action.type == "cours_visio" and not raison and not self._cours_maintenu(e):
                    raison = "cours supprimé, déplacé ou agenda illisible au moment de lancer"
                    self._prevenir("ORIS — visio non lancée", f"{e.titre} : {raison}.")
                if raison or etat("pause") or etat("arret"):
                    self._statut(cle, "bloque", raison or "pause")
                    self._journal("bloque", f"{e.titre} : {raison or 'pause'}")
                    return "bloque"
                self._statut(cle, "en_cours", o.resume)
            with self.verrou_ecran:
                voie = self.ouvrir(o)
            self._journal("fait", f"{e.titre} -> {o.resume} ({voie})")
            self._statut(cle, "fait", o.resume)
            return "fait"
        except (cours.Introuvable, ouverture.Refus) as exc:
            statut = "introuvable" if isinstance(exc, cours.Introuvable) else "refuse"
            self._statut(cle, statut, str(exc))
            self._journal(statut, f"{e.titre} : {exc}", ok=False)
            self._prevenir("ORIS — rien d'ouvert", f"{e.titre} : {exc}.")
            return statut
        except Exception as exc:  # noqa: BLE001 — une action en panne n'arrête pas l'agent
            self._statut(cle, "echec", type(exc).__name__)
            self._journal("echec", f"{e.titre} : {type(exc).__name__}", ok=False)
            self._prevenir("ORIS — ouverture impossible", f"{e.titre} : {type(exc).__name__}.")
            return "echec"

    def _lancer(self, *args) -> None:
        if self.en_fil:   # Claude peut prendre une à trois minutes : la boucle continue
            threading.Thread(target=self.executer, args=args, daemon=True).start()
        else:
            self.executer(*args)

    # --- un passage ---------------------------------------------------------------
    def lire(self, now: datetime) -> list[Element] | None:
        debut = now - timedelta(minutes=self.reglage["rattrapage_minutes"] + self.reglage["preparation_minutes"])
        fin = now + timedelta(minutes=self.reglage["preparation_minutes"] + 2
                              + self.reglage["cours_visio_avance_minutes"])
        try:
            elements = list(self.agenda(debut, fin))
        except Exception as exc:  # noqa: BLE001 — sans agenda, on ne sait pas s'il faut se taire : on n'ouvre rien
            if type(exc).__name__ != self.panne:   # une ligne par panne, pas une par minute
                self.panne = type(exc).__name__
                self._journal("agenda", f"{self.panne}: {str(exc)[:150]}", ok=False)
            if not self.dry_run:
                integrations._prevenir_expiration(exc)
            return None
        if self.panne:
            self.panne = ""
            self._journal("agenda", "de nouveau lisible")
        try:
            elements += self.taches(debut, fin)
        except Exception as exc:  # noqa: BLE001
            self._journal("notion", type(exc).__name__, ok=False)
        return elements

    def passage(self, now: datetime | None = None) -> None:
        now = now or datetime.now(TZ)
        if not self.dry_run and etat("pause"):
            return
        elements = self.lire(now)
        if elements is None:
            return
        # l'agent réel prépare un peu avant et ouvre à l'heure pile ; sans attente possible, rien avant l'heure
        avance = timedelta(minutes=self.reglage["preparation_minutes"] if self.en_fil else 0)
        tolerance = timedelta(minutes=self.reglage["tolerance_minutes"])
        for e in sorted(elements, key=lambda x: (x.debut, x.source != "agenda")):
            # la visio de cours part en avance ; toutes les autres actions à l'heure pile
            en_avance = timedelta()
            try:
                prevue = action_pour(e) if e.a_moi else None
            except LigneInvalide:
                prevue = None   # signalée plus bas, à son heure
            if prevue and prevue.type == "cours_visio":
                en_avance = timedelta(minutes=self.reglage["cours_visio_avance_minutes"])
            depart = e.debut - en_avance
            if not e.a_moi or now < depart - avance:
                continue
            retard = max(now - depart, timedelta())
            # un événement déplacé à un autre jour redéclenche ; décalé dans la journée, non
            cle = f"{e.source}:{e.id}:{e.debut.date()}"
            empreinte = f"{plat(e.titre)}@{e.debut:%Y-%m-%d %H:%M}"   # tâche recopiée dans l'agenda = une seule action
            if self._deja(cle, empreinte):
                continue
            try:
                action = action_pour(e)
            except LigneInvalide as exc:
                if self._reserver(cle, empreinte, e, "refuse") and retard <= tolerance:
                    self._journal("refuse", f"{e.titre} : {exc}", ok=False)
                    self._prevenir("ORIS — rien d'ouvert", f"{e.titre} : {exc}.")
                continue
            if action is None:
                continue
            if retard > timedelta(minutes=self.reglage["rattrapage_minutes"]):
                if self._reserver(cle, empreinte, e, "perime"):
                    self._journal("perime", e.titre)
                continue
            # le cours donné protège son créneau des autres actions, pas de sa propre visio
            autour = [x for x in elements if x is not e] if action.type == "cours_visio" else elements
            if en_avance:   # attente, retard et créneaux se comptent depuis l'heure de départ
                e = replace(e, debut=depart)
            raison = ne_pas_deranger(e.debut, autour, self.reglage)
            if raison:
                if self._reserver(cle, empreinte, e, "bloque"):
                    self._journal("bloque", f"{e.titre} : {raison}")
                continue
            if retard > tolerance:
                if self._reserver(cle, empreinte, e, "manque"):
                    self._journal("manque", e.titre)
                    if self.dry_run:
                        self.afficher(f"[simulation] PROPOSERAIT (manqué) : {e.titre} à {e.debut:%H:%M}")
                continue
            if ne_pas_deranger(max(now, e.debut), autour, self.reglage):
                continue   # l'événement lui-même est libre : on réessaie dès la fin du créneau
            if self._reserver(cle, empreinte, e, "en_cours"):
                self._lancer(cle, e, action, autour)
        self.proposer(now, elements)

    def proposer(self, now: datetime, elements: list[Element]) -> None:
        """Une seule notification pour toutes les actions manquées, hors des créneaux protégés."""
        if self.dry_run or ne_pas_deranger(now, elements, self.reglage) or (self.en_fil and self.verrouillee()):
            return
        # une proposition restée sans réponse un jour est abandonnée
        db.ex("UPDATE declencheur SET statut='perime' WHERE statut='propose' AND maj < ?",
              ((datetime.now(TZ) - timedelta(days=1)).astimezone(timezone.utc).isoformat(timespec="seconds"),))
        manques =db.q("SELECT id, titre, debut FROM declencheur WHERE statut='manque' ORDER BY debut")
        if not manques:
            return
        liste = " ; ".join(f"n° {r['id']} {r['titre']} ({datetime.fromisoformat(r['debut']):%H:%M})" for r in manques)
        for r in manques:
            db.ex("UPDATE declencheur SET statut='propose', maj=? WHERE id=?", (db.maintenant(), r["id"]))
        self._journal("propose", liste)
        self._prevenir("ORIS — actions manquées", f"{liste}. Pour ouvrir : DECLENCHEUR.cmd rattraper <numéro>.")
        if self.confirmer:
            numeros = [r["id"] for r in manques]
            if self.en_fil:   # la réponse peut attendre : la boucle continue
                threading.Thread(target=self.questionner, args=(numeros,), daemon=True).start()
            else:
                self.questionner(numeros)

    def questionner(self, numeros: list[int]) -> None:
        """Une question par action manquée. Oui ouvre, Non abandonne, sans réponse elle reste proposée."""
        with self.verrou_question:
            for n in numeros:
                r = db.q("SELECT titre, debut FROM declencheur WHERE id=? AND statut='propose'", (n,))
                if not r or etat("pause") or etat("arret"):
                    continue
                reponse = self.confirmer(f"Action manquée à {datetime.fromisoformat(r[0]['debut']):%H:%M} :\n"
                                         f"{r[0]['titre']}\n\nL'ouvrir maintenant ?")
                if reponse is True:
                    self.rattraper([n])
                elif reponse is False:
                    db.ex("UPDATE declencheur SET statut='ignore', maj=? WHERE id=?", (db.maintenant(), n))
                    self._journal("ignore", r[0]["titre"])

    def rattraper(self, numeros: list[int]) -> list[str]:
        """Ouvre seulement les actions manquées que Romain désigne."""
        resultats = []
        for n in numeros:
            r = db.q("SELECT cle, donnees FROM declencheur WHERE id=? AND statut IN ('manque','propose')", (n,))
            if not r:
                resultats.append(f"n° {n} : rien à rattraper")
                continue
            e = Element.depuis_dict(json.loads(r[0]["donnees"]))
            statut = self.executer(r[0]["cle"], e, action_pour(e), [], demande=True)
            resultats.append(f"n° {n} {e.titre} : {statut}")
        return resultats

    def apercu(self, heures: int, now: datetime | None = None) -> None:
        """Ce qui serait ouvert dans les prochaines heures (simulation, aucune trace)."""
        now = now or datetime.now(TZ)
        fin = now + timedelta(hours=heures)
        elements = list(self.agenda(now, fin)) + list(self.taches(now, fin))
        vus = set()
        for e in sorted(elements, key=lambda x: (x.debut, x.source != "agenda")):
            empreinte = (plat(e.titre), e.debut)
            if not e.a_moi or e.debut < now or empreinte in vus:
                continue
            vus.add(empreinte)
            try:
                action = action_pour(e)
            except LigneInvalide as exc:
                self.afficher(f"\n{e.debut:%d/%m %H:%M} {e.titre}\n[simulation] ligne refusée : {exc}")
                continue
            if action is None:
                continue
            self.afficher(f"\n{e.debut:%d/%m %H:%M} {e.titre}")
            autour = [x for x in elements if x is not e] if action.type == "cours_visio" else elements
            raison = ne_pas_deranger(e.debut, autour, self.reglage)
            if raison:
                self.afficher(f"[simulation] bloqué : {raison}")
            else:
                self.executer("apercu", e, action, autour)
