"""Pilotage du sélecteur de partage de Chrome/Edge via Windows UI Automation."""
import os
import ctypes
from ctypes import wintypes
import re
import sys
import time
from pathlib import Path

from comtypes import COMError
from comtypes.client import CreateObject, GetModule


def executable(pid):
    noyau = ctypes.windll.kernel32
    noyau.OpenProcess.restype = wintypes.HANDLE
    handle = noyau.OpenProcess(0x1000, False, pid)
    if not handle:
        return ""
    handle = wintypes.HANDLE(handle)
    try:
        taille = wintypes.DWORD(1024)
        nom = ctypes.create_unicode_buffer(taille.value)
        if noyau.QueryFullProcessImageNameW(handle, 0, nom, ctypes.byref(taille)):
            return Path(nom.value).name.casefold()
        return ""
    finally:
        noyau.CloseHandle(handle)


def partager(code, attente=90):
    if not re.fullmatch(r"[a-z]{3}-[a-z]{4}-[a-z]{3}", code):
        return False
    ui = GetModule(str(Path(os.environ["WINDIR"]) / "System32/UIAutomationCore.dll"))
    api = CreateObject(ui.CUIAutomation, interface=ui.IUIAutomation)
    racine = api.GetRootElement()

    def elements(parent, portee, condition):
        trouves = parent.FindAll(portee, condition)
        return [trouves.GetElement(i) for i in range(trouves.Length)]

    def controles(parent, type_id, nom):
        condition = api.CreatePropertyCondition(ui.UIA_ControlTypePropertyId, type_id)
        return [e for e in elements(parent, ui.TreeScope_Descendants, condition)
                if e.CurrentIsEnabled and not e.CurrentIsOffscreen and re.search(nom, e.CurrentName or "", re.I)]

    def selectionner(element):
        motif = element.GetCurrentPattern(ui.UIA_SelectionItemPatternId).QueryInterface(ui.IUIAutomationSelectionItemPattern)
        motif.Select()
        return motif

    def cliquer(element):
        element.GetCurrentPattern(ui.UIA_InvokePatternId).QueryInterface(ui.IUIAutomationInvokePattern).Invoke()

    fin = time.monotonic() + attente
    ouverte = False
    while time.monotonic() < fin:
        time.sleep(0.8)
        try:
            fenetres = elements(racine, ui.TreeScope_Children, api.CreateTrueCondition())
            reunions = [e for e in fenetres if e.CurrentClassName == "Chrome_WidgetWin_1"
                        and code in (e.CurrentName or "") and "Meet" in e.CurrentName
                        and executable(e.CurrentProcessId) in {"chrome.exe", "msedge.exe"}]
            if len(reunions) != 1:
                continue
            fen = reunions[0]
            if not ouverte:
                origine = False
                for barre in controles(fen, ui.UIA_EditControlTypeId, "adresse|address"):
                    val = barre.GetCurrentPattern(ui.UIA_ValuePatternId).QueryInterface(ui.IUIAutomationValuePattern)
                    if re.fullmatch(r"(?:https://)?meet\.google\.com/" + code + r"(?:[?#/].*)?", val.CurrentValue or ""):
                        origine = True
                        break
                if not origine:
                    continue
                boutons = controles(fen, ui.UIA_ButtonControlTypeId,
                                    r"^(Présenter maintenant|Présenter|Partager l.écran|Present now|Share screen)(\s*\(.*\))?$")
                if len(boutons) != 1:
                    continue
                cliquer(boutons[0])
                ouverte = True
            onglets = controles(fen, ui.UIA_TabItemControlTypeId, "^(Fenêtre|Window)$")
            if len(onglets) != 1 or not selectionner(onglets[0]).CurrentIsSelected:
                continue
            # Chrome présente chaque fenêtre comme un bouton (relevé le 2026-11-30), pas comme un élément de liste
            paints = controles(fen, ui.UIA_ButtonControlTypeId, r"^(Sans titre|Untitled)\s*[-–—]\s*Paint$")
            if len(paints) != 1:
                continue
            sources = [e for e in fenetres if e.CurrentName == paints[0].CurrentName]
            if len(sources) != 1 or executable(sources[0].CurrentProcessId) != "mspaint.exe":
                continue
            cliquer(paints[0])
            time.sleep(1.5)   # « Partager » n'apparaît qu'une fois une fenêtre choisie
            for son in controles(fen, ui.UIA_ButtonControlTypeId, "audio du système|system audio"):
                motif = son.GetCurrentPattern(ui.UIA_TogglePatternId)
                if motif:   # le son du PC ne part pas avec Paint
                    bascule = motif.QueryInterface(ui.IUIAutomationTogglePattern)
                    if bascule.CurrentToggleState == 1:
                        bascule.Toggle()
            boutons = controles(fen, ui.UIA_ButtonControlTypeId, "^(Partager|Share)$")
            if len(boutons) == 1:
                cliquer(boutons[0])
                return True
        except (COMError, ValueError):
            # L'arbre d'accessibilité change pendant l'entrée en réunion.
            continue
    return False


if __name__ == "__main__":
    sys.exit(0 if partager(sys.argv[1]) else 2)
