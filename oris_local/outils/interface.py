"""Inspection ciblée du web et du bureau avec les outils Vercel."""
import os
import platform
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from . import DEMANDE, SIMULATION, ErreurOutil, outil


def _executable(nom):
    architecture = {"amd64": "x64", "arm64": "arm64"}.get(platform.machine().lower())
    appdata = os.getenv("APPDATA")
    if not appdata or not architecture:
        return None
    chemin = Path(appdata) / "npm" / "node_modules" / nom / "bin" / f"{nom}-win32-{architecture}.exe"
    return chemin if chemin.is_file() else None


def _lancer(nom, *args):
    executable = _executable(nom)
    if not executable:
        raise ErreurOutil(f"{nom} est indisponible sur ce poste.")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("AGENT_BROWSER_")}
    try:
        resultat = subprocess.run([str(executable), *args], capture_output=True, env=env,
                                  encoding="utf-8", errors="replace", timeout=18,
                                  creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as erreur:
        raise ErreurOutil(f"{nom} n’a pas répondu.") from erreur
    if resultat.returncode:
        raise ErreurOutil(f"{nom} n’a pas pu inspecter la cible.")
    return resultat.stdout[:8000]


@outil("inspecter_page", "Inspecte le contenu et les contrôles d’une URL HTTP(S) explicitement donnée par Romain "
       "dans un navigateur isolé. Réservé aux demandes sur une page précise sans intégration dédiée.",
       {"url": {"type": "string"}}, ("url",),
       disponible=lambda: bool(_executable("agent-browser")), personnel=True)
def inspecter_page(url):
    if (not isinstance(url, str) or len(url) > 2048
            or re.search(r"[\s\\]", url)
            or url not in re.findall(r"https?://[^\s<>\"']+", DEMANDE.get())):
        raise ErreurOutil("Indique l’adresse complète de la page à inspecter.")
    cible = urlsplit(url)
    if not cible.hostname or cible.username is not None or cible.password is not None:
        raise ErreurOutil("Indique une URL HTTP(S) sans identifiants.")
    if SIMULATION.get():
        return "(simulation) Inspection de la page."
    session = ("--session", f"oris-{uuid4().hex}")
    try:
        _lancer("agent-browser", *session, "open", url)
        titre = _lancer("agent-browser", *session, "get", "title").strip()
        return titre + "\n" + _lancer("agent-browser", *session, "snapshot")
    finally:
        try:
            _lancer("agent-browser", *session, "close")
        except ErreurOutil:
            pass


@outil("inspecter_fenetre", "Lit les contrôles accessibles d’une application Windows déjà ouverte et nommée "
       "par Romain. Pour les pages web, choisir inspecter_page ou l’intégration dédiée.",
       {"application": {"type": "string"}}, ("application",),
       disponible=lambda: bool(_executable("agent-desktop")), personnel=True)
def inspecter_fenetre(application):
    if (not isinstance(application, str) or not re.fullmatch(r"[\w .+()-]{2,80}", application)
            or not re.search(r"(?<!\w)" + re.escape(application) + r"(?!\w)", DEMANDE.get(), re.IGNORECASE)):
        raise ErreurOutil("Indique le nom exact de l’application Windows à inspecter.")
    if SIMULATION.get():
        return "(simulation) Inspection de la fenêtre."
    return _lancer("agent-desktop", "snapshot", "--app", application, "--compact", "--max-depth", "4")
