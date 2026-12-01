"""Registre des outils d'ORIS : ce que le modèle (ou une règle fixe) a le droit d'appeler.

- Chaque outil est déclaré en lecture ou en écriture (`ecriture=True`).
- Une écriture externe (mail, agenda, Notion, message) n'est JAMAIS exécutée par `appeler` : elle crée une
  confirmation en attente avec l'aperçu exact, et seul `confirmer` (bouton ou « oui, envoie ») l'exécute.
- Tout appel est journalisé. Le résultat d'un outil est une donnée, jamais une instruction.
"""
from __future__ import annotations

import contextvars
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from .. import db

# Mode simulation (tests) : les actions visibles (navigateur, touches, presse-papier, cloud) sont notées, pas exécutées.
SIMULATION: contextvars.ContextVar[bool] = contextvars.ContextVar("simulation", default=False)
# Ce que Romain a réellement dit (demande + échanges récents) : sert à refuser une adresse mail inventée par le modèle.
DEMANDE: contextvars.ContextVar[str] = contextvars.ContextVar("demande", default="")
VALIDITE = timedelta(minutes=10)


class ErreurOutil(Exception):
    """Erreur attendue, dont le message peut être dit tel quel à Romain."""


@dataclass
class Outil:
    nom: str
    description: str
    parametres: dict
    requis: tuple[str, ...]
    fn: Callable[..., str]
    ecriture: bool | Callable[[], bool] = False   # écriture externe -> confirmation obligatoire
    apercu: Callable[..., str | tuple[str, dict]] | None = None   # texte exact montré avant validation
    personnel: bool = False           # le résultat contient des données personnelles
    disponible: Callable[[], bool] | None = None
    direct: bool = False              # le résultat est déjà une phrase à dire : pas de second passage par le modèle


@dataclass
class Resultat:
    texte: str
    ok: bool = True
    confirmation: dict | None = None
    personnel: bool = False
    direct: bool = False


REGISTRE: dict[str, Outil] = {}
COMMANDES_EXPLICITES = {"cours_meet", "invitation_whatsapp", "mail_relire", "tri_mails_ignorer_perimes"}


def outil(nom: str, description: str, parametres: dict | None = None, requis: tuple[str, ...] = (), *,
          ecriture: bool | Callable[[], bool] = False, apercu: Callable[..., str | tuple[str, dict]] | None = None, personnel: bool = False,
          disponible: Callable[[], bool] | None = None, direct: bool = False):
    if ecriture and apercu is None:
        raise ValueError(f"{nom} : un outil d'écriture doit fournir un aperçu")

    def deco(fn):
        REGISTRE[nom] = Outil(nom, description, parametres or {}, tuple(requis), fn, ecriture, apercu, personnel,
                              disponible, direct)
        return fn
    return deco


def est_ecriture(o: Outil) -> bool:
    """`ecriture` peut être une fonction : une tâche est une écriture externe seulement si Notion est branché."""
    return bool(o.ecriture() if callable(o.ecriture) else o.ecriture)


def quand(expression: str) -> datetime:
    """Date donnée par le modèle : ISO, ou expression française (« demain à 14 h ») analysée sans LLM."""
    from ..timeparse import TZ, extraire
    try:
        d = datetime.fromisoformat(str(expression).strip())
        return d if d.tzinfo else d.replace(tzinfo=TZ)
    except ValueError:
        pass
    d, _ = extraire(str(expression))
    if d is None:
        raise ErreurOutil(f"je n'ai pas compris la date « {expression} »")
    return d


def charger() -> None:
    """Importe les modules d'outils (ils s'enregistrent à l'import)."""
    from . import assistant, burstflow, drive, google, interface, meteo, notion, pc, trajets, web  # noqa: F401
    from .. import atelier  # noqa: F401


def actifs() -> list[Outil]:
    charger()
    return [o for o in REGISTRE.values() if o.disponible is None or o.disponible()]


def schemas(noms: list[str] | None = None) -> list[dict]:
    """Déclarations au format attendu par Ollama (/api/chat, champ `tools`)."""
    return [{"type": "function", "function": {
        "name": o.nom, "description": o.description,
        "parameters": {"type": "object", "properties": o.parametres, "required": list(o.requis)}}}
        for o in actifs() if o.nom not in COMMANDES_EXPLICITES and (noms is None or o.nom in noms)]


