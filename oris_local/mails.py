"""Page Mails de la console : champs lisibles, message complet (Gmail), propositions d'ORIS.

Lecture seule ici. Toute écriture (statut Notion, brouillon Outlook, agenda) passe par `outils.appeler`,
donc par l'aperçu et la confirmation.
"""
from __future__ import annotations

import re
from datetime import datetime

from . import google_api, integrations
from .config import CFG
from .timeparse import TZ

LONGUEUR_MAX = 6000
_CITATION = re.compile(r"^(>|Le .{5,120}(a écrit|wrote)\s*:|On .{5,120}wrote:|-{2,}\s*(Message d'origine|Original Message)|De\s*:\s)", re.I)


def adresse(de: str) -> str:
    """« Nom (adresse@x.fr) » ou « Nom <adresse@x.fr> » -> « adresse@x.fr » ; chaîne vide si absente."""
    m = re.search(r"\(([^()\s]+@[^()\s]+)\)\s*$", de) or re.search(r"<([^<>\s]+@[^<>\s]+)>", de)
    if m:
        return m.group(1)
    return de.strip() if re.fullmatch(r"[^@\s]+@[^@\s]+", de.strip()) else ""


def nom(de: str) -> str:
    return re.split(r"\s*[(<]", de, maxsplit=1)[0].strip()


def fil_gmail(lien: str) -> str:
    """Identifiant d'API (hexadécimal) du fil Gmail, d'après un lien « …#all/thread-f:<décimal> » ; vide sinon."""
    m = re.search(r"thread-f:(\d+)", lien or "")
    return format(int(m.group(1)), "x") if m else ""


def nettoyer(texte: str) -> str:
    """Retire les citations et les anciens messages, resserre les lignes vides."""
    gardees: list[str] = []
    for ligne in texte.replace("\r\n", "\n").split("\n"):
        if _CITATION.match(ligne.strip()):
            if ligne.strip().startswith(">"):
                continue
            break   # « Le … a écrit : » ou « Message d'origine » : le reste est l'historique
        gardees.append(ligne.rstrip())
    propre = re.sub(r"\n{3,}", "\n\n", "\n".join(gardees)).strip()
    return propre[:LONGUEUR_MAX] + ("…" if len(propre) > LONGUEUR_MAX else "")


def est_perime(evenement: str, maintenant: datetime | None = None) -> bool:
    """Vrai si la date d'événement du mail est déjà passée (jour entier)."""
    if not evenement:
        return False
    jour = (maintenant or datetime.now(TZ)).date().isoformat()
    return evenement[:10] < jour


def ligne_console(fiche: dict, maintenant: datetime | None = None) -> dict:
    """Une fiche « Tri des mails » sous la forme lisible par la console."""
    de = fiche.get("De", "")
    lien = fiche.get("Lien du mail", "")
    evenement = fiche.get("Date événement", "")
    demande = (fiche.get("On te demande") or "").strip()
    resume = (fiche.get("Résumé") or "").strip()
    return {"titre": fiche.get("Mail", "(sans objet)"), "id": fiche["id"],
            "detail": demande or resume, "demande": demande, "resume": resume,
            "de": nom(de), "adresse": adresse(de), "boite": fiche.get("Boîte", ""), "type": fiche.get("Type", ""),
            "urgence": fiche.get("Urgence", ""), "proposition": (fiche.get("Ma proposition") or "").strip(),
            "evenement": evenement[:16], "perime": est_perime(evenement, maintenant),
            "gmail": bool(fil_gmail(lien)),
            "lien": lien if lien.startswith("https://") else "", "time": fiche.get("Reçu le", "")[:10]}


def fiche(page_id: str) -> dict:
    """Fiche du tableau Tri des mails (refuse toute autre page : on ne lit que cette base)."""
    page = integrations._notion("GET", f"pages/{page_id}")
    parent = (page.get("parent") or {}).get("database_id", "").replace("-", "")
    if parent != CFG["notion"]["tri_mails_database_id"].replace("-", ""):
        raise PermissionError("Cette page n'appartient pas au tri des mails.")
    return {"id": page["id"], **{n: integrations._valeur(p) for n, p in page["properties"].items()}}


def corps(page_id: str) -> dict:
    """Message complet : possible pour Gmail seulement (la boîte École n'a pas d'accès ici)."""
    f = fiche(page_id)
    lien = f.get("Lien du mail", "")
    fil = fil_gmail(lien)
    if not fil:
        raison = ("La boîte École (Outlook) n'est pas lisible depuis ORIS : ouvre le mail avec le lien."
                  if "outlook" in lien else "Le message complet n'est pas lisible depuis ORIS : ouvre le mail avec le lien.")
        return {"texte": "", "raison": raison}
    if not google_api.connecte():
        return {"texte": "", "raison": "Gmail n'est pas connecté à ORIS."}
    return {"texte": nettoyer(google_api.dernier_message(fil)["corps"]), "raison": ""}


def propositions(m: dict) -> list[dict]:
    """Actions proposées pour un mail, d'après sa nature : jamais plus de deux, la première est la principale."""
    out: list[dict] = []
    if m.get("type") == "À répondre" and m.get("adresse"):
        out.append({"id": "repondre", "libelle": "Préparer la réponse dans Outlook"})
    elif m.get("type") == "Événement" and m.get("evenement") and not m.get("perime"):
        out.append({"id": "agenda", "libelle": "Ajouter à l'agenda"})
    elif m.get("type") == "Admin / à faire":
        out.append({"id": "tache", "libelle": "Créer une tâche"})
    return out
