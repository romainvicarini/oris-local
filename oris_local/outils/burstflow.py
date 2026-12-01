"""BurstFlow en LECTURE SEULE : état des déploiements Vercel et Railway, des projets Supabase.

Aucune action (déployer, redémarrer, modifier une variable ou une base) : seulement des requêtes GET et une requête
GraphQL `query`. Les modifications restent à Claude Code et Codex. Jetons dans `.env`, jamais dans le code :
VERCEL_TOKEN (+ VERCEL_TEAM_ID si équipe), RAILWAY_API_TOKEN, SUPABASE_ACCESS_TOKEN.
"""
from __future__ import annotations

import os
from datetime import datetime

import httpx

from ..timeparse import TZ
from . import ErreurOutil, outil

RAILWAY = "https://backboard.railway.com/graphql/v2"
REQUETE_RAILWAY = ("query { projects { edges { node { name services { edges { node { name "
                   "deployments(first: 1) { edges { node { status createdAt } } } } } } } } } }")


def _jeton(nom: str) -> str:
    return os.getenv(nom, "")


def _lire(methode: str, url: str, nom_jeton: str, **kw) -> dict:
    try:
        r = httpx.request(methode, url, headers={"Authorization": f"Bearer {_jeton(nom_jeton)}"}, timeout=20, **kw)
    except httpx.HTTPError as exc:
        raise ErreurOutil("le service ne répond pas, réessaie plus tard") from exc
    if r.status_code in (401, 403):
        raise ErreurOutil(f"le jeton {nom_jeton} est refusé : à renouveler dans le .env")
    r.raise_for_status()
    return r.json()


def vercel_etat(projet: str = "") -> str:
    params = {"limit": 5, **({"app": projet} if projet else {}),
              **({"teamId": _jeton("VERCEL_TEAM_ID")} if _jeton("VERCEL_TEAM_ID") else {})}
    liste = _lire("GET", "https://api.vercel.com/v6/deployments", "VERCEL_TOKEN", params=params).get("deployments", [])
    if not liste:
        return "Aucun déploiement Vercel trouvé."
    return "\n".join(f"{d['name']} · {d.get('state') or d.get('readyState', '?')} · {d.get('target') or 'preview'} · "
                     f"{datetime.fromtimestamp(d['created'] / 1000, TZ):%d/%m %H:%M}" for d in liste)


def railway_etat() -> str:
    donnees = _lire("POST", RAILWAY, "RAILWAY_API_TOKEN", json={"query": REQUETE_RAILWAY}).get("data") or {}
    lignes = []
    for p in donnees.get("projects", {}).get("edges", []):
        for s in p["node"]["services"]["edges"]:
            dep = [e["node"] for e in s["node"]["deployments"]["edges"]]
            lignes.append(f"{p['node']['name']} / {s['node']['name']} · " + (dep[0]["status"] if dep else "aucun déploiement"))
    return "\n".join(lignes) or "Aucun service Railway trouvé."


def supabase_etat() -> str:
    projets = _lire("GET", "https://api.supabase.com/v1/projects", "SUPABASE_ACCESS_TOKEN")
    return "\n".join(f"{p['name']} · {p.get('status', '?')} · {p.get('region', '')}" for p in projets) or "Aucun projet Supabase."


outil("vercel_etat", "État des derniers déploiements Vercel de BurstFlow (lecture seule).",
      {"projet": {"type": "string", "description": "nom du projet, vide = tous"}},
      disponible=lambda: bool(_jeton("VERCEL_TOKEN")))(vercel_etat)
outil("railway_etat", "État du dernier déploiement de chaque service Railway de BurstFlow (lecture seule).",
      disponible=lambda: bool(_jeton("RAILWAY_API_TOKEN")))(railway_etat)
outil("supabase_etat", "État des projets Supabase de BurstFlow (lecture seule).",
      disponible=lambda: bool(_jeton("SUPABASE_ACCESS_TOKEN")))(supabase_etat)
