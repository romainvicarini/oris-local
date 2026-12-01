"""Connecteurs vers les outils existants : Google Agenda (lecture iCal) et Notion (API officielle).

Agenda : adresses iCal secrètes de Google Agenda (lecture seule, gratuit, sans application OAuth).
Notion : intégration interne (jeton NOTION_TOKEN), base de tâches existante — aucune base n'est créée.
Tout contenu externe est traité comme de la donnée, jamais comme une instruction.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import httpx
import icalendar
import recurring_ical_events

from . import db
from .config import CFG
from .timeparse import TZ


# --- Agenda ----------------------------------------------------------------
@dataclass
class Evenement:
    titre: str
    debut: datetime
    fin: datetime
    journee: bool
    lieu: str = ""
    agenda: str = ""
    id: str = ""            # renseignés seulement via l'API Google (nécessaires pour déplacer)
    agenda_id: str = ""
    modifiable: bool = False


_cache: dict[str, tuple[float, icalendar.Calendar]] = {}


def _urls_agenda() -> list[str]:
    urls = list(CFG["agenda"]["ics_urls"])
    env = os.getenv("ORIS_ICS_URLS", "")
    urls += [u.strip() for u in env.split(";") if u.strip()]
    return urls


def agenda_disponible() -> bool:
    from . import google_api
    return google_api.connecte() or bool(_urls_agenda())


def _calendrier(url: str) -> icalendar.Calendar:
    ttl = CFG["agenda"]["cache_minutes"] * 60
    if url in _cache and time.time() - _cache[url][0] < ttl:
        return _cache[url][1]
    r = httpx.get(url, timeout=15, follow_redirects=True)
    r.raise_for_status()
    cal = icalendar.Calendar.from_ical(r.content)
    _cache[url] = (time.time(), cal)
    return cal


def _en_dt(v) -> tuple[datetime, bool]:
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=TZ)).astimezone(TZ), False
    return datetime(v.year, v.month, v.day, tzinfo=TZ), True


def _prevenir_expiration(e: Exception) -> None:
    """Application Google en mode Test : le consentement expire tous les 7 jours. Une notification par jour au plus."""
    from . import google_api, scheduler
    if not isinstance(e, google_api.ErreurGoogle) or "CONNECTER-GOOGLE" not in str(e):
        return
    jour = datetime.now().date().isoformat()
    if db.q("SELECT 1 FROM journal WHERE action='google.expire' AND detail=?", (jour,)):
        return
    db.journaliser("google.expire", jour)
    scheduler.publier("ORIS — Google à reconnecter",
                      "Ma connexion à ton agenda et à tes mails a expiré (c'est hebdomadaire). "
                      "Double-clique sur CONNECTER-GOOGLE.cmd, ça prend 30 secondes.")


def evenements(debut: datetime, fin: datetime, *, complet: bool = False) -> list[Evenement]:
    """API Google si le consentement est donné ; sinon (ou en cas de panne) adresses iCal en repli."""
    from . import google_api
    if google_api.connecte():
        try:
            if complet and not google_api.agendas():
                raise RuntimeError("Aucun agenda sélectionné")
            return google_api.evenements(debut, fin)
        except Exception as e:  # noqa: BLE001 — jeton expiré (mode Test : 7 jours), réseau… : repli iCal
            db.journaliser("agenda.google.erreur", f"{type(e).__name__}: {str(e)[:200]}", ok=False)
            _prevenir_expiration(e)
    out: list[Evenement] = []
    erreurs = []
    urls = _urls_agenda()
    for url in urls:
        try:
            cal = _calendrier(url)
        except Exception as e:  # noqa: BLE001 — un agenda en panne ne doit pas bloquer les autres
            erreurs.append(type(e).__name__)
            continue
        nom = str(cal.get("X-WR-CALNAME", ""))
        for ev in recurring_ical_events.of(cal).between(debut, fin):
            if str(ev.get("STATUS", "")).upper() == "CANCELLED":
                continue
            d, journee = _en_dt(ev.get("DTSTART").dt)
            f = ev.get("DTEND")
            fe = _en_dt(f.dt)[0] if f else d + timedelta(hours=1)
            out.append(Evenement(str(ev.get("SUMMARY", "(sans titre)")), d, fe, journee, str(ev.get("LOCATION", "")), nom))
    if erreurs:
        db.journaliser("agenda.erreur", "; ".join(erreurs), ok=False)
    if complet and (erreurs or not urls):
        raise RuntimeError("Lecture de l’agenda incomplète")
    out.sort(key=lambda e: (not e.journee, e.debut))
    return out


def evenements_du_jour(jour: date, *, complet: bool = False) -> list[Evenement]:
    d = datetime(jour.year, jour.month, jour.day, tzinfo=TZ)
    return evenements(d, d + timedelta(days=1), complet=complet)


def conflits(evs: list[Evenement]) -> list[tuple[Evenement, Evenement]]:
    horaires = [e for e in evs if not e.journee]
    res = []
    for i, a in enumerate(horaires):
        for b in horaires[i + 1:]:
            if b.debut < a.fin and a.debut < b.fin:
                res.append((a, b))
    return res


# --- Notion ----------------------------------------------------------------
NOTION_VERSION = "2022-06-28"


def notion_disponible() -> bool:
    return bool(os.getenv("NOTION_TOKEN") and CFG["notion"]["tasks_database_id"])


def _notion(method: str, chemin: str, json: dict | None = None) -> dict:
    r = httpx.request(method, f"https://api.notion.com/v1/{chemin}", json=json, timeout=20, headers={
        "Authorization": f"Bearer {os.getenv('NOTION_TOKEN')}", "Notion-Version": NOTION_VERSION})
    r.raise_for_status()
    return r.json()


_schema: dict | None = None


def _proprietes() -> dict:
    """Détecte les noms de propriétés (titre, statut, échéance) de la base existante, sauf s'ils sont fixés."""
    global _schema
    if _schema is None:
        props = _notion("GET", f"databases/{CFG['notion']['tasks_database_id']}")["properties"]

        def premier(types):
            return next((n for n, p in props.items() if p["type"] in types), "")
        _schema = {
            "titre": CFG["notion"]["titre"] or premier(("title",)),
            "statut": CFG["notion"]["statut"] or premier(("status", "select")),
            "echeance": CFG["notion"]["echeance"] or premier(("date",)),
            "types": {n: p["type"] for n, p in props.items()},
        }
    return _schema


