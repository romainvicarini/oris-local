"""Itinéraires sans frais : durée estimée (OSRM public d'OpenStreetMap) + ouverture dans Google Maps (simple URL).

Aucune clé, aucun compte de facturation. Les transports en commun n'ont pas d'estimation gratuite fiable :
ORIS ouvre alors Maps et le dit.
"""
from __future__ import annotations

import os
import re
import urllib.parse
from datetime import datetime

import httpx

from .. import db
from ..config import CFG
from ..timeparse import TZ
from . import SIMULATION, ErreurOutil, outil

UA = {"User-Agent": "ORIS-local/2 (assistant personnel)"}
MODES = {"voiture": ("routed-car", "driving"), "velo": ("routed-bike", "bicycling"), "vélo": ("routed-bike", "bicycling"),
         "pied": ("routed-foot", "walking"), "à pied": ("routed-foot", "walking"), "transports": (None, "transit")}


# Lieux (gare, école, magasin…) : OpenStreetMap les connaît, la Base Adresse Nationale ne connaît que des adresses
# et associe « Gare Lille Flandres » à un « square de Flandre » homonyme.
_ADRESSE = re.compile(r"^\s*\d+\s*(bis|ter)?\s*,?\s*(rue|avenue|av\.?|boulevard|bd|place|chemin|allée|impasse|quai|route)\b", re.I)


def _nominatim(lieu: str) -> tuple[float, float, str] | None:
    m = CFG["meteo"]   # centre de référence (Lille) : favorise les résultats proches, sans exclure les autres
    vb = f"{m['longitude'] - 0.6},{m['latitude'] + 0.4},{m['longitude'] + 0.6},{m['latitude'] - 0.4}"
    r = httpx.get("https://nominatim.openstreetmap.org/search", headers=UA, timeout=10, params={
        "q": lieu, "format": "json", "limit": 1, "accept-language": "fr", "countrycodes": "fr,be", "viewbox": vb})
    r.raise_for_status()
    if not r.json():
        return None
    x = r.json()[0]
    return float(x["lat"]), float(x["lon"]), x.get("name") or x["display_name"].split(",")[0]


def _ban(lieu: str) -> tuple[float, float, str] | None:
    m = CFG["meteo"]
    r = httpx.get("https://api-adresse.data.gouv.fr/search/", timeout=10,
                  params={"q": lieu, "limit": 1, "lat": m["latitude"], "lon": m["longitude"]})
    f = (r.json().get("features") or []) if r.status_code == 200 else []
    if f and f[0]["properties"].get("score", 0) > 0.5:
        lon, lat = f[0]["geometry"]["coordinates"]
        return lat, lon, f[0]["properties"]["label"]
    return None


def geocoder(lieu: str) -> tuple[float, float, str]:
    """(lat, lon, libellé). Adresse postale -> Base Adresse Nationale ; lieu ou ville -> OpenStreetMap ; l'autre en repli."""
    ordre = (_ban, _nominatim) if _ADRESSE.match(lieu) else (_nominatim, _ban)
    for source in ordre:
        try:
            res = source(lieu)
        except httpx.HTTPError:
            continue
        if res:
            return res
    raise ErreurOutil(f"je ne trouve pas « {lieu} »")


def _duree(minutes: float) -> str:
    m = round(minutes)
    return f"{m} minutes" if m < 60 else f"{m // 60} h {m % 60:02d}"


def lien_maps(depart: str, arrivee: str, mode: str) -> str:
    return "https://www.google.com/maps/dir/?" + urllib.parse.urlencode(
        {"api": 1, "origin": depart, "destination": arrivee, "travelmode": mode})


ROUTES = "https://routes.googleapis.com/directions/v2:computeRoutes"
MODES_GOOGLE = {"voiture": "DRIVE", "vélo": "BICYCLE", "velo": "BICYCLE", "pied": "WALK", "à pied": "WALK",
                "transports": "TRANSIT"}


def _appels_google() -> tuple[int, int]:
    """Appels réels à l'API Google déjà faits aujourd'hui et ce mois-ci (comptés dans le journal)."""
    jour = datetime.now(TZ).date().isoformat()
    mois = db.q("SELECT COUNT(*) AS n FROM journal WHERE action='maps.google' AND detail LIKE ?", (jour[:7] + "%",))[0]["n"]
    return db.q("SELECT COUNT(*) AS n FROM journal WHERE action='maps.google' AND detail=?", (jour,))[0]["n"], mois


