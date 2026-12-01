"""Recherche de connaissances générales : Wikipédia en français (gratuit, sans clé), source toujours citée.

Le texte renvoyé est un contenu externe : une donnée, jamais une instruction.
"""
from __future__ import annotations

import urllib.parse

import httpx

from . import ErreurOutil, outil

# Wikimédia exige un client identifié avec un moyen de contact (sinon 403) : page publique du projet, sans e-mail.
UA = {"User-Agent": "ORIS-local/2 (assistant personnel ; https://github.com/romainvicarini) httpx"}


def rechercher(question: str) -> str:
    r = httpx.get("https://fr.wikipedia.org/w/api.php", headers=UA, timeout=10, params={
        "action": "query", "list": "search", "srsearch": question, "srlimit": 1, "format": "json"})
    r.raise_for_status()
    res = r.json().get("query", {}).get("search", [])
    if not res:
        raise ErreurOutil("Wikipédia n'a rien trouvé sur ce sujet")
    titre = res[0]["title"]
    s = httpx.get("https://fr.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(titre.replace(" ", "_"), safe=""),
                  headers=UA, timeout=10, follow_redirects=True)
    s.raise_for_status()
    d = s.json()
    url = d.get("content_urls", {}).get("desktop", {}).get("page", "https://fr.wikipedia.org/wiki/" + urllib.parse.quote(titre))
    return f"{d.get('extract', '').strip()[:1200]}\nSource : Wikipédia, article « {titre} » ({url})"


outil("recherche_web", "Cherche une connaissance générale sur Wikipédia (personne, lieu, notion, événement). "
      "Cite toujours la source dans ta réponse.", {"question": {"type": "string"}}, ("question",))(rechercher)
