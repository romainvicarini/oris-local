"""Météo via Open-Meteo (gratuit, sans clé). Ville par défaut : config `meteo.ville`."""
from __future__ import annotations

import time

import httpx

from ..config import CFG
from . import ErreurOutil, outil

CODES = {0: "ciel dégagé", 1: "plutôt dégagé", 2: "partiellement nuageux", 3: "couvert", 45: "brouillard",
         48: "brouillard givrant", 51: "bruine légère", 53: "bruine", 55: "bruine forte", 56: "bruine verglaçante",
         57: "bruine verglaçante", 61: "pluie faible", 63: "pluie", 65: "forte pluie", 66: "pluie verglaçante",
         67: "pluie verglaçante", 71: "neige faible", 73: "neige", 75: "forte neige", 77: "neige en grains",
         80: "averses", 81: "averses", 82: "fortes averses", 85: "averses de neige", 86: "averses de neige",
         95: "orage", 96: "orage avec grêle", 99: "orage avec grêle"}
JOURS = {"aujourd'hui": 0, "aujourdhui": 0, "ce soir": 0, "demain": 1, "après-demain": 2, "apres-demain": 2}
_cache: dict[tuple, tuple[float, dict]] = {}


def _lieu(ville: str | None) -> tuple[str, float, float]:
    m = CFG["meteo"]
    if not ville or ville.strip().lower() == m["ville"].lower():
        return m["ville"], m["latitude"], m["longitude"]
    r = httpx.get("https://geocoding-api.open-meteo.com/v1/search",
                  params={"name": ville.strip(), "count": 1, "language": "fr"}, timeout=10)
    r.raise_for_status()
    res = r.json().get("results") or []
    if not res:
        raise ErreurOutil(f"je ne trouve pas la ville « {ville} »")
    return res[0]["name"], res[0]["latitude"], res[0]["longitude"]


def _donnees(lat: float, lon: float) -> dict:
    cle = (round(lat, 3), round(lon, 3))
    if cle in _cache and time.time() - _cache[cle][0] < 600:
        return _cache[cle][1]
    r = httpx.get("https://api.open-meteo.com/v1/forecast", timeout=10, params={
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 7,
        "hourly": "temperature_2m,weather_code,precipitation_probability,wind_speed_10m",
        "current": "temperature_2m,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,wind_speed_10m_max"})
    r.raise_for_status()
    _cache[cle] = (time.time(), r.json())
    return _cache[cle][1]


def villes(recherche):
    r = httpx.get("https://geocoding-api.open-meteo.com/v1/search",
                  params={"name":recherche,"count":8,"language":"fr"},timeout=10)
    r.raise_for_status()
    return [{"nom":", ".join(dict.fromkeys(v for v in (p["name"],p.get("admin1"),p.get("country")) if v)),
             "lat":p["latitude"],"lon":p["longitude"]} for p in r.json().get("results",[])]


def detail(lat=None,lon=None):
    ville,a,b = _lieu(None)
    d = _donnees(a if lat is None else lat,b if lon is None else lon)
    q,h = d["daily"],d["hourly"]
    def ligne(date,code,temp,pluie,vent,maximum=None):
        return dict(date=date,ciel=CODES.get(code,"Temps variable"),temp=temp,max=maximum,pluie=pluie,vent=vent)
    jours=[ligne(t,q["weather_code"][i],q["temperature_2m_min"][i],q["precipitation_probability_max"][i],
                 q["wind_speed_10m_max"][i],q["temperature_2m_max"][i]) for i,t in enumerate(q["time"])]
    heures=[ligne(t,h["weather_code"][i],h["temperature_2m"][i],h["precipitation_probability"][i],
                  h["wind_speed_10m"][i]) for i,t in enumerate(h["time"]) if t.startswith(q["time"][0])]
    return {"ville":ville if lat is None else "", "jours":jours,"heures":heures}


def carte() -> dict:
    nom, lat, lon = _lieu(None)
    d = _donnees(lat, lon)
    q, actuel = d["daily"], d["current"]
    return {"ville": nom, "temperature": round(actuel["temperature_2m"]),
            "ciel": CODES.get(actuel["weather_code"], "temps variable"),
            "min": round(q["temperature_2m_min"][0]), "max": round(q["temperature_2m_max"][0]),
            "pluie": q["precipitation_probability_max"][0], "vent": q["wind_speed_10m_max"][0]}


def prevision(ville: str | None = None, jour: str = "aujourd'hui") -> str:
    i = JOURS.get((jour or "aujourd'hui").strip().lower().replace("’", "'"))
    if i is None:
        raise ErreurOutil("je ne donne la météo que pour aujourd'hui, demain ou après-demain")
    nom, lat, lon = _lieu(ville)
    d = _donnees(lat, lon)
    q = d["daily"]
    ciel = CODES.get(q["weather_code"][i], "temps variable")
    quand = ["aujourd'hui", "demain", "après-demain"][i]
    txt = (f"À {nom} {quand} : {ciel}, entre {round(q['temperature_2m_min'][i])} et {round(q['temperature_2m_max'][i])} degrés")
    pluie = q["precipitation_probability_max"][i]
    if pluie is not None:
        txt += f", {round(pluie)} % de risque de pluie"
    vent = q["wind_speed_10m_max"][i]
    if vent and vent >= 30:
        txt += f", vent jusqu'à {round(vent)} kilomètres-heure"
    txt += "."
    if i == 0:
        txt += f" En ce moment il fait {round(d['current']['temperature_2m'])} degrés."
    return txt


def matin(decalage: int = 0) -> str:
    """Météo du briefing, en phrases parlées. `decalage=1` : préparée la veille pour le lendemain (sans la
    température « actuelle »), lue le matin si le Wi-Fi manque."""
    nom, lat, lon = _lieu(None)
    d = _donnees(lat, lon)
    q, i = d["daily"], decalage
    ciel = CODES.get(q["weather_code"][i], "un temps variable")
    pluie = q["precipitation_probability_max"][i] or 0
    if i == 0:
        txt = (f"Il fait actuellement {round(d['current']['temperature_2m'])} degrés à {nom}. "
               f"Au programme : {ciel}, avec un maximum de {round(q['temperature_2m_max'][i])} degrés.")
    else:
        txt = (f"À {nom}, la prévision annonçait {ciel}, entre {round(q['temperature_2m_min'][i])} "
               f"et {round(q['temperature_2m_max'][i])} degrés.")
    if pluie >= 50:
        txt += " Je vous conseille de prendre un parapluie."
    elif (q["wind_speed_10m_max"][i] or 0) >= 40:
        txt += " Le vent sera fort, couvrez-vous."
    return txt


@outil("meteo", "Prévisions météo d'une ville pour aujourd'hui, demain ou après-demain.",
       {"ville": {"type": "string", "description": "Ville ; vide = ville de Romain (Lille)"},
        "jour": {"type": "string", "enum": ["aujourd'hui", "demain", "après-demain"]}}, direct=True)
def _meteo(ville: str | None = None, jour: str = "aujourd'hui") -> str:
    return prevision(ville, jour)
