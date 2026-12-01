"""Planificateur fiable, sans LLM : rappels, rappels manqués au redémarrage, briefing quotidien.

Les rappels vivent en SQLite : ils survivent à l'arrêt de l'application ou du PC.
Au démarrage, tout rappel échu depuis plus de GRACE est marqué « manqué » et signalé une seule fois.
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta

from . import db
from .config import CFG
from .timeparse import TZ, dire_date

GRACE = timedelta(minutes=5)
PERIODE_S = 10

_notifs: list[dict] = []
_verrou = threading.Lock()
_compteur = 0


def publier(titre: str, texte: str, parler: bool = False) -> None:
    """Notification : fenêtre ORIS (sondage), toast Windows, et voix si autorisée hors heures calmes."""
    global _compteur
    with _verrou:
        _compteur += 1
        _notifs.append({"id": _compteur, "titre": titre, "texte": texte, "ts": datetime.now(TZ).isoformat()})
        del _notifs[:-50]
    try:
        from win11toast import notify
        notify(titre, texte, app_id="ORIS")
    except Exception:  # noqa: BLE001 — le toast est un bonus
        pass
    from . import telegram
    telegram.envoyer(titre, texte)   # mis en file ; sans effet tant que le pont n'est pas démarré
    from . import mode
    if parler and CFG["voix"]["parler_les_rappels"] and not heures_calmes() and not mode.discret():
        try:
            from . import voice
            voice.dire(texte)
        except Exception as e:  # noqa: BLE001
            db.journaliser("voix.erreur", type(e).__name__, ok=False)


def notifications_depuis(n: int) -> list[dict]:
    with _verrou:
        return [x for x in _notifs if x["id"] > n]


def heures_calmes(now: datetime | None = None) -> bool:
    h = (now or datetime.now(TZ)).strftime("%H:%M")
    debut, fin = CFG["silence"]["debut"], CFG["silence"]["fin"]
    return (h >= debut or h < fin) if debut > fin else (debut <= h < fin)


def rattraper_manques() -> list:
    """Au démarrage : rappels échus pendant l'arrêt."""
    manques = db.rappels_echus(datetime.now(TZ) - GRACE)
    for r in manques:
        db.marquer_rappel(r["id"], "manque")
    if manques:
        n = len(manques)
        liste = " ; ".join(f"{r['texte']} ({dire_date(datetime.fromisoformat(r['echeance']))})" for r in manques)
        publier("ORIS — rappels manqués",
                f"Pendant mon arrêt, {n} rappel{'s' if n > 1 else ''} n'{'ont' if n > 1 else 'a'} pas pu être donné{'s' if n > 1 else ''} : {liste}.")
    return manques


def _tick() -> None:
    for r in db.rappels_echus(datetime.now(TZ)):
        db.marquer_rappel(r["id"], "envoye")  # marqué avant l'annonce : jamais de double déclenchement
        publier("ORIS — rappel", f"Rappel : {r['texte']}.", parler=True)
    b = CFG["briefing"]
    now = datetime.now(TZ)
    if b["actif"] and now.strftime("%H:%M") >= b["heure"]:
        jour = now.date().isoformat()
        if not db.q("SELECT 1 FROM journal WHERE action='briefing.fait' AND detail=?", (jour,)):
            db.journaliser("briefing.fait", jour)
            from .brain import briefing
            publier("ORIS — briefing", briefing().texte, parler=True)
    from . import reveil
    reveil.verifier_automatique(now)
    reveil.question_soir(now)
    reveil.relance_soir(now)


def boucle(arret: threading.Event) -> None:
    rattraper_manques()
    db.purger_historique()
    while not arret.is_set():
        try:
            _tick()
        except Exception as e:  # noqa: BLE001 — le planificateur ne doit jamais mourir
            db.journaliser("planificateur.erreur", f"{type(e).__name__}: {e}", ok=False)
        arret.wait(PERIODE_S)


def demarrer() -> threading.Event:
    arret = threading.Event()
    def suivre_agenda():
        from . import rendezvous
        while not arret.is_set():
            for veille in (rendezvous.verifier, rendezvous.echeances, rendezvous.rappel_cours):
                try:
                    veille()
                except Exception as exc:
                    db.journaliser("veille.erreur", f"{veille.__name__}: {type(exc).__name__}", ok=False)
            arret.wait(300)
    threading.Thread(target=suivre_agenda, daemon=True, name="veille-agenda").start()
    threading.Thread(target=boucle, args=(arret,), daemon=True, name="planificateur").start()
    return arret