@dataclass
class Tache:
    titre: str
    statut: str
    echeance: str | None
    id: str = ""
    source: str = "notion"
    domaine: str = ""   # propriétés Notion facultatives, pour l'affichage de la console
    duree: str = ""
    genre: str = ""     # « Fixe » ou « Flexible »
    fait: bool = False


STATUTS_FAITS = {"Fait", "Terminé", "Done"}


def taches_notion(limite: int = 50, *, faits_du_jour: bool = False) -> list[Tache]:
    """Tâches ouvertes. `faits_du_jour` ajoute celles terminées aujourd'hui (pour pouvoir les décocher dans la console)."""
    s = _proprietes()
    finis = set(CFG["notion"]["statuts_finis"])
    aujourdhui = datetime.now(TZ).date().isoformat()
    corps: dict = {"page_size": 100}
    if s["echeance"]:
        corps["sorts"] = [{"property": s["echeance"], "direction": "ascending"}]
    res = _notion("POST", f"databases/{CFG['notion']['tasks_database_id']}/query", corps)
    out = []
    for page in res["results"]:
        p = page["properties"]
        statut = ""
        if s["statut"] and p.get(s["statut"]):
            statut = (p[s["statut"]].get(s["types"][s["statut"]]) or {}).get("name", "")
        ech = None
        if s["echeance"] and (p.get(s["echeance"]) or {}).get("date"):
            ech = p[s["echeance"]]["date"]["start"]
        fait = statut in STATUTS_FAITS
        if statut in finis:
            modifie = page.get("last_edited_time", "")
            jour_modif = (datetime.fromisoformat(modifie.replace("Z", "+00:00")).astimezone(TZ).date().isoformat()
                          if modifie else "")
            if not (faits_du_jour and fait and aujourdhui in (jour_modif, (ech or "")[:10])):
                continue
        titre = "".join(x.get("plain_text", "") for x in p[s["titre"]].get("title", []))
        out.append(Tache(titre, statut, ech, page["id"], "notion", _valeur(p.get("Domaine") or {}),
                         _valeur(p.get("Durée estimée") or {}), _valeur(p.get("Type") or {}), fait))
    return out[:limite]


def mails_a_traiter(limite: int = 40) -> list[dict]:
    """Mails du tableau Notion « Tri des mails » encore « À décider », urgents d'abord (lecture seule)."""
    res = _notion("POST", f"databases/{CFG['notion']['tri_mails_database_id']}/query",
                  {"page_size": 100, "sorts": [{"property": "Reçu le", "direction": "descending"}]})
    rang = {"🔴": 0, "🟠": 1, "⚪": 2}
    out = []
    for page in res["results"]:
        m = {n: _valeur(p) for n, p in page["properties"].items()}
        if "décider" in m.get("Statut", "").lower():
            out.append({"id": page["id"], **m})
    out.sort(key=lambda m: rang.get(m.get("Urgence", "")[:1], 3))  # tri stable : le plus récent d'abord à urgence égale
    return out[:limite]


