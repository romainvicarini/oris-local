"""Début d'un cours donné : réunion Meet instantanée, caméra coupée, Paint seul partagé, code envoyé sur WhatsApp.

Tout passe par Windows UI Automation, sans aucun modèle. Exception à « aucun envoi » demandée par Romain le 2026-11-30 :
le message contient seulement les lettres de la réunion, vers le seul numéro de `declencheur.cours_visio`.

Lancé à part par le déclencheur (COM isolé). Dernière ligne de sortie = résultat JSON.
    python -m oris_local.declencheur.cours_visio +33... [--essai]     (--essai : tout, sauf l'envoi)
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

CODE = re.compile(r"[a-z]{3}-[a-z]{4}-[a-z]{3}")
NUMERO = re.compile(r"\+[1-9]\d{7,14}")
_BARRE = re.compile(r"(?:https://)?meet\.google\.com/(" + CODE.pattern + r")(?:[?#/].*)?")
CAMERA_ALLUMEE = r"^(Désactiver la caméra|Turn off camera)"
CAMERA_COUPEE = r"^(Activer la caméra|Turn on camera)"
MICRO_ALLUME = r"^(Désactiver le micro|Turn off microphone)"
MICRO_COUPE = r"^(Activer le micro|Turn on microphone)"
PARTICIPER = r"^(Participer à la réunion|Participer|Rejoindre maintenant|Rejoindre|Join now|Join)$"
QUITTER = r"^(Quitter l.appel|Leave call)"
_NAVIGATEUR = {"chrome.exe", "msedge.exe"}
_WHATSAPP = {"whatsapp.exe", "whatsapp.root.exe"}


def lien_whatsapp(numero: str, texte: str) -> str:
    if not NUMERO.fullmatch(numero) or not CODE.fullmatch(texte):
        raise ValueError("numéro ou code illisible")
    return f"whatsapp://send?phone={numero[1:]}&text={texte}"


class Ecran:
    """Le peu d'UI Automation nécessaire."""

    def __init__(self):
        from comtypes import COMError
        from comtypes.client import CreateObject, GetModule

        from ..partage_paint import executable
        self.erreurs = (COMError, ValueError, OSError)
        self.programme = executable
        self.ui = GetModule(str(Path(os.environ["WINDIR"]) / "System32/UIAutomationCore.dll"))
        self.api = CreateObject(self.ui.CUIAutomation, interface=self.ui.IUIAutomation)

    def _liste(self, parent, portee, condition):
        trouves = parent.FindAll(portee, condition)
        return [trouves.GetElement(i) for i in range(trouves.Length)]

    def fenetres(self, programmes: set[str]):
        toutes = self._liste(self.api.GetRootElement(), self.ui.TreeScope_Children, self.api.CreateTrueCondition())
        voulues = []
        for f in toutes:
            try:
                if self.programme(f.CurrentProcessId) in programmes:
                    voulues.append(f)
            except self.erreurs:   # fenêtre fermée entre-temps
                continue
        return voulues

    def controles(self, parent, types: tuple[str, ...], nom: str = ""):
        # WhatsApp (WinUI) liste le même élément des dizaines de fois : un seul exemplaire par identifiant
        trouves = {}
        for genre in types:
            condition = self.api.CreatePropertyCondition(
                self.ui.UIA_ControlTypePropertyId, getattr(self.ui, f"UIA_{genre}ControlTypeId"))
            for e in self._liste(parent, self.ui.TreeScope_Descendants, condition):
                if e.CurrentIsEnabled and re.search(nom, e.CurrentName or "", re.I):
                    trouves[tuple(e.GetRuntimeId())] = e
        return list(trouves.values())

    def _motif(self, element, nom: str):
        return element.GetCurrentPattern(getattr(self.ui, f"UIA_{nom}PatternId"))

    def cliquer(self, element) -> None:
        """Invoke, ou Toggle pour les boutons à deux états (caméra et micro de Meet)."""
        motif = self._motif(element, "Invoke")
        if motif:
            motif.QueryInterface(self.ui.IUIAutomationInvokePattern).Invoke()
        else:
            self._motif(element, "Toggle").QueryInterface(self.ui.IUIAutomationTogglePattern).Toggle()

    def valeur(self, element) -> str:
        motif = self._motif(element, "Value")
        if motif:
            return motif.QueryInterface(self.ui.IUIAutomationValuePattern).CurrentValue or ""
        motif = self._motif(element, "Text")
        if motif:
            return motif.QueryInterface(self.ui.IUIAutomationTextPattern).DocumentRange.GetText(500) or ""
        return ""


def _attendre(essai, delai: float, erreurs: tuple, pause: float = 0.8):
    """Premier résultat non vide de `essai` avant l'échéance, sinon None."""
    fin = time.monotonic() + delai
    while True:
        try:
            r = essai()
            if r:
                return r
        except erreurs:   # l'arbre d'accessibilité change pendant le chargement
            pass
        if time.monotonic() >= fin:
            return None
        time.sleep(pause)


