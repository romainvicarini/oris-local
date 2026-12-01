"""Trouver le destinataire d'un mail, ou le demander à Romain. Lecture seule des sources ; jamais d'adresse devinée.

Ordre : réponses déjà données par Romain, annuaire de l'école (Outlook classique), Google Contacts, expéditeurs du
« Tri des mails ». Un résultat n'est retenu que s'il est unique et que le nom affiché contient le nom cherché en
mots entiers (« Lefevre » ne devient pas « Lefebvre »).
"""
from __future__ import annotations

import re
import subprocess
import sys

from .. import db, google_api, integrations, mails
from ..config import CFG
from .regles import Element, plat

ADRESSE = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_GENERIQUES = {"professeur", "prof", "profs", "club", "coach", "equipe", "ecole", "administration", "secretariat"}
_CIVILITE = re.compile(r"(?i)^(madame|monsieur|mademoiselle|mme|mlle|mr|m\.)\s+")
DELAI_QUESTION_S = 300


def nom_du_titre(titre: str) -> str:
    """« Envoyer un mail à Madame Lefebvre (absence) » -> « Lefebvre » ; vide si aucun nom exploitable."""
    t = re.sub(r"\([^)]*\)", "", re.sub(r"^[^\w]+", "", titre)).strip()
    m = re.search(r"(?i)(?:^|\s)(?:à|au|aux)\s+(.+)$", t) or re.match(r"(?i)mail\s+(.+)$", t)
    if not m:
        return ""
    nom = re.split(r"(?i)\s+(?:pour|concernant|sur|au sujet|à propos|et)\b|\s[-–—:]\s|[,:]", m.group(1))[0]
    nom = _CIVILITE.sub("", nom.strip()).strip()
    mots = plat(nom).split()
    if not mots or len(mots) > 3 or mots[0] in _GENERIQUES | {"le", "la", "les", "un", "une", "mon", "ma"}:
        return ""
    return nom


def _porte_le_nom(cherche: str, affiche: str) -> bool:
    return bool(plat(cherche)) and set(plat(cherche).split()) <= set(plat(affiche).split())


# --- sources (chacune renvoie [(nom affiché, adresse)]) -------------------------
def _memoire(nom: str) -> list[tuple[str, str]]:
    r = db.q("SELECT valeur FROM declencheur_etat WHERE nom=?", (f"contact:{plat(nom)}",))
    return [(nom, r[0]["valeur"])] if r else []


def retenir(nom: str, adresse: str) -> None:
    if plat(nom):
        db.ex("INSERT OR REPLACE INTO declencheur_etat(nom, valeur) VALUES (?,?)", (f"contact:{plat(nom)}", adresse))


def _annuaire(nom: str) -> list[tuple[str, str]]:
    if sys.platform != "win32":
        return []
    import comtypes
    import comtypes.client
    comtypes.CoInitialize()
    try:
        app = comtypes.client.CreateObject("Outlook.Application", dynamic=True)
        destinataire = app.GetNamespace("MAPI").CreateRecipient(nom)
        if not destinataire.Resolve():
            return []
        fiche = destinataire.AddressEntry.GetExchangeUser()
        return [(str(fiche.Name), str(fiche.PrimarySmtpAddress))] if fiche else []
    finally:
        comtypes.CoUninitialize()


def _google(nom: str) -> list[tuple[str, str]]:
    if not google_api.connecte():
        return []
    url = "https://people.googleapis.com/v1/people:searchContacts"
    google_api._api("GET", url, params={"query": "", "readMask": "names"})   # prépare l'index, demandé par Google
    reponse = google_api._api("GET", url, params={"query": nom, "pageSize": 10, "readMask": "names,emailAddresses"})
    return [((r["person"].get("names") or [{}])[0].get("displayName", ""), a["value"])
            for r in reponse.get("results", []) for a in r["person"].get("emailAddresses", [])]


def _tri_des_mails(nom: str) -> list[tuple[str, str]]:
    base = CFG["notion"]["tri_mails_database_id"]
    if not (base and integrations.notion_disponible()):
        return []
    lignes = integrations._notion("POST", f"databases/{base}/query", {"page_size": 100})["results"]
    expediteurs = (integrations._valeur(p["properties"].get("De") or {}) for p in lignes)
    return [(mails.nom(de), mails.adresse(de)) for de in expediteurs if mails.adresse(de)]


def chercher(nom: str, proche: bool = False) -> tuple[str, str]:
    """(adresse, nom affiché) ou ("", ""). Un proche n'est jamais cherché dans l'annuaire ni dans les mails reçus."""
    if not nom:
        return "", ""
    sources = (_memoire, _google) if proche else (_memoire, _annuaire, _google, _tri_des_mails)
    for source in sources:
        try:
            trouves = {a.lower(): affiche for affiche, a in source(nom)
                       if ADRESSE.fullmatch(a) and _porte_le_nom(nom, affiche)}
        except Exception as exc:  # noqa: BLE001 — une source en panne laisse la place à la suivante
            db.journaliser("declencheur.contacts", f"{getattr(source, '__name__', 'source')}: {type(exc).__name__}", ok=False)
            continue
        if len(trouves) == 1:
            adresse, affiche = next(iter(trouves.items()))
            return adresse, affiche
        if trouves:
            return "", ""   # plusieurs personnes : on demande, on ne choisit pas
    return "", ""


# --- demander ------------------------------------------------------------------
_FENETRE = """
import sys, tkinter as tk
from tkinter import simpledialog
racine = tk.Tk(); racine.withdraw(); racine.attributes('-topmost', True)
r = simpledialog.askstring('ORIS - destinataire', sys.argv[1], parent=racine)
sys.stdout.buffer.write((r or '').encode('utf-8'))
"""


def demander(question: str) -> str:
    """Petite fenêtre de saisie ; chaîne vide si Romain annule ou ne répond pas à temps."""
    try:
        p = subprocess.run([sys.executable, "-c", _FENETRE, question], capture_output=True, timeout=DELAI_QUESTION_S)
        return p.stdout.decode("utf-8", "replace").strip()
    except (subprocess.TimeoutExpired, OSError):
        return ""


def sans_demander(e: Element, proche: bool) -> tuple[str, str]:
    return chercher(nom_du_titre(e.titre), proche)


def ou_demander(e: Element, proche: bool) -> tuple[str, str]:
    nom = nom_du_titre(e.titre)
    adresse, affiche = chercher(nom, proche)
    if adresse:
        return adresse, affiche
    reponse = demander(f"« {e.titre} »\n\nJe n'ai pas trouvé le destinataire. Écris son adresse ou son nom exact.\n"
                       "Annuler = brouillon sans destinataire.")
    if not reponse:
        return "", ""
    if ADRESSE.fullmatch(reponse):
        adresse, affiche = reponse, ""
    else:
        adresse, affiche = chercher(reponse, proche)
    if adresse:
        retenir(nom, adresse)   # la prochaine fois, ce nom sera reconnu
    return adresse, affiche
