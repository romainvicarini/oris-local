"""Retrouver le brouillon visé par un titre d'agenda et le sélectionner dans le nouvel Outlook.

Sélection seulement (accessibilité Windows) : aucun bouton n'est actionné, aucune touche tapée.
"""
from __future__ import annotations

import re
import time

from . import ecran
from .regles import plat

# mots d'un titre qui ne désignent aucun mail en particulier
_VIDES = set("envoyer envoi mail mails email emails e un une le la les l de du d des mes mon ma ce ces a au aux pour sur et "
             "avec madame mme monsieur mr m relire relecture brouillon brouillons prof profs professeur".split())


def groupes(texte: str) -> list[list[str]]:
    """« Envoyer les mails : anglais, match du 17/12 » -> [["anglais"], ["match"]]. Vide si rien n'est désigné."""
    resultat = []
    for morceau in re.split(r"[,;+]|\s:\s|\bet\b|\bpuis\b", texte):
        mots = [m for m in plat(morceau).split() if m not in _VIDES and not m.isdigit() and len(m) > 1]
        if mots:
            resultat.append(mots)
    return resultat


def choisir(mots: list[str], noms: list[str]) -> int | None:
    """Rang du seul brouillon qui répond le mieux, avec au moins la moitié des mots ; None sinon."""
    def points(nom: str) -> int:
        presents = plat(nom).split()
        return sum(any(p == m or (len(m) >= 4 and p.startswith(m)) for p in presents) for m in mots)

    notes = [points(n) for n in noms]
    meilleur = max(notes, default=0)
    if not mots or meilleur * 2 < len(mots) or meilleur == 0 or notes.count(meilleur) != 1:
        return None
    return notes.index(meilleur)


def existant(compte: str, nom: str) -> str:
    """Objet du brouillon déjà écrit pour ce nom (destinataire ou objet), lu dans Outlook classique. Lecture seule."""
    mots = plat(nom).split()
    if not mots:
        return ""
    try:
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        try:
            comptes = comtypes.client.CreateObject("Outlook.Application", dynamic=True).GetNamespace("MAPI").Accounts
            for i in range(1, comptes.Count + 1):
                if compte.casefold() not in comptes.Item(i).SmtpAddress.casefold():
                    continue
                elements = comptes.Item(i).DeliveryStore.GetDefaultFolder(16).Items   # 16 = Brouillons
                lus = [elements.Item(j) for j in range(1, min(elements.Count, 50) + 1)]
                noms = [f"{m.To} {m.Subject}" for m in lus]
                complets = [j for j, n in enumerate(noms) if all(mot in plat(n).split() for mot in mots)]
                return lus[complets[0]].Subject if len(complets) == 1 else ""
        finally:
            comtypes.CoUninitialize()
    except Exception:  # noqa: BLE001 — Outlook illisible : on rédige comme avant
        return ""
    return ""


def selectionner(compte: str, demandes: list[list[str]], delai: float = 30.0) -> list[bool]:
    """Ouvre les Brouillons du compte dans le nouvel Outlook et sélectionne le premier mail trouvé.

    Renvoie, pour chaque demande, si un brouillon lui correspond. LookupError si le dossier n'est pas atteint.
    """
    import comtypes
    import comtypes.client
    comtypes.CoInitialize()
    try:
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        auto = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)

        def elements(type_de_controle: int) -> list:
            fenetre = next((h for h, exe in ecran.fenetres() if exe == "olk.exe"), 0)
            if not fenetre:
                return []
            trouves = auto.ElementFromHandle(fenetre).FindAll(
                U.TreeScope_Descendants, auto.CreatePropertyCondition(U.UIA_ControlTypePropertyId, type_de_controle))
            return [trouves.GetElement(i) for i in range(trouves.Length)]

        def selection(element) -> None:
            element.GetCurrentPattern(U.UIA_SelectionItemPatternId).QueryInterface(
                U.IUIAutomationSelectionItemPattern).Select()

        fin = time.monotonic() + delai
        while True:   # l'application met quelques secondes à remplir sa fenêtre
            dossier = None
            for e in elements(U.UIA_TreeItemControlTypeId):
                parent = auto.ControlViewWalker.GetParentElement(e).CurrentName or ""
                if compte.casefold() not in parent.casefold() and compte.casefold() not in (e.CurrentName or "").casefold():
                    continue
                if re.match(r"(Brouillons|Drafts)\b", e.CurrentName or "") and compte.casefold() in parent.casefold():
                    dossier = e
                    break
                if compte.casefold() in (e.CurrentName or "").casefold():   # compte replié : on le déplie
                    pli = e.GetCurrentPattern(U.UIA_ExpandCollapsePatternId).QueryInterface(
                        U.IUIAutomationExpandCollapsePattern)
                    if pli.CurrentExpandCollapseState == 0:
                        pli.Expand()
            if dossier:
                break
            if time.monotonic() >= fin:
                raise LookupError("dossier Brouillons introuvable dans le nouvel Outlook")
            time.sleep(1)
        selection(dossier)
        if not demandes:
            return []
        time.sleep(3)
        lignes = [e for e in elements(U.UIA_ListItemControlTypeId)
                  if re.search(r"\[(Brouillon|Draft)\]", e.CurrentName or "")]
        noms = [e.CurrentName for e in lignes]
        rangs = [choisir(mots, noms) for mots in demandes]
        premier = next((r for r in rangs if r is not None), None)
        if premier is not None:
            selection(lignes[premier])
        return [r is not None for r in rangs]
    finally:
        comtypes.CoUninitialize()
