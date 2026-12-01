"""Écran Windows : passer une fenêtre devant, savoir si la session est verrouillée, empêcher la veille.

L'agent tourne en arrière-plan : sans ce qui suit, Windows lui refuse le premier plan et fait seulement
clignoter la barre des tâches. Ailleurs que sous Windows, tout est sans effet.
"""
from __future__ import annotations

import sys
import time

WINDOWS = sys.platform == "win32"

if WINDOWS:
    import ctypes
    from ctypes import wintypes

    _u = ctypes.WinDLL("user32", use_last_error=True)
    _k = ctypes.WinDLL("kernel32", use_last_error=True)
    _RAPPEL = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    for _nom, _args, _retour in (
            ("EnumWindows", [_RAPPEL, wintypes.LPARAM], wintypes.BOOL),
            ("IsWindowVisible", [wintypes.HWND], wintypes.BOOL),
            ("IsIconic", [wintypes.HWND], wintypes.BOOL),
            ("GetWindowTextLengthW", [wintypes.HWND], ctypes.c_int),
            ("GetWindowTextW", [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
            ("GetWindowLongW", [wintypes.HWND, ctypes.c_int], ctypes.c_long),
            ("GetWindowThreadProcessId", [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
            ("GetForegroundWindow", [], wintypes.HWND),
            ("SetForegroundWindow", [wintypes.HWND], wintypes.BOOL),
            ("BringWindowToTop", [wintypes.HWND], wintypes.BOOL),
            ("ShowWindow", [wintypes.HWND, ctypes.c_int], wintypes.BOOL),
            ("SetWindowPos", [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                              wintypes.UINT], wintypes.BOOL),
            ("SwitchToThisWindow", [wintypes.HWND, wintypes.BOOL], None),
            ("AttachThreadInput", [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL], wintypes.BOOL),
            ("OpenInputDesktop", [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
            ("SwitchDesktop", [wintypes.HANDLE], wintypes.BOOL),
            ("CloseDesktop", [wintypes.HANDLE], wintypes.BOOL)):
        getattr(_u, _nom).argtypes, getattr(_u, _nom).restype = _args, _retour
    _k.OpenProcess.argtypes, _k.OpenProcess.restype = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE
    _k.CloseHandle.argtypes = [wintypes.HANDLE]
    _k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                              ctypes.POINTER(wintypes.DWORD)]


def _programme(fenetre) -> str:
    """Nom du fichier .exe propriétaire, en minuscules."""
    pid = wintypes.DWORD()
    _u.GetWindowThreadProcessId(fenetre, ctypes.byref(pid))
    h = _k.OpenProcess(0x1000, False, pid.value)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        tampon, taille = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        if not _k.QueryFullProcessImageNameW(h, 0, tampon, ctypes.byref(taille)):
            return ""
        return tampon.value.rsplit("\\", 1)[-1].lower()
    finally:
        _k.CloseHandle(h)


def fenetres() -> list[tuple[int, str]]:
    """(fenêtre, programme) des fenêtres visibles et titrées, de la plus haute à la plus basse."""
    if not WINDOWS:
        return []
    liste: list[tuple[int, str]] = []

    @_RAPPEL
    def voir(h, _):
        outil = _u.GetWindowLongW(h, -20) & 0x80          # WS_EX_TOOLWINDOW
        if h and _u.IsWindowVisible(h) and not outil and _u.GetWindowTextLengthW(h):
            titre = ctypes.create_unicode_buffer(64)
            _u.GetWindowTextW(h, titre, 64)
            if titre.value != "Program Manager":
                liste.append((h, _programme(h)))
        return True

    _u.EnumWindows(voir, 0)
    return liste


def devant(fenetre: int) -> bool:
    """Agrandit la fenêtre et la met au premier plan. Faux si Windows a refusé le focus."""
    if _u.GetWindowLongW(fenetre, -16) & 0x00010000:       # WS_MAXIMIZEBOX : plein écran
        _u.ShowWindow(fenetre, 3)
    elif _u.IsIconic(fenetre):
        _u.ShowWindow(fenetre, 9)
    moi = _k.GetCurrentThreadId()
    autre = _u.GetWindowThreadProcessId(_u.GetForegroundWindow(), None)
    lie = bool(autre and autre != moi and _u.AttachThreadInput(moi, autre, True))
    _u.keybd_event(0x12, 0, 0, 0)                          # appui sur Alt : lève le verrou de premier plan
    try:
        _u.BringWindowToTop(fenetre)
        _u.SetForegroundWindow(fenetre)
    finally:
        _u.keybd_event(0x12, 0, 2, 0)
        if lie:
            _u.AttachThreadInput(moi, autre, False)
    for rang in (-1, -2):                                  # au-dessus de tout, puis comportement normal
        _u.SetWindowPos(fenetre, rang, 0, 0, 0, 0, 0x43)
    if _u.GetForegroundWindow() != fenetre:
        _u.SwitchToThisWindow(fenetre, True)
        time.sleep(0.3)
    return _u.GetForegroundWindow() == fenetre


# menu Démarrer, recherche, listes de la barre des tâches : rien ne passe devant tant qu'ils sont ouverts
_MENUS = ("shellexperiencehost.exe", "startmenuexperiencehost.exe", "searchhost.exe", "explorer.exe")


def _fermer_menu() -> None:
    if _programme(_u.GetForegroundWindow()) in _MENUS:
        _u.keybd_event(0x1B, 0, 0, 0)                      # Échap
        _u.keybd_event(0x1B, 0, 2, 0)
        time.sleep(0.3)


def amener(programmes: tuple[str, ...], avant: list[tuple[int, str]], delai: float = 20.0, pause: float = 1.5) -> bool:
    """Attend la fenêtre d'un des programmes (une nouvelle de préférence), la met devant et vérifie qu'elle y
    reste : certaines applications redessinent ou ouvrent leur fenêtre après le premier passage."""
    if not WINDOWS:
        return True
    connues = {h for h, _ in avant}

    def cible() -> int:
        trouvees = [h for h, exe in fenetres() if exe in programmes]
        return next((h for h in trouvees if h not in connues), trouvees[0] if trouvees else 0)

    fin = time.monotonic() + delai
    while True:
        time.sleep(pause)
        h = cible()
        if h:
            for _ in range(4):
                _fermer_menu()
                devant(h)
                time.sleep(pause)
                h = cible() or h
                if _u.GetForegroundWindow() == h:
                    return True
            return False
        if time.monotonic() >= fin:
            return False


def verrouillee() -> bool:
    """Session verrouillée : rien de ce qu'on ouvre ne serait vu."""
    if not WINDOWS:
        return False
    bureau = _u.OpenInputDesktop(0, False, 0x0100)         # DESKTOP_SWITCHDESKTOP
    if not bureau:
        return True
    try:
        return not _u.SwitchDesktop(bureau)
    finally:
        _u.CloseDesktop(bureau)


def garder_eveille(oui: bool) -> None:
    """Le temps d'attendre l'heure : le PC allumé ne s'endort pas. Ne réveille jamais un PC en veille."""
    if WINDOWS:   # propre au fil appelant : ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        _k.SetThreadExecutionState(0x80000001 if oui else 0x80000000)


def allumer() -> None:
    """Rallume un écran éteint par économie d'énergie (le PC, lui, est déjà éveillé)."""
    if WINDOWS:
        _k.SetThreadExecutionState(0x00000002)             # ES_DISPLAY_REQUIRED
        _u.mouse_event(0x0001, 0, 1, 0, 0)
        _u.mouse_event(0x0001, 0, -1, 0, 0)
