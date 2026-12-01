"""Mode « transfert » (0 €) : ORIS rédige la demande complète, la copie dans le presse-papier et ouvre
Claude, ChatGPT (navigateur, abonnements de Romain) ou un terminal Claude Code dans le bon dossier.

Rien n'est envoyé par ORIS : c'est Romain qui colle (Ctrl+V) et valide dans l'outil ouvert.
"""
from __future__ import annotations

import os
import re
import subprocess
import urllib.parse
from dataclasses import dataclass
from datetime import datetime

from . import db
from .config import CFG
from .outils import SIMULATION, ErreurOutil
from .timeparse import JOURS, MOIS, TZ

CIBLES = {"claude": ("Claude", "https://claude.ai/new"), "chatgpt": ("ChatGPT", "https://chatgpt.com/")}
# Tout ce qui ressemble à un secret est retiré du prompt avant la copie.
_SECRET = re.compile(r"(sk-[\w-]{16,}|secret_\w{16,}|ntn_\w{16,}|gh[pousr]_\w{20,}|\b[A-Za-z0-9_\-]{40,}\b|"
                     r"(?:mot de passe|password|token|jeton|clé api)\s*[:=]\s*\S+)", re.I)
LIMITE_URL = 6000


@dataclass
class Transfert:
    cible: str
    prompt: str
    ouverture: str     # URL ou dossier ouvert
    prerempli: bool
    phrase: str


def construire(demande: str) -> str:
    """Prompt autonome : date, préférences utiles (jamais de secret), puis la demande."""
    n = datetime.now(TZ)
    utiles = [m["contenu"] for m in db.memoires() if m["categorie"] in ("instruction", "preference", "projet")][:8]
    parties = [f"Nous sommes le {JOURS[n.weekday()]} {n.day} {MOIS[n.month - 1]} {n.year}. Réponds en français."]
    if utiles:
        parties.append("Ce qu'il faut savoir sur moi :\n" + "\n".join(f"- {u}" for u in utiles))
    parties.append("Ma demande :\n" + demande.strip())
    return _SECRET.sub("[retiré]", "\n\n".join(parties))


def _copier(texte: str) -> None:
    # API Windows directe (clip.exe ajoute un caractère parasite en tête du texte Unicode).
    import ctypes
    from ctypes import wintypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    k.GlobalAlloc.restype, k.GlobalAlloc.argtypes = wintypes.HGLOBAL, [wintypes.UINT, ctypes.c_size_t]
    k.GlobalLock.restype, k.GlobalLock.argtypes = wintypes.LPVOID, [wintypes.HGLOBAL]
    k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    u.OpenClipboard.argtypes = [wintypes.HWND]
    u.SetClipboardData.restype, u.SetClipboardData.argtypes = wintypes.HANDLE, [wintypes.UINT, wintypes.HANDLE]
    donnees = texte.encode("utf-16-le") + b"\x00\x00"
    if not u.OpenClipboard(None):
        raise OSError("presse-papier occupé")
    try:
        u.EmptyClipboard()
        h = k.GlobalAlloc(0x0002, len(donnees))   # GMEM_MOVEABLE
        ctypes.memmove(k.GlobalLock(h), donnees, len(donnees))
        k.GlobalUnlock(h)
        if not u.SetClipboardData(13, h):          # CF_UNICODETEXT
            raise OSError("copie refusée par Windows")
    finally:
        u.CloseClipboard()


def _ouvrir_url(url: str) -> None:
    os.startfile(url)  # noqa: S606 — URL https construite ici


def _ouvrir_terminal(dossier: str) -> None:
    # Commande fixe ; seul le dossier varie et il vient de la liste `llm.transfert.dossiers`.
    subprocess.Popen(["cmd", "/c", "start", "Claude Code", "/d", dossier, "cmd", "/k", "claude"],  # noqa: S603, S607
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _dossier(demande: str) -> str:
    dossiers = CFG["llm"]["transfert"]["dossiers"]
    bas = demande.lower()
    nom = next((n for n in dossiers if n != "projets" and n.lower() in bas), "projets")
    chemin = dossiers.get(nom) or next(iter(dossiers.values()))
    if not os.path.isdir(chemin):
        raise ErreurOutil(f"le dossier {chemin} est introuvable")
    return chemin


def preparer(demande: str, cible: str = "") -> Transfert:
    cible = (cible or CFG["llm"]["transfert"]["cible"]).lower().replace(" ", "_")
    if cible not in (*CIBLES, "claude_code"):
        raise ErreurOutil("cible inconnue ; possibles : claude, chatgpt, claude_code")
    if not demande.strip():
        raise ErreurOutil("il me faut la demande à transférer")
    prompt = construire(demande)
    simulation = SIMULATION.get()
    if not simulation:
        _copier(prompt)
    if cible == "claude_code":
        ouverture, prerempli = _dossier(demande), False
        if not simulation:
            _ouvrir_terminal(ouverture)
        phrase = "J'ai préparé la demande et ouvert Claude Code dans le bon dossier, colle avec Ctrl+V."
    else:
        nom, base = CIBLES[cible]
        q = urllib.parse.quote(prompt)
        prerempli = len(q) <= LIMITE_URL
        ouverture = f"{base}?q={q}" if prerempli else base
        if not simulation:
            _ouvrir_url(ouverture)
        phrase = (f"J'ai préparé la demande et ouvert {nom}. Elle est déjà écrite ; sinon colle avec Ctrl+V." if prerempli
                  else f"J'ai préparé la demande et ouvert {nom}, colle avec Ctrl+V.")
    db.journaliser("transfert", f"{cible} ({len(prompt)} caractères)" + (" [simulation]" if simulation else ""))
    return Transfert(cible, prompt, ouverture, prerempli, phrase)
