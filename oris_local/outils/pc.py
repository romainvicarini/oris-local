"""Contrôle du PC par liste blanche : applications, dossiers, sites, YouTube, touches multimédia.

Aucune commande shell : le modèle fournit un NOM, la cible vient de `config.json` (`pc.applications`,
`pc.dossiers`). Rien de destructif n'est possible depuis ce module.
"""
from __future__ import annotations

import ctypes
import os
import re
import unicodedata
import urllib.parse
from pathlib import Path

import httpx

from ..config import CFG
from . import SIMULATION, ErreurOutil, outil

TOUCHES = {"lecture_pause": 0xB3, "suivant": 0xB0, "precedent": 0xB1, "muet": 0xAD,
           "volume_moins": 0xAE, "volume_plus": 0xAF}
DIT = {"lecture_pause": "Lecture ou pause.", "suivant": "Piste suivante.", "precedent": "Piste précédente.",
       "muet": "Son coupé ou rétabli.", "volume_moins": "Volume baissé.", "volume_plus": "Volume monté."}


def _plat(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower().strip())
    return re.sub(r"[^a-z0-9 ]", "", "".join(c for c in s if unicodedata.category(c) != "Mn"))


def _touche(vk: int, fois: int = 1) -> None:
    if SIMULATION.get():
        return
    for _ in range(fois):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)


def _lancer(cible: str) -> None:
    if not SIMULATION.get():
        os.startfile(cible)  # noqa: S606 — cible issue de la liste blanche ou URL http(s) validée


def _trouver(nom: str, table: dict[str, str], quoi: str) -> tuple[str, str]:
    n = _plat(nom)
    for cle, cible in table.items():
        if _plat(cle) == n:
            return cle, cible
    for cle, cible in table.items():
        if n and (_plat(cle) in n or n in _plat(cle)):
            return cle, cible
    raise ErreurOutil(f"« {nom} » n'est pas dans ma liste : {quoi} autorisés : " + ", ".join(table))


def media(action: str) -> str:
    if action not in TOUCHES:
        raise ErreurOutil("action inconnue ; possibles : " + ", ".join(TOUCHES))
    _touche(TOUCHES[action], 3 if action.startswith("volume") else 1)
    return DIT[action]


def volume(niveau: int) -> str:
    niveau = max(0, min(100, int(niveau)))
    _touche(TOUCHES["volume_moins"], 50)          # chaque appui = 2 % : on repart de zéro
    _touche(TOUCHES["volume_plus"], niveau // 2)
    return f"Volume réglé à {niveau - niveau % 2} %."


def ouvrir_application(nom: str) -> str:
    cle, cible = _trouver(nom, CFG["pc"]["applications"], "applications")
    try:
        _lancer(cible)
    except OSError as e:
        raise ErreurOutil(f"je n'ai pas pu ouvrir {cle} (est-elle installée ?)") from e
    return f"J'ouvre {cle}."


def ouvrir_dossier(nom: str) -> str:
    cle, cible = _trouver(nom, CFG["pc"]["dossiers"], "dossiers")
    chemin = Path(os.path.expanduser(cible))
    if not chemin.is_dir():
        raise ErreurOutil(f"le dossier {cle} est introuvable")
    _lancer(str(chemin))
    return f"J'ouvre le dossier {cle}."


def _url(adresse: str) -> str:
    a = adresse.strip()
    if not re.match(r"^https?://", a, re.I):
        a = "https://" + a
    u = urllib.parse.urlsplit(a)
    if u.scheme not in ("http", "https") or not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", u.hostname or "", re.I):
        raise ErreurOutil("ce n'est pas une adresse de site valide")
    return a


def ouvrir_site(adresse: str) -> str:
    a = _url(adresse)
    _lancer(a)
    return f"J'ouvre {urllib.parse.urlsplit(a).hostname}."


def youtube(recherche: str, lancer: bool = True) -> str:
    """Ouvre la première vidéo trouvée, ou la page de résultats si elle n'est pas identifiable."""
    q = recherche.strip()
    if not q:
        raise ErreurOutil("que veux-tu regarder ?")
    resultats = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q)
    if lancer and not SIMULATION.get():
        try:
            html = httpx.get(resultats, timeout=10, headers={"Accept-Language": "fr-FR", "User-Agent": "Mozilla/5.0"}).text
            m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})"', html)
            if m:
                _lancer(f"https://www.youtube.com/watch?v={m.group(1)}")
                return f"Je lance « {q} » sur YouTube."
        except httpx.HTTPError:
            pass
    _lancer(resultats)
    return f"J'ouvre les résultats YouTube pour « {q} »."


outil("media", "Commande multimédia du PC : lecture/pause, piste suivante ou précédente, volume, couper le son.",
      {"action": {"type": "string", "enum": list(TOUCHES)}}, ("action",), direct=True)(media)
outil("volume", "Règle le volume du PC à un niveau précis.",
      {"niveau": {"type": "integer", "description": "0 à 100"}}, ("niveau",), direct=True)(volume)
outil("ouvrir_application", "Ouvre une application installée sur le PC (Spotify, Chrome, Notion, Word…).",
      {"nom": {"type": "string"}}, ("nom",), direct=True)(ouvrir_application)
outil("ouvrir_dossier", "Ouvre un dossier du PC (documents, téléchargements, bureau, images, projets…).",
      {"nom": {"type": "string"}}, ("nom",), direct=True)(ouvrir_dossier)
outil("ouvrir_site", "Ouvre un site web dans le navigateur.",
      {"adresse": {"type": "string", "description": "ex. lemonde.fr"}}, ("adresse",), direct=True)(ouvrir_site)
outil("youtube", "Cherche une vidéo ou une musique sur YouTube et la lance dans le navigateur.",
      {"recherche": {"type": "string"}}, ("recherche",), direct=True)(youtube)
