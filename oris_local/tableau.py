"""Lectures du tableau de bord. Les écritures suivent le dialogue de confirmation ORIS."""
from datetime import datetime, timedelta
import os
import re

import httpx
from dotenv import dotenv_values
from fastapi import HTTPException

from . import db, integrations, google_api
from .config import CFG, RACINE
from .timeparse import TZ


def relais_whatsapp():
    env = dotenv_values(RACINE.parent / "reminders-bot" / ".env", interpolate=False)
    url = os.getenv("SUPABASE_URL") or env.get("SUPABASE_URL")
    cle = os.getenv("SUPABASE_SERVICE_ROLE_KEY") or env.get("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not cle:
        raise ValueError("Relais WhatsApp non configuré.")
    return url.rstrip("/") + "/rest/v1/", {"apikey": cle, "Authorization": "Bearer " + cle}


def commande_cours(titre):
    noms = {k.casefold() for k in CFG["pc"]["eleves_whatsapp"]}
    noms.update(r["nom"] for r in db.q("SELECT nom FROM eleves_cours"))
    correspondances = [nom for nom in noms if re.search(r"(?<!\w)" + re.escape(nom) + r"(?!\w)", titre.casefold())]
    return "Lance mon cours avec " + (correspondances[0] if len(correspondances) == 1 else "")


def commande_tache(t):
    if re.search(r"\b(mail|e-mail|courriel)\b", t.titre, re.I):
        return "Prépare un mail pour cette tâche : " + t.titre
    if re.search("présentation|diaporama", t.titre, re.I):
        page = t.id.replace("-", "")
        consigne = "https://www.notion.so/" + page if t.source == "notion" and re.fullmatch(r"[a-f\d]{32}", page, re.I) else t.titre
        return "Ouvre ma présentation : " + consigne
    if "burstflow" in t.titre.casefold():
        return "Travailler sur BurstFlow : " + t.titre
    if re.search(r"\bcours\b", t.titre, re.I):
        return commande_cours(t.titre)
    return "Travailler sur la tâche : " + t.titre


def _heure(echeance):
    """« HH:MM » si l'échéance Notion contient une heure, sinon vide (date seule)."""
    if not echeance or "T" not in echeance:
        return ""
    return datetime.fromisoformat(echeance.replace("Z", "+00:00")).astimezone(TZ).strftime("%H:%M")


def lignes(module):
    if module == "agenda":
        debut = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
        return [{"titre": e.titre, "commande": commande_cours(e.titre) if re.search(r"\bcours\b", e.titre, re.I) else "",
                 "detail": e.debut.strftime("%d/%m · ") +
                 ("Journée entière" if e.journee else e.debut.strftime("%H:%M")),
                 "jour": e.debut.date().isoformat(), "lieu": e.lieu, "fin": "" if e.journee else e.fin.strftime("%H:%M")}
                for e in integrations.evenements(debut, debut + timedelta(days=7), complet=True)]
    if module == "taches":
        taches = sorted(integrations.taches_console(), key=lambda t: (t.fait, t.echeance or "9999", t.titre.casefold()))
        return [{"titre": t.titre, "detail": " · ".join(filter(None, [t.statut, (t.echeance or "")[:10]])),
                 "commande": commande_tache(t), "id": t.id, "source": t.source, "fait": t.fait,
                 "tags": [x for x in (t.domaine, t.duree, "Fixe" if t.genre == "Fixe" else "") if x],
                 "echeance": t.echeance or "", "heure": _heure(t.echeance)}
                for t in taches]
    if module == "suivi":
        if not integrations.notion_disponible() or not CFG["notion"]["tri_mails_database_id"]:
            raise HTTPException(503, "Tri des mails à connecter")
        from . import mails
        return [{**mails.ligne_console(m), "tags": [x for x in (m.get("Urgence", ""), m.get("Boîte", ""), m.get("Type", "")) if x]}
                for m in integrations.mails_a_traiter(100)]
    if module == "mails":
        if not google_api.connecte():
            raise HTTPException(503, "Gmail à connecter")
        return [{"titre": m["objet"], "detail": m["de"], "id": m["id"]}
                for m in google_api.mails("in:inbox", 8)]
    if module == "whatsapp":
        try:
            url, headers = relais_whatsapp()
        except ValueError:
            raise HTTPException(503, "WhatsApp à connecter")
        rep = httpx.get(url + "whatsapp_messages", timeout=8, headers=headers,
                        params={"select": "contact_name,body,media_type,from_me,wa_timestamp",
                                "order": "wa_timestamp.desc", "limit": 12})
        rep.raise_for_status()
        return [{"titre": ("Vous · " if m["from_me"] else "") + (m["contact_name"] or "Contact"),
                 "detail": m["body"] or m["media_type"] or "Pièce jointe"} for m in rep.json()]
    raise HTTPException(404)