def ouvrir_reunion(ecran: Ecran) -> tuple[str, object]:
    """Nouvelle réunion instantanée dans une fenêtre Chrome à part. Renvoie (code, fenêtre)."""
    from ..atelier import chrome
    exe = chrome()
    if not exe:
        raise RuntimeError("Chrome introuvable")
    # une réunion déjà ouverte n'est jamais reprise
    connus = {f.CurrentNativeWindowHandle for f in ecran.fenetres(_NAVIGATEUR)}
    subprocess.Popen([str(exe), "--new-window", "https://meet.google.com/new"])

    def chercher():
        for f in ecran.fenetres(_NAVIGATEUR):
            if f.CurrentNativeWindowHandle in connus:
                continue
            for barre in ecran.controles(f, ("Edit",), "adresse|address"):
                m = _BARRE.fullmatch(ecran.valeur(barre))
                if m:
                    return m.group(1), f
        return None

    trouve = _attendre(chercher, 60, ecran.erreurs)
    if not trouve:
        raise RuntimeError("Meet n'a pas créé de réunion (Google connecté dans Chrome ?)")
    return trouve


def regler_et_rejoindre(ecran: Ecran, fenetre) -> dict:
    """Caméra coupée, micro allumé, puis entrée dans la réunion. Les états sont relus, jamais supposés."""
    from . import ecran as bureau
    poignee = fenetre.CurrentNativeWindowHandle
    bureau.devant(poignee)   # une fenêtre Chrome masquée ne met plus à jour ses boutons

    def boutons(nom):
        return ecran.controles(ecran.api.ElementFromHandle(poignee), ("Button", "CheckBox"), nom)

    def appliquer():
        for nom in (CAMERA_ALLUMEE, MICRO_COUPE):
            trouves = boutons(nom)
            if trouves:
                ecran.cliquer(trouves[0])
                time.sleep(1.0)
        return True

    if _attendre(lambda: boutons(CAMERA_ALLUMEE) + boutons(CAMERA_COUPEE), 40, ecran.erreurs):
        _attendre(appliquer, 5, ecran.erreurs)
    dedans = _attendre(lambda: boutons(QUITTER), 3, ecran.erreurs)
    if not dedans:
        entrer = _attendre(lambda: boutons(PARTICIPER), 15, ecran.erreurs)
        if entrer:
            try:
                ecran.cliquer(entrer[0])
            except ecran.erreurs:
                pass
        dedans = _attendre(lambda: boutons(QUITTER), 30, ecran.erreurs)
    _attendre(appliquer, 5, ecran.erreurs)   # Meet peut rallumer en entrant

    def present(nom):
        return bool(_attendre(lambda: boutons(nom), 3, ecran.erreurs))

    return {"dans_la_reunion": bool(dedans), "camera_coupee": present(CAMERA_COUPEE),
            "micro_allume": present(MICRO_ALLUME)}


def paint_ouvert() -> bool:
    trouver = ctypes.windll.user32.FindWindowW
    return bool(trouver(None, "Sans titre - Paint") or trouver(None, "Untitled - Paint"))


def partager_paint(code: str) -> bool:
    from ..partage_paint import partager
    if not paint_ouvert():
        subprocess.Popen(["mspaint.exe"])
        if not _attendre(paint_ouvert, 20, (OSError,)):
            return False
    return partager(code, attente=45)


def restes_de_codes(texte: str, code: str) -> bool:
    """Vrai si le champ ne contient que des codes de réunion collés, dont le nouveau à la fin."""
    t = texte.strip()
    return t != code and t.endswith(code) and bool(re.fullmatch(rf"(?:{CODE.pattern}\s*)+", t))


def _vider_anciens_codes(ecran: Ecran, code: str) -> bool:
    """WhatsApp colle le nouveau texte après un brouillon resté là. On n'efface que des codes, jamais autre chose."""
    from . import ecran as bureau
    for f in ecran.fenetres(_WHATSAPP):
        for e in ecran.controles(f, ("Edit",), "message"):
            if not restes_de_codes(ecran.valeur(e), code):
                continue
            bureau.devant(f.CurrentNativeWindowHandle)   # lancé en arrière-plan, WhatsApp ne passe pas devant seul
            e.SetFocus()
            time.sleep(0.8)
            # la fenêtre active devient la vue web interne de WhatsApp : c'est le champ lui-même qui fait foi
            if not e.CurrentHasKeyboardFocus:
                return False   # les touches iraient ailleurs
            u = ctypes.windll.user32
            for touches in (((0x11, 0), (0x41, 0), (0x41, 2), (0x11, 2)), ((0x2E, 0), (0x2E, 2))):   # Ctrl+A, Suppr
                for touche, bas in touches:
                    u.keybd_event(touche, 0, bas, 0)
                time.sleep(0.5)   # sans cette pause, la suppression passe avant la sélection
            time.sleep(0.5)
            return not ecran.valeur(e).strip().endswith(code)
    return False


