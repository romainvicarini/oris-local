"""Lecture seule : agenda Google principal et tâches Notion datées avec une heure."""
from __future__ import annotations

from datetime import datetime, timedelta
from urllib.parse import unquote

import recurring_ical_events

from .. import google_api, integrations
from ..config import CFG
from ..timeparse import TZ
from .regles import Element


def depuis_google(ev: dict) -> Element | None:
    if ev.get("status") == "cancelled" or "dateTime" not in ev.get("start", {}):
        return None   # journée entière : pas d'heure de début
    debut, _ = google_api._dt(ev["start"])
    fin, _ = google_api._dt(ev["end"]) if "end" in ev else (debut + timedelta(hours=1), False)
    # « créé par moi » : organisateur ET créateur ; les événements tirés des mails sont écartés
    a_moi = bool(ev.get("organizer", {}).get("self") and ev.get("creator", {}).get("self")
                 and ev.get("eventType", "default") == "default")
    return Element("agenda", ev["id"], ev.get("summary", ""), debut, fin, ev.get("description", ""), a_moi)


def depuis_ics(ev) -> Element | None:
    """Événement de l'adresse secrète iCal. « À moi » : sans organisateur, ou organisé par mon compte."""
    depart = ev.get("DTSTART").dt
    if str(ev.get("STATUS", "")).upper() == "CANCELLED" or not isinstance(depart, datetime):
        return None
    d = integrations._en_dt(depart)[0]
    f = ev.get("DTEND")
    organisateur = str(ev.get("ORGANIZER", "")).casefold().removeprefix("mailto:")
    a_moi = organisateur in ("", CFG["google"]["compte_gmail"].casefold())
    return Element("agenda", str(ev.get("UID", "")).removesuffix("@google.com"), str(ev.get("SUMMARY", "")), d,
                   integrations._en_dt(f.dt)[0] if f else d + timedelta(hours=1), str(ev.get("DESCRIPTION", "")), a_moi)


def _ics_principal() -> str:
    """L'adresse iCal de l'agenda principal seulement (les autres agendas ne déclenchent rien)."""
    compte = CFG["google"]["compte_gmail"].casefold()
    return next((u for u in integrations._urls_agenda() if compte and compte in unquote(u).casefold()), "")


def agenda(debut: datetime, fin: datetime) -> list[Element]:
    """API Google (à jour immédiatement) ; consentement expiré ou panne : adresse iCal, qui n'expire pas."""
    try:
        reponse = google_api._api("GET", f"{google_api.CAL}/calendars/primary/events", params={
            "timeMin": debut.isoformat(), "timeMax": fin.isoformat(), "singleEvents": "true",
            "orderBy": "startTime", "maxResults": 250})
    except Exception:
        url = _ics_principal()
        if not url:
            raise
        calendrier = integrations._calendrier(url)
        trouves = map(depuis_ics, recurring_ical_events.of(calendrier).between(debut, fin))
        return sorted((e for e in trouves if e), key=lambda e: e.debut)
    return [e for e in map(depuis_google, reponse.get("items", [])) if e]


def depuis_notion(page: dict, schema: dict) -> Element | None:
    props = page["properties"]
    date = (props.get(schema["echeance"]) or {}).get("date")
    if not date or "T" not in date.get("start", ""):
        return None
    if integrations._valeur(props.get(schema["statut"]) or {}) in CFG["notion"]["statuts_finis"]:
        return None
    debut = datetime.fromisoformat(date["start"].replace("Z", "+00:00"))
    debut = (debut if debut.tzinfo else debut.replace(tzinfo=TZ)).astimezone(TZ)
    personnes = (props.get("Responsable") or {}).get("people", [])
    moi = CFG["declencheur"]["responsable"].casefold()
    a_moi = not personnes or any(moi in p.get("name", "").casefold() for p in personnes)
    titre = integrations._valeur(props.get(schema["titre"]) or {})
    return Element("tache", page["id"], titre, debut, debut + timedelta(minutes=30), "", a_moi)


def taches(debut: datetime, fin: datetime) -> list[Element]:
    if not (CFG["declencheur"]["taches_notion"] and integrations.notion_disponible()):
        return []
    schema = integrations._proprietes()
    if not schema["echeance"]:
        return []
    # marge d'un jour de chaque côté : le filtre Notion compare des dates, le tri fin se fait ensuite
    reponse = integrations._notion("POST", f"databases/{CFG['notion']['tasks_database_id']}/query", {"page_size": 100, "filter": {
        "and": [{"property": schema["echeance"], "date": {"on_or_after": (debut - timedelta(days=1)).date().isoformat()}},
                {"property": schema["echeance"], "date": {"on_or_before": (fin + timedelta(days=1)).date().isoformat()}}]}})
    elements = (depuis_notion(p, schema) for p in reponse["results"])
    return [e for e in elements if e and debut <= e.debut <= fin]