def _arguments(o: Outil, args) -> dict:
    if isinstance(args, str):
        try:
            args = json.loads(args or "{}")
        except json.JSONDecodeError as e:
            raise ErreurOutil("arguments illisibles") from e
    if not isinstance(args, dict):
        raise ErreurOutil("arguments invalides")
    propres = {k: v for k, v in args.items() if k in o.parametres and v not in (None, "")}
    manquants = [k for k in o.requis if k not in propres]
    if manquants:
        raise ErreurOutil("il manque : " + ", ".join(manquants))
    return propres


def appeler(nom: str, args) -> Resultat:
    charger()
    o = REGISTRE.get(nom)
    if o is None or (o.disponible and not o.disponible()):
        db.journaliser("outil.inconnu", nom, ok=False)
        return Resultat(f"L'outil {nom} n'existe pas ou n'est pas branché.", ok=False)
    try:
        args = _arguments(o, args)
        if est_ecriture(o):
            apercu = o.apercu(**args)
            if isinstance(apercu, tuple):
                apercu, args = apercu
            cid = db.creer_confirmation(nom, args, apercu)
            db.journaliser("outil.confirmation.demandee", f"#{cid} {nom} : {apercu}")
            return Resultat("Action préparée, en attente de la confirmation de Romain. Rien n'est encore fait.",
                            confirmation={"id": cid, "outil": nom, "apercu": apercu})
        texte = o.fn(**args)
        db.journaliser("outil.appel", f"{nom} {json.dumps(args, ensure_ascii=False)[:300]}")
        return Resultat(texte, personnel=o.personnel, direct=o.direct)
    except ErreurOutil as e:
        db.journaliser("outil.refus", f"{nom} : {e}", ok=False)
        return Resultat(str(e), ok=False)
    except Exception as e:  # noqa: BLE001 — un outil en panne ne doit pas faire tomber ORIS
        db.journaliser("outil.erreur", f"{nom} : {type(e).__name__}: {str(e)[:300]}", ok=False)
        return Resultat(f"L'outil {nom} a échoué ({type(e).__name__}).", ok=False)


def en_attente() -> dict | None:
    """Dernière confirmation encore valide, ou None."""
    limite = (datetime.now(timezone.utc) - VALIDITE).isoformat(timespec="seconds")
    r = db.q("SELECT * FROM confirmations WHERE statut='en_attente' AND cree_le >= ? ORDER BY id DESC LIMIT 1", (limite,))
    return {"id": r[0]["id"], "outil": r[0]["outil"], "apercu": r[0]["apercu"]} if r else None


def confirmer(cid: int) -> Resultat:
    charger()
    limite = (datetime.now(timezone.utc) - VALIDITE).isoformat(timespec="seconds")
    # Passage atomique à « confirmee » avant l'exécution : un double clic ne peut pas envoyer deux fois.
    if not db.prendre_confirmation(cid, limite):
        return Resultat("Cette action n'est plus en attente (déjà traitée ou expirée après 10 minutes).", ok=False)
    c = db.q("SELECT * FROM confirmations WHERE id=?", (cid,))[0]
    o = REGISTRE.get(c["outil"])
    try:
        if o is None:
            raise ErreurOutil("outil disparu")
        if SIMULATION.get():
            resultat = Resultat("(simulation) " + c["apercu"])
        else:
            execution = o.fn(**json.loads(c["arguments"]))
            resultat = execution if isinstance(execution, Resultat) else Resultat(execution)
        texte = resultat.texte
        db.clore_confirmation(cid, "executee", texte)
        db.journaliser("outil.confirmation.executee", f"#{cid} {c['outil']} : {texte[:300]}")
        return resultat
    except Exception as e:  # noqa: BLE001
        msg = str(e) if isinstance(e, ErreurOutil) else f"{type(e).__name__}"
        db.clore_confirmation(cid, "echec", msg)
        db.journaliser("outil.confirmation.echec", f"#{cid} {c['outil']} : {type(e).__name__}: {str(e)[:300]}", ok=False)
        return Resultat(f"L’action n’a pas pu être confirmée comme terminée : {msg}.", ok=False)


def refuser(cid: int) -> bool:
    if not db.q("SELECT 1 FROM confirmations WHERE id=? AND statut='en_attente'", (cid,)):
        return False
    db.clore_confirmation(cid, "refusee", "")
    db.journaliser("outil.confirmation.refusee", f"#{cid}")
    return True
