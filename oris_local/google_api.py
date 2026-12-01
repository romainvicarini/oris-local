"""Google Agenda et Gmail via OAuth « application de bureau » (sans bibliothèque Google : httpx seul).

- Client : `google_credentials.json` à la racine d'oris-local (jamais versionné, jamais affiché).
- Jeton : `data/google_token.json` (dossier `data/` ignoré).
- Portées minimales : lecture/écriture des ÉVÉNEMENTS d'agenda, liste des agendas, lecture de Gmail, brouillons
  et envoi. Pas de `gmail.modify` : ORIS ne PEUT PAS supprimer, archiver ni étiqueter un mail.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx

from .config import CFG, DATA, RACINE
from .timeparse import TZ

CLIENT = RACINE / "google_credentials.json"
JETON = DATA / "google_token.json"
PORTEES = [
    "https://www.googleapis.com/auth/meetings.space.created",
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/drive.readonly",      # chercher et lire Drive, Docs, Sheets
    "https://www.googleapis.com/auth/documents",           # créer un Doc (après confirmation)
    "https://www.googleapis.com/auth/contacts.readonly",   # retrouver adresses et numéros
]
CAL = "https://www.googleapis.com/calendar/v3"
GM = "https://gmail.googleapis.com/gmail/v1/users/me"
_verrou = threading.Lock()


class ErreurGoogle(RuntimeError):
    pass


def connecte() -> bool:
    return CLIENT.exists() and JETON.exists()


def _client() -> dict:
    return json.loads(CLIENT.read_text(encoding="utf-8"))["installed"]


def _sauver(rep: dict, ancien: dict | None = None) -> dict:
    j = {"access_token": rep["access_token"], "expire": time.time() + int(rep.get("expires_in", 3600)),
         "refresh_token": rep.get("refresh_token") or (ancien or {}).get("refresh_token", ""),
         "scope": rep.get("scope", (ancien or {}).get("scope", "")),
         "obtenu_le": (ancien or {}).get("obtenu_le") or datetime.now(TZ).isoformat(timespec="seconds")}
    JETON.write_text(json.dumps(j), encoding="utf-8")
    return j


def _acces() -> str:
    with _verrou:
        if not connecte():
            raise ErreurGoogle("Google n'est pas connecté : lance CONNECTER-GOOGLE.cmd.")
        j = json.loads(JETON.read_text(encoding="utf-8"))
        if j["expire"] - 60 > time.time():
            return j["access_token"]
        c = _client()
        r = httpx.post(c["token_uri"], timeout=15, data={
            "client_id": c["client_id"], "client_secret": c["client_secret"],
            "refresh_token": j["refresh_token"], "grant_type": "refresh_token"})
        if r.status_code in (400, 401):
            # Application en mode « Test » : le jeton de rafraîchissement expire au bout de 7 jours.
            raise ErreurGoogle("Le consentement Google a expiré ou a été retiré : relance CONNECTER-GOOGLE.cmd.")
        r.raise_for_status()
        return _sauver(r.json(), j)["access_token"]


def _api(methode: str, url: str, **kw) -> dict:
    r = httpx.request(methode, url, headers={"Authorization": f"Bearer {_acces()}"}, timeout=20, **kw)
    if r.status_code == 403:
        try:
            raison = r.json()["error"]["message"][:200]
        except Exception:  # noqa: BLE001
            raison = "accès refusé"
        raise ErreurGoogle(f"Google refuse la demande : {raison}")
    r.raise_for_status()
    return r.json() if r.content else {}


# --- consentement (une fois, dans le navigateur) -----------------------------
def consentir(attente_s: int = 300) -> dict:
    """Ouvre l'écran de consentement Google et attend le retour sur 127.0.0.1 (PKCE). Renvoie le jeton enregistré."""
    c = _client()
    verif = secrets.token_urlsafe(64)
    defi = base64.urlsafe_b64encode(hashlib.sha256(verif.encode()).digest()).rstrip(b"=").decode()
    etat = secrets.token_urlsafe(16)
    recu: dict = {}

    class Retour(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if q.get("state", [""])[0] == etat:
                recu.update(code=q.get("code", [""])[0], erreur=q.get("error", [""])[0])
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<h2>ORIS : c'est bon, tu peux fermer cet onglet.</h2>".encode())

        def log_message(self, *a):  # silence
            pass

    srv = HTTPServer(("127.0.0.1", 0), Retour)
    srv.timeout = 1
    redirection = f"http://127.0.0.1:{srv.server_port}"
    url = c["auth_uri"] + "?" + urllib.parse.urlencode({
        "client_id": c["client_id"], "redirect_uri": redirection, "response_type": "code",
        "scope": " ".join(PORTEES), "access_type": "offline", "prompt": "consent", "state": etat,
        "code_challenge": defi, "code_challenge_method": "S256", "login_hint": CFG["google"]["compte_gmail"]})
    webbrowser.open(url)
    fin = time.time() + attente_s
    try:
        while not recu and time.time() < fin:
            srv.handle_request()
    finally:
        srv.server_close()
    if not recu.get("code"):
        raise ErreurGoogle("Consentement refusé ou non terminé" + (f" ({recu['erreur']})" if recu.get("erreur") else "") + ".")
    r = httpx.post(c["token_uri"], timeout=15, data={
        "client_id": c["client_id"], "client_secret": c["client_secret"], "code": recu["code"],
        "code_verifier": verif, "grant_type": "authorization_code", "redirect_uri": redirection})
    r.raise_for_status()
    if not r.json().get("refresh_token"):
        raise ErreurGoogle("Google n'a pas fourni de jeton durable : retire l'accès d'ORIS sur myaccount.google.com/permissions puis recommence.")
    return _sauver(r.json())


def portees_accordees() -> list[str]:
    return json.loads(JETON.read_text(encoding="utf-8")).get("scope", "").split() if JETON.exists() else []


# --- Agenda --------------------------------------------------------------------
_agendas: tuple[float, list[dict]] | None = None


def agendas() -> list[dict]:
    global _agendas
    if _agendas and time.time() - _agendas[0] < 600:
        return _agendas[1]
    items = _api("GET", f"{CAL}/users/me/calendarList", params={"maxResults": 100}).get("items", [])
    voulus = set(CFG["google"]["agendas_lus"])
    res = [{"id": a["id"], "nom": a.get("summaryOverride") or a.get("summary", ""), "principal": bool(a.get("primary")),
            "ecriture": a.get("accessRole") in ("owner", "writer")}
           for a in items if (a["id"] in voulus or a.get("summary") in voulus) or (not voulus and a.get("selected", True))]
    _agendas = (time.time(), res)
    return res


def _dt(x: dict) -> tuple[datetime, bool]:
    if "dateTime" in x:
        return datetime.fromisoformat(x["dateTime"].replace("Z", "+00:00")).astimezone(TZ), False
    d = datetime.fromisoformat(x["date"])
    return d.replace(tzinfo=TZ), True


def evenements(debut: datetime, fin: datetime) -> list:
    from .integrations import Evenement
    out = []
    for a in agendas():
        items = _api("GET", f"{CAL}/calendars/{urllib.parse.quote(a['id'], safe='')}/events", params={
            "timeMin": debut.isoformat(), "timeMax": fin.isoformat(), "singleEvents": "true",
            "orderBy": "startTime", "maxResults": 100}).get("items", [])
        for ev in items:
            if ev.get("status") == "cancelled" or "start" not in ev:
                continue
            d, journee = _dt(ev["start"])
            f, _ = _dt(ev["end"]) if "end" in ev else (d + timedelta(hours=1), False)
            out.append(Evenement(ev.get("summary", "(sans titre)"), d, f, journee, ev.get("location", ""), a["nom"],
                                 ev["id"], a["id"], a["ecriture"]))
    out.sort(key=lambda e: (not e.journee, e.debut))
    return out


def _horaire(d: datetime) -> dict:
    return {"dateTime": d.astimezone(TZ).isoformat(timespec="seconds"), "timeZone": CFG["fuseau"]}


def creer_evenement(titre: str, debut: datetime, fin: datetime, lieu: str = "") -> dict:
    corps = {"summary": titre, "start": _horaire(debut), "end": _horaire(fin)}  # jamais de colorId (décision n°12)
    if lieu:
        corps["location"] = lieu
    cal = urllib.parse.quote(CFG["google"]["agenda_ecriture"], safe="")
    return _api("POST", f"{CAL}/calendars/{cal}/events", json=corps)


def deplacer_evenement(agenda_id: str, ev_id: str, debut: datetime, fin: datetime) -> dict:
    return _api("PATCH", f"{CAL}/calendars/{urllib.parse.quote(agenda_id, safe='')}/events/{ev_id}",
                json={"start": _horaire(debut), "end": _horaire(fin)})


# --- Gmail ---------------------------------------------------------------------
URGENT = ("urgent", "dernier délai", "deadline", "date limite", "échéance", "aujourd'hui", "demain", "rappel",
          "convocation", "examen", "partiel", "impayé", "action requise", "relance", "avant le")


def _entete(m: dict, nom: str) -> str:
    return next((h["value"] for h in m.get("payload", {}).get("headers", []) if h["name"].lower() == nom.lower()), "")


def _resume(m: dict) -> dict:
    de_nom, de_adr = parseaddr(_entete(m, "From"))
    try:
        date = parsedate_to_datetime(_entete(m, "Date")).astimezone(TZ)
    except (TypeError, ValueError):
        date = None
    labels = m.get("labelIds", [])
    texte = (_entete(m, "Subject") + " " + m.get("snippet", "")).lower()
    return {"id": m["id"], "de": de_nom or de_adr, "adresse": de_adr, "objet": _entete(m, "Subject") or "(sans objet)",
            "date": date, "extrait": m.get("snippet", ""), "non_lu": "UNREAD" in labels,
            "urgent": not ({"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL"} & set(labels))
            and "UNREAD" in labels and any(k in texte for k in URGENT)}


def mails(requete: str = "in:inbox newer_than:7d", n: int = 8) -> list[dict]:
    ids = _api("GET", f"{GM}/messages", params={"q": requete, "maxResults": max(1, min(n, 25))}).get("messages", [])
    return [_resume(_api("GET", f"{GM}/messages/{x['id']}", params={
        "format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]})) for x in ids]


def mails_urgents() -> list[dict]:
    return [m for m in mails("is:unread in:inbox newer_than:3d", 20) if m["urgent"]]


def _texte(partie: dict) -> str:
    if partie.get("mimeType") == "text/plain" and partie.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(partie["body"]["data"] + "==").decode("utf-8", "replace")
    return "".join(_texte(p) for p in partie.get("parts", []))


def mail(mid: str) -> dict:
    m = _api("GET", f"{GM}/messages/{mid}", params={"format": "full"})
    r = _resume(m)
    r["corps"] = (_texte(m.get("payload", {})).strip() or m.get("snippet", ""))[:3000]
    return r


def dernier_message(fil: str) -> dict:
    """Dernier message d'un fil Gmail (identifiant d'API hexadécimal), corps complet en texte brut."""
    messages = _api("GET", f"{GM}/threads/{fil}", params={"format": "full"}).get("messages", [])
    if not messages:
        return {"corps": ""}
    m = messages[-1]
    r = _resume(m)
    r["corps"] = _texte(m.get("payload", {})).strip() or m.get("snippet", "")
    return r


def _brut(a: str, objet: str, corps: str) -> dict:
    msg = EmailMessage()
    msg["To"], msg["Subject"] = a, objet
    msg.set_content(corps)
    return {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}


def creer_brouillon(a: str, objet: str, corps: str, *, avec_message=False) -> str | dict:
    brouillon = _api("POST", f"{GM}/drafts", json={"message": _brut(a, objet, corps)})
    return brouillon if avec_message else brouillon["id"]


def envoyer(a: str, objet: str, corps: str) -> str:
    return _api("POST", f"{GM}/messages/send", json=_brut(a, objet, corps))["id"]
