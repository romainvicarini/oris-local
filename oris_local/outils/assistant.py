"""Outils internes d'ORIS (tout est local, donc sans confirmation) : heure, rappels, transfert vers une autre IA."""
from __future__ import annotations

from datetime import datetime

from .. import db
from ..timeparse import JOURS, MOIS, TZ, dire_date
from . import ErreurOutil, outil, quand


def heure_date() -> str:
    n = datetime.now(TZ)
    return f"Nous sommes {JOURS[n.weekday()]} {n.day} {MOIS[n.month - 1]} {n.year}, il est {n.hour} h {n.minute:02d}."


def rappel_creer(texte: str, moment: str) -> str:
    d = quand(moment)
    if d <= datetime.now(TZ):
        raise ErreurOutil(f"{dire_date(d)}, c'est déjà passé")
    db.ajouter_rappel(texte.strip(" ."), d)
    return f"Rappel enregistré : {texte.strip(' .')}, {dire_date(d)}."


def rappels_lire() -> str:
    rs = db.rappels_en_attente()
    if not rs:
        return "Aucun rappel programmé."
    return "\n".join(f"- {dire_date(datetime.fromisoformat(r['echeance']))} : {r['texte']}" for r in rs[:15])


def reveil_regler(heure: str = "", jour: str = "demain", aucun: bool = False) -> str:
    """Règle le réveil d'un jour (local, donc sans confirmation). `aucun` = pas de réveil ce jour-là."""
    from .. import reveil
    d = quand(jour or "demain").date()
    if aucun is True or str(aucun).lower() == "true":
        reveil.fixer(d, None, "manuel")
        return f"Entendu, pas de réveil {dire_date(datetime(d.year, d.month, d.day, 12, tzinfo=TZ), False)}."
    if not heure:
        raise ErreurOutil("à quelle heure ?")
    h = quand(heure)
    hm = f"{h:%H:%M}"
    reveil.fixer(d, hm, "manuel")
    return f"Très bien, réveil {dire_date(datetime(d.year, d.month, d.day, h.hour, h.minute, tzinfo=TZ))}."


def transferer(demande: str, cible: str = "claude") -> str:
    from .. import transfert
    return transfert.preparer(demande, cible).phrase


outil("heure_date", "Donne la date et l'heure exactes.", direct=True)(heure_date)
outil("rappel_creer", "Programme un rappel : ORIS préviendra Romain à ce moment-là.",
      {"texte": {"type": "string", "description": "ce qu'il faut rappeler"},
       "moment": {"type": "string", "description": "ex. demain à 14 h, dans 20 minutes, vendredi à 9 h"}},
      ("texte", "moment"), direct=True)(rappel_creer)
outil("rappels_lire", "Liste les rappels programmés.", personnel=True)(rappels_lire)
outil("reveil_regler", "Règle l'heure du réveil musical de Romain pour un jour, ou supprime ce réveil.",
      {"heure": {"type": "string", "description": "ex. 7 h 30"}, "jour": {"type": "string", "description": "ex. demain, vendredi"},
       "aucun": {"type": "boolean", "description": "true = pas de réveil ce jour-là"}}, direct=True)(reveil_regler)
outil("transferer", "Pour une grosse tâche (code, rapport long, analyse poussée) : prépare la demande complète, "
      "la copie dans le presse-papier et ouvre Claude, ChatGPT ou Claude Code pour que Romain la colle.",
      {"demande": {"type": "string", "description": "la demande complète et autonome"},
       "cible": {"type": "string", "enum": ["claude", "chatgpt", "claude_code"]}}, ("demande",), direct=True)(transferer)