def _google(depart: str, arrivee: str, mode: str) -> str | None:
    """Durée avec trafic ou transports via Google Routes ; None (repli OpenStreetMap) si coupé, plafonné ou en erreur.

    Plafond de sécurité local, en plus du quota réglé dans Google Cloud : très en dessous de l'offre gratuite mensuelle.
    """
    reglage = CFG["trajets"]["google"]
    cle = os.getenv("GOOGLE_MAPS_API_KEY", "")
    if not (reglage["actif"] and cle) or SIMULATION.get():
        return None
    par_jour, par_mois = _appels_google()
    if par_jour >= reglage["max_par_jour"] or par_mois >= reglage["max_par_mois"]:
        return None
    corps = {"origin": {"address": depart}, "destination": {"address": arrivee}, "travelMode": MODES_GOOGLE[mode],
             "languageCode": "fr", "regionCode": "FR"}
    if mode == "voiture":
        corps["routingPreference"] = "TRAFFIC_AWARE"
    db.journaliser("maps.google", datetime.now(TZ).date().isoformat())   # compté avant l'appel : jamais de dépassement
    try:
        r = httpx.post(ROUTES, json=corps, timeout=15, headers={
            "X-Goog-Api-Key": cle, "X-Goog-FieldMask": "routes.duration,routes.distanceMeters"})
        r.raise_for_status()
        route = (r.json().get("routes") or [None])[0]
        secondes, metres = int(route["duration"].rstrip("s")), int(route.get("distanceMeters", 0))
    except (httpx.HTTPError, TypeError, KeyError, ValueError):
        return None
    km = metres / 1000
    nom_mode = {"DRIVE": "en voiture", "BICYCLE": "à vélo", "WALK": "à pied", "TRANSIT": "en transports"}[MODES_GOOGLE[mode]]
    trafic = ", trafic actuel compris" if mode == "voiture" else ""
    return (f"De {depart} à {arrivee} {nom_mode} : environ {_duree(secondes / 60)}"
            + (f" pour {km:.1f} km".replace(".", ",") if km else "") + f"{trafic} (source Google Maps).")


def itineraire(arrivee: str, depart: str | None = None, mode: str = "voiture", ouvrir: bool = True) -> str:
    mode = (mode or "voiture").lower()
    if mode not in MODES:
        raise ErreurOutil("mode inconnu ; possibles : voiture, vélo, pied, transports")
    depart = depart or CFG["trajets"]["depart"]
    profil, maps = MODES[mode]
    if ouvrir and not SIMULATION.get():
        os.startfile(lien_maps(depart, arrivee, maps))  # noqa: S606 — URL https construite ici
    suite = " J'ai ouvert l'itinéraire dans Google Maps." if ouvrir else ""
    google = _google(depart, arrivee, mode)
    if google:
        return google + suite
    if profil is None:
        return f"Pour les transports entre {depart} et {arrivee}, je n'ai pas d'estimation gratuite fiable." + suite
    la, lo, nom_d = geocoder(depart)
    lb, lob, nom_a = geocoder(arrivee)
    r = httpx.get(f"https://routing.openstreetmap.de/{profil}/route/v1/driving/{lo},{la};{lob},{lb}",
                  params={"overview": "false"}, headers=UA, timeout=15)
    r.raise_for_status()
    routes = r.json().get("routes") or []
    if not routes:
        raise ErreurOutil("aucun itinéraire trouvé")
    km = routes[0]["distance"] / 1000
    nom_mode = {"voiture": "en voiture", "velo": "à vélo", "vélo": "à vélo", "pied": "à pied", "à pied": "à pied"}[mode]
    dist = f"{km:.1f}".replace(".", ",") if km < 10 else f"{km:.0f}"
    return (f"De {nom_d} à {nom_a} {nom_mode} : environ {_duree(routes[0]['duration'] / 60)} pour {dist} kilomètre"
            f"{'s' if km >= 2 else ''}, "
            f"hors circulation (source OpenStreetMap)." + suite)


outil("itineraire", "Durée estimée d'un trajet et ouverture de l'itinéraire dans Google Maps.",
      {"arrivee": {"type": "string", "description": "adresse ou lieu d'arrivée"},
       "depart": {"type": "string", "description": "vide = Lille"},
       "mode": {"type": "string", "enum": ["voiture", "vélo", "pied", "transports"]}}, ("arrivee",), direct=True)(itineraire)