def marquer_tache(page_id: str, fait: bool) -> str:
    """Coche (« Fait ») ou décoche (« À faire ») une tâche Notion. Aucune autre valeur n'est possible."""
    cible = "Fait" if fait else "À faire"
    if cible not in statuts_possibles():
        raise ValueError(f"statut « {cible} » absent de la base Tâches")
    changer_statut_notion(page_id, cible)
    return cible


class Doublon(ValueError):
    pass


def trouver_tache(titre: str) -> Tache | None:
    """Tâche ouverte dont le titre correspond (exact, puis contenu), sans tenir compte de la casse."""
    t = titre.strip().lower()
    ouvertes = taches_notion(limite=100)
    return (next((x for x in ouvertes if x.titre.strip().lower() == t), None)
            or next((x for x in ouvertes if t and t in x.titre.lower()), None))


def statuts_possibles() -> list[str]:
    s = _proprietes()
    if not s["statut"]:
        return []
    p = _notion("GET", f"databases/{CFG['notion']['tasks_database_id']}")["properties"][s["statut"]]
    t = p["type"]
    return [o["name"] for o in p[t].get("options", [])]


def _valeur(p: dict) -> str:
    """Rend lisible une propriété Notion quelconque (lecture seule)."""
    t = p.get("type", "")
    v = p.get(t)
    if v is None:
        return ""
    if t in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in v)
    if t in ("select", "status"):
        return v.get("name", "")
    if t == "multi_select":
        return ", ".join(x.get("name", "") for x in v)
    if t == "date":
        return v.get("start", "") or ""
    if t == "checkbox":
        return "oui" if v else "non"
    if t in ("number", "url", "email", "phone_number"):
        return str(v)
    return ""


def lire_base(database_id: str, limite: int = 15) -> list[dict]:
    """Lecture seule d'une base Notion partagée avec l'intégration : une ligne = {colonne: valeur lisible}."""
    res = _notion("POST", f"databases/{database_id}/query",
                  {"page_size": min(limite, 50), "sorts": [{"timestamp": "last_edited_time", "direction": "descending"}]})
    lignes = []
    for page in res["results"]:
        ligne = {n: _valeur(p) for n, p in page["properties"].items()}
        lignes.append({n: v[:300] for n, v in ligne.items() if v})
    return lignes


def ajouter_tache_notion(titre: str, echeance: datetime | None = None) -> str:
    existante = trouver_tache(titre)
    if existante and existante.titre.strip().lower() == titre.strip().lower():
        raise Doublon(f"« {titre} » existe déjà dans tes tâches")
    s = _proprietes()
    props: dict = {s["titre"]: {"title": [{"text": {"content": titre}}]}}
    if echeance and s["echeance"]:
        props[s["echeance"]] = {"date": {"start": echeance.date().isoformat()}}
    page = _notion("POST", "pages", {"parent": {"database_id": CFG["notion"]["tasks_database_id"]}, "properties": props})
    db.journaliser("tache.notion.ajout", f"{titre} -> {page['id']}")
    return page["id"]


def changer_statut_notion(page_id: str, statut: str) -> None:
    s = _proprietes()
    t = s["types"][s["statut"]]
    _notion("PATCH", f"pages/{page_id}", {"properties": {s["statut"]: {t: {"name": statut}}}})
    db.journaliser("tache.notion.statut", f"{page_id} -> {statut}")


# --- Façade tâches : Notion si branché, sinon tâches locales ----------------
def toutes_les_taches(*, complet: bool = False) -> list[Tache]:
    taches: list[Tache] = []
    if notion_disponible():
        try:
            taches += taches_notion()
        except Exception as e:  # noqa: BLE001
            db.journaliser("notion.erreur", type(e).__name__ + ": " + str(e)[:200], ok=False)
            if complet:
                raise
    taches += [Tache(r["titre"], "à faire", r["echeance"], str(r["id"]), "local") for r in db.taches_ouvertes()]
    return taches


def taches_console() -> list[Tache]:
    """Pour la console seulement : comme `toutes_les_taches(complet=True)` plus les tâches Notion faites aujourd'hui."""
    taches: list[Tache] = taches_notion(faits_du_jour=True) if notion_disponible() else []
    taches += [Tache(r["titre"], "à faire", r["echeance"], str(r["id"]), "local") for r in db.taches_ouvertes()]
    return taches


def ajouter_tache(titre: str, echeance: datetime | None = None) -> str:
    if notion_disponible():
        ajouter_tache_notion(titre, echeance)
        return "Notion"
    db.ajouter_tache(titre, echeance.date().isoformat() if echeance else None)
    return "ta liste locale"
