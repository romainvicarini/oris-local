"""Veille et préparation d'un rendez-vous à partir des connecteurs existants."""
import re
from datetime import date, datetime, timedelta
from urllib.parse import quote

from . import db, google_api as google, integrations as integ
from .config import CFG
from .timeparse import TZ


def choisir(demande, jour):
    candidats = [e for e in integ.evenements_du_jour(jour, complet=True)
                 if not e.journee and e.fin > datetime.now(TZ)
                 and not re.search(r"sommeil|pause|déjeuner", e.titre, re.I)]
    heure = re.search(r"\b(\d{1,2})\s*(?:h(?:eures?)?|:)\s*(\d{2})?\b", demande)
    if heure:
        candidats = [e for e in candidats if (e.debut.hour, e.debut.minute) ==
                     (int(heure[1]), int(heure[2] or 0))]
    if "cours" in demande.casefold():
        cours = [e for e in candidats if re.search(r"cours|\(CI\)|\b(?:TD|TP|CM)\b", e.titre, re.I)]
        if cours:
            candidats = cours
        elif not heure:
            raise ValueError("Je ne reconnais pas le cours dans l’agenda. Précise son heure.")
    if candidats and re.search(r"premier|prochain", demande, re.I):
        candidats = [e for e in candidats if e.debut == candidats[0].debut]
    if len(candidats) != 1:
        raise ValueError("Je ne trouve pas de rendez-vous unique. Précise le jour et l’heure.")
    return candidats[0]


def surveiller(e):
    if not e.id or not e.agenda_id:
        raise ValueError("Pour suivre un déplacement, il me faut le rendez-vous dans Google Agenda.")
    db.ex("INSERT OR REPLACE INTO veilles_agenda VALUES (?,?,?,?,?,?)",
          (e.agenda_id, e.id, e.titre, e.debut.isoformat(), e.fin.isoformat(), e.lieu))
    return f"Je surveille {e.titre}, le {e.debut:%d/%m à %H h %M}."


def verifier():
    from .scheduler import publier
    for r in db.q("SELECT * FROM veilles_agenda"):
        ids = (r["agenda"], r["evenement"])
        try:
            evenement = google._api("GET", f"{google.CAL}/calendars/{quote(ids[0], safe='')}/events/{quote(ids[1], safe='')}")
            annule = evenement.get("status") == "cancelled"
            if not annule:
                debut, _ = google._dt(evenement["start"])
                fin, _ = google._dt(evenement["end"])
                lieu = evenement.get("location", "")
            if annule or fin <= datetime.now(TZ):
                db.ex("DELETE FROM veilles_agenda WHERE agenda=? AND evenement=?", ids)
                if annule:
                    publier("ORIS — agenda", f"{r['titre']} a été annulé.")
            elif (debut.isoformat(), fin.isoformat(), lieu) != (r["debut"], r["fin"], r["lieu"]):
                db.ex("UPDATE veilles_agenda SET debut=?, fin=?, lieu=? WHERE agenda=? AND evenement=?",
                      (debut.isoformat(), fin.isoformat(), lieu, *ids))
                publier("ORIS — agenda modifié", f"{r['titre']} : {debut:%d/%m à %H:%M} – {fin:%H:%M}, {lieu or 'lieu non indiqué'}.")
        except Exception as exc:
            db.journaliser("veille.indisponible", type(exc).__name__, ok=False)
            if datetime.fromisoformat(r["fin"]) < datetime.now(TZ) - timedelta(days=1):
                db.ex("DELETE FROM veilles_agenda WHERE agenda=? AND evenement=?", ids)


_derniere_echeance = datetime.min.replace(tzinfo=TZ)
_COURS = re.compile(r"cours|\(CI\)|\b(?:TD|TP|CM)\b", re.I)


def _une_fois(action, cle):
    """Vrai la première fois seulement : la clé est gardée dans le journal, donc au-delà d'un redémarrage."""
    if db.q("SELECT 1 FROM journal WHERE action=? AND detail=?", (action, cle)):
        return False
    db.journaliser(action, cle)
    return True


def echeances(maintenant=None, *, forcer=False):
    """Prévient (une fois par jour et par tâche) des tâches Notion en retard, pour aujourd'hui ou pour demain."""
    from .scheduler import heures_calmes, publier
    global _derniere_echeance
    now = maintenant or datetime.now(TZ)
    if not CFG["veille"]["taches"] or heures_calmes(now) or (
            not forcer and now - _derniere_echeance < timedelta(minutes=30)):
        return
    _derniere_echeance = now
    jour = now.date()
    for t in integ.toutes_les_taches(complet=True):
        try:
            ech = date.fromisoformat((t.echeance or "")[:10])
        except ValueError:
            continue
        if ech > jour + timedelta(days=1):
            continue
        etat = "en retard" if ech < jour else "pour aujourd'hui" if ech == jour else "pour demain"
        if _une_fois("tache.echeance", f"{t.id or t.titre}|{jour}|{etat}"):
            publier("ORIS — tâche", f"{t.titre} : {etat}.")


def rappel_cours(maintenant=None):
    """Annonce un cours à l'approche, puis publie sa fiche (agenda, mails, tâches associés) dans les notifications."""
    from .scheduler import publier
    minutes = CFG["veille"]["rappel_cours_minutes"]
    now = maintenant or datetime.now(TZ)
    if not minutes:
        return
    for e in integ.evenements_du_jour(now.date(), complet=True):
        reste = (e.debut - now).total_seconds() / 60
        if e.journee or not _COURS.search(e.titre) or not 0 < reste <= minutes:
            continue
        if _une_fois("cours.rappel", f"{e.id or e.titre}|{e.debut.isoformat()}"):
            publier("ORIS — cours", f"{e.titre} commence à {e.debut:%H h %M}.", parler=True)
            publier(f"ORIS — fiche : {e.titre}", fiche(e))


def fiche(e):
    termes = set(re.findall(r"[^\W\d_]{3,}", e.titre.casefold())) - {
        "cours", "avec", "pour", "des", "rendez", "vous", "réunion", "point", "sur", "les"}
    lignes = [f"Agenda · {e.titre} · {e.debut:%d/%m %H:%M} – {e.fin:%H:%M}", e.lieu]
    if termes:
        try:
            recherche = "{" + " ".join(sorted(termes)) + "}"
            mails = google.mails("newer_than:90d " + recherche, 5)
            lignes.extend(f"Gmail · {m['de']} · {m['objet']}\n{m.get('extrait', '')[:220]}" for m in mails)
            if not mails:
                lignes.append("Gmail · aucun mail correspondant.")
        except Exception:
            lignes.append("Gmail indisponible.")
        try:
            taches = [t for t in integ.toutes_les_taches(complet=True)
                      if termes.intersection(re.findall(r"\w+", t.titre.casefold()))]
            lignes.extend(f"{t.source} · {t.titre} · {t.echeance or 'sans échéance'}" for t in taches[:5])
            if not taches:
                lignes.append("Tâches · aucune correspondance.")
        except Exception:
            lignes.append("Tâches indisponibles.")
    else:
        lignes.append("Intitulé trop général pour associer des mails ou des tâches.")
    return "\n".join(filter(None, lignes))