def envoyer_code(ecran: Ecran, numero: str, code: str, *, essai: bool) -> bool:
    """Ouvre la conversation du numéro avec le code prérempli ; envoie seulement si le champ contient le code seul."""
    os.startfile(lien_whatsapp(numero, code))  # noqa: S606 — lien construit ici, numéro et code vérifiés

    def champ():
        for f in ecran.fenetres(_WHATSAPP):
            for e in ecran.controles(f, ("Edit",)):
                if ecran.valeur(e).strip() == code:
                    return f, e
        return None

    trouve = _attendre(champ, 15, ecran.erreurs, pause=1.0)
    if not trouve and _vider_anciens_codes(ecran, code):
        os.startfile(lien_whatsapp(numero, code))  # noqa: S606
        trouve = _attendre(champ, 20, ecran.erreurs, pause=1.0)
    if not trouve:
        return False
    if essai:
        return True
    fenetre, zone = trouve
    bouton = _attendre(lambda: ecran.controles(fenetre, ("Button",), r"^(Envoyer|Send)$"), 10, ecran.erreurs)
    if not bouton or len(bouton) != 1 or ecran.valeur(zone).strip() != code:
        return False
    ecran.cliquer(bouton[0])   # une seule fois : jamais de second essai d'envoi
    return bool(_attendre(lambda: ecran.valeur(zone).strip() != code, 10, ecran.erreurs))


def derouler(numero: str, *, essai: bool = False) -> dict:
    """Chaque étape est tentée même si la précédente a échoué ; sans code de réunion, rien n'est envoyé."""
    from .. import transfert
    from . import ecran as bureau
    resultat: dict = {"code": "", "problemes": [], "envoye": False}
    if not NUMERO.fullmatch(numero):
        resultat["problemes"].append("numéro WhatsApp illisible dans la configuration")
        return resultat
    ecran = Ecran()
    try:
        code, fenetre = ouvrir_reunion(ecran)
    except Exception as exc:  # noqa: BLE001
        resultat["problemes"].append(str(exc)[:150])
        return resultat
    resultat["code"] = code

    def tenter(nom, action):
        try:
            return action()
        except Exception as exc:  # noqa: BLE001 — une étape ratée n'empêche pas les suivantes
            resultat["problemes"].append(f"{nom} : {type(exc).__name__}")
            return None

    tenter("presse-papier", lambda: transfert._copier(code))
    tenter("premier plan", lambda: bureau.devant(fenetre.CurrentNativeWindowHandle))
    etats = tenter("réunion", lambda: regler_et_rejoindre(ecran, fenetre)) or {}
    resultat["paint"] = bool(tenter("Paint", lambda: partager_paint(code)))
    if not (etats.get("dans_la_reunion") and etats.get("camera_coupee") and etats.get("micro_allume")):
        # Meet lent au chargement : on revient une fois sur la réunion, caméra d'abord
        etats = tenter("réunion", lambda: regler_et_rejoindre(ecran, fenetre)) or etats
        if not resultat["paint"]:
            resultat["paint"] = bool(tenter("Paint", lambda: partager_paint(code)))
    resultat.update(etats)
    if not etats.get("dans_la_reunion"):
        resultat["problemes"].append("entre dans la réunion (Participer)")
    if not etats.get("camera_coupee"):
        resultat["problemes"].append("vérifie que la caméra est coupée")
    if not etats.get("micro_allume"):
        resultat["problemes"].append("vérifie que le micro est allumé")
    if not resultat["paint"]:
        resultat["problemes"].append("partage Paint à la main (Présenter → Fenêtre → Paint)")
    ok = tenter("WhatsApp", lambda: envoyer_code(ecran, numero, code, essai=essai))
    resultat["pret"] = bool(ok)
    resultat["envoye"] = bool(ok) and not essai
    if not ok:
        resultat["problemes"].append(f"code {code} NON envoyé : envoie-le à la main")
    # WhatsApp est passé devant : Paint revient pour dessiner
    paint = ctypes.windll.user32.FindWindowW(None, "Sans titre - Paint") \
        or ctypes.windll.user32.FindWindowW(None, "Untitled - Paint")
    if resultat["paint"] and paint:
        tenter("Paint devant", lambda: bureau.devant(paint))
    return resultat


def main() -> int:
    import comtypes
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    comtypes.CoInitialize()
    r = derouler(sys.argv[1], essai="--essai" in sys.argv[2:])
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r["code"] and not r["problemes"] else 1


if __name__ == "__main__":
    sys.exit(main())
