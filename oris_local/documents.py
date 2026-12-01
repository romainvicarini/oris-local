"""Recherche locale dans la documentation du projet, sans modèle ni index à synchroniser."""
from __future__ import annotations

import re
import unicodedata

from .config import RACINE

MEMOIRE = RACINE.parent / "reminders-bot" / "memoire"
SOURCES = (MEMOIRE / "AI_CONTEXT.md", MEMOIRE / "TODO.md", MEMOIRE / "CHANGELOG_AI.md",
           RACINE / "SUIVI.md", RACINE / "LIVRAISON.md", RACINE / "README.md")
MOTS_VIDES = set("avec cette dans des document documents est les mes par pour pourquoi quel quelle que qui sur une".split())


def _mots(texte: str) -> set[str]:
    sans_accents = unicodedata.normalize("NFKD", texte.casefold())
    texte = "".join(c for c in sans_accents if not unicodedata.combining(c))
    return set(re.findall(r"[a-z0-9]{2,}", texte)) - MOTS_VIDES


def chercher(question: str) -> list[str]:
    mots = _mots(question)
    resultats = []
    for source in SOURCES:
        try:
            lignes = source.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, UnicodeError):
            continue
        for numero, ligne in enumerate(lignes, 1):
            score = len(mots & _mots(ligne))
            if score:
                resultats.append((score, f"{source.name}, ligne {numero} — {ligne.strip()}"))
    resultats.sort(key=lambda r: r[0], reverse=True)
    return [extrait for _, extrait in resultats[:3]]
