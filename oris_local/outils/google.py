"""Outils Google Agenda (lecture, création, déplacement, conflits) et Gmail (lecture, brouillon, envoi).

Toute écriture passe par une confirmation avec l'aperçu exact. Gmail : aucune suppression, aucun archivage,
aucun transfert automatique — la portée OAuth demandée ne le permet même pas.
"""
from __future__ import annotations

import re
import os
from urllib.parse import quote
from datetime import datetime, timedelta

from .. import google_api as g
from .. import integrations as integ
from ..config import CFG
from ..timeparse import TZ, dire_date
from . import DEMANDE, ErreurOutil, outil, quand


def _h(d: datetime) -> str:
    return f"{d.hour} h" + (f" {d.minute:02d}" if d.minute else "")


# --- Agenda --------------------------------------------------------------------
def agenda_lire(jour: str = "aujourd'hui", nb_jours: int = 1) -> str:
    d0 = quand(jour).astimezone(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    lignes = []
    for i in range(max(1, min(int(nb_jours), 7))):
        d = d0 + timedelta(days=i)
        evs = [e for e in integ.evenements(d, d + timedelta(days=1))
               if e.journee or e.debut >= d or e.fin > d + timedelta(hours=6)]   # pas la nuit de la veille
        nom = dire_date(d.replace(hour=12), avec_heure=False)
        if not evs:
            lignes.append(f"{nom} : rien de prévu.")
            continue
        desc = [("toute la journée " if e.journee else f"{e.debut:%H:%M}-{e.fin:%H:%M} ") + e.titre
                + (f" ({e.lieu})" if e.lieu else "") for e in evs]
        lignes.append(f"{nom} : " + " ; ".join(desc) + ".")
        lignes += [f"Attention, {a.titre} et {b.titre} se chevauchent." for a, b in integ.conflits(evs)]
    return "\n".join(lignes)


def _creneau(debut: str, duree_minutes: int) -> tuple[datetime, datetime]:
    d = quand(debut)
    if d < datetime.now(TZ):
        raise ErreurOutil(f"{dire_date(d)}, c'est déjà passé")
    return d, d + timedelta(minutes=max(5, min(int(duree_minutes), 24 * 60)))


def _chevauchements(d: datetime, f: datetime, sauf: str = "") -> str:
    jour = d.astimezone(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    genes = [e for e in integ.evenements(jour, jour + timedelta(days=1))
             if not e.journee and e.id != sauf and e.debut < f and d < e.fin]
    return "".join(f" ATTENTION : chevauche « {e.titre} » ({e.debut:%H:%M}-{e.fin:%H:%M})." for e in genes)


def _apercu_creer(titre: str, debut: str, duree_minutes: int = 60, lieu: str = "") -> str:
    d, f = _creneau(debut, duree_minutes)
    return (f"Créer dans ton agenda : « {titre} », {dire_date(d)} jusqu'à {_h(f)}"
            + (f", lieu : {lieu}" if lieu else "") + "." + _chevauchements(d, f))


def agenda_creer(titre: str, debut: str, duree_minutes: int = 60, lieu: str = "") -> str:
    d, f = _creneau(debut, duree_minutes)
    g.creer_evenement(titre, d, f, lieu)
    return f"C'est dans ton agenda : {titre}, {dire_date(d)}."


def _cible(titre: str, jour_actuel: str = ""):
    if jour_actuel:
        d0 = quand(jour_actuel).astimezone(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
        fin = d0 + timedelta(days=1)
    else:
        d0 = datetime.now(TZ)
        fin = d0 + timedelta(days=30)
    t = titre.strip().lower()
    trouves = [e for e in integ.evenements(d0, fin) if t and t in e.titre.lower() and e.id]
    if not trouves:
        raise ErreurOutil(f"je ne trouve pas d'événement « {titre} »" + ("" if jour_actuel else " dans les 30 prochains jours"))
    if len({e.id for e in trouves}) > 1:
        raise ErreurOutil("plusieurs événements correspondent : " + " ; ".join(
            f"{e.titre} {dire_date(e.debut)}" for e in trouves[:4]) + ". Précise le jour")
    if not trouves[0].modifiable:
        raise ErreurOutil(f"« {trouves[0].titre} » est dans un agenda que je ne peux pas modifier ({trouves[0].agenda})")
    return trouves[0]


def _apercu_deplacer(titre: str, nouveau_debut: str, jour_actuel: str = "") -> str:
    e = _cible(titre, jour_actuel)
    d = quand(nouveau_debut)
    f = d + (e.fin - e.debut)
    return (f"Déplacer « {e.titre} » de {dire_date(e.debut)} à {dire_date(d)} (jusqu'à {_h(f)})."
            + _chevauchements(d, f, sauf=e.id))


def agenda_deplacer(titre: str, nouveau_debut: str, jour_actuel: str = "") -> str:
    e = _cible(titre, jour_actuel)
    d = quand(nouveau_debut)
    g.deplacer_evenement(e.agenda_id, e.id, d, d + (e.fin - e.debut))
    return f"C'est déplacé : {e.titre}, maintenant {dire_date(d)}."


# --- Gmail ---------------------------------------------------------------------
_derniers: list[dict] = []   # numéros dits à voix haute -> identifiants Gmail
ADRESSES_CONNUES: set[str] = set()   # adresses trouvées dans les contacts de Romain (outil contacts_chercher)
ADRESSE = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")


def mails_lire(filtre: str = "recents", recherche: str = "", nombre: int = 5) -> str:
    global _derniers
    n = max(1, min(int(nombre), 10))
    if filtre == "urgents":
        ms = g.mails_urgents()[:n]
    else:
        q = "in:inbox " + ("is:unread " if filtre == "non_lus" else "") + (recherche or "newer_than:7d")
        ms = g.mails(q, n)
    _derniers = ms
    if not ms:
        return "Aucun mail urgent non lu." if filtre == "urgents" else "Aucun mail ne correspond."
    return "\n".join(f"{i}. De {m['de']}" + (f", {dire_date(m['date'])}" if m["date"] else "")
                     + f" — {m['objet']} : {m['extrait'][:160]}" + (" [urgent]" if m["urgent"] else "")
                     for i, m in enumerate(ms, 1))


def mail_ouvrir(numero: int) -> str:
    i = int(numero)
    if not 1 <= i <= len(_derniers):
        raise ErreurOutil("numéro inconnu : demande d'abord la liste des mails")
    m = g.mail(_derniers[i - 1]["id"])
    return f"De : {m['de']} <{m['adresse']}>\nObjet : {m['objet']}\n\n{m['corps']}"


def _mail(destinataire: str, objet: str, corps: str, connue: bool = False) -> tuple[str, str, str]:
    a = destinataire.strip()
    if not ADRESSE.fullmatch(a):
        raise ErreurOutil(f"il me faut l'adresse mail exacte du destinataire (reçu : « {destinataire} »)")
    # Les modèles inventent volontiers une adresse plausible : on n'accepte qu'une adresse dite par Romain
    # ou celle d'un expéditeur de la dernière liste de mails.
    if connue and a.lower() not in DEMANDE.get().lower() and a.lower() not in {m["adresse"].lower() for m in _derniers} \
            and a.lower() not in ADRESSES_CONNUES:
        raise ErreurOutil("je n'ai pas l'adresse mail de ce destinataire, demande-la à Romain au lieu d'en inventer une")
    if "[" in corps and "]" in corps:
        raise ErreurOutil("le texte contient encore des passages [entre crochets] à compléter")
    return a, objet.strip(), corps.strip()


def _apercu_mail(verbe: str):
    def apercu(destinataire: str, objet: str, corps: str) -> str:
        a, o, c = _mail(destinataire, objet, corps, connue=True)
        return f"{verbe} depuis {CFG['google']['compte_gmail']}\nÀ : {a}\nObjet : {o}\n\n{c}"
    return apercu


def mail_brouillon(destinataire: str, objet: str, corps: str) -> str:
    brouillon = g.creer_brouillon(*_mail(destinataire, objet, corps), avec_message=True)
    fil = brouillon.get("message", {}).get("threadId", "")
    page = "https://mail.google.com/mail/u/?authuser=" + quote(CFG["google"]["compte_gmail"], safe="") + "#drafts"
    try:
        os.startfile(page + ("/" + quote(fil, safe="") if fil else ""))
    except OSError:
        return "Brouillon enregistré dans Gmail. Ouvre le dossier Brouillons pour le relire."
    return "Le brouillon est dans Gmail, ouvert pour relecture."


def mail_envoyer(destinataire: str, objet: str, corps: str) -> str:
    a, o, c = _mail(destinataire, objet, corps)
    g.envoyer(a, o, c)
    return f"Mail envoyé à {a}."


_P_MAIL = {"destinataire": {"type": "string", "description": "adresse mail exacte"},
           "objet": {"type": "string"}, "corps": {"type": "string", "description": "texte complet du mail"}}

outil("agenda_lire", "Lit les événements de l'agenda de Romain pour un jour (et les suivants si nb_jours > 1).",
      {"jour": {"type": "string", "description": "ex. aujourd'hui, demain, vendredi, 2026-11-20"},
       "nb_jours": {"type": "integer"}}, personnel=True, disponible=integ.agenda_disponible)(agenda_lire)
outil("agenda_creer", "Crée un événement dans l'agenda Google de Romain.",
      {"titre": {"type": "string"}, "debut": {"type": "string", "description": "ex. demain à 14 h, vendredi à 9 h 30"},
       "duree_minutes": {"type": "integer"}, "lieu": {"type": "string"}}, ("titre", "debut"),
      ecriture=True, apercu=_apercu_creer, disponible=lambda: g.connecte())(agenda_creer)
outil("agenda_deplacer", "Déplace un événement existant de l'agenda à une nouvelle date ou heure.",
      {"titre": {"type": "string", "description": "titre (ou partie du titre) de l'événement"},
       "nouveau_debut": {"type": "string", "description": "ex. jeudi à 16 h"},
       "jour_actuel": {"type": "string", "description": "jour actuel de l'événement, si connu"}},
      ("titre", "nouveau_debut"), ecriture=True, apercu=_apercu_deplacer, disponible=lambda: g.connecte())(agenda_deplacer)
outil("mails_lire", "Liste les mails Gmail de Romain : récents, non lus, urgents, ou résultat d'une recherche.",
      {"filtre": {"type": "string", "enum": ["recents", "non_lus", "urgents"]},
       "recherche": {"type": "string", "description": "mots-clés ou expéditeur"}, "nombre": {"type": "integer"}},
      personnel=True, disponible=lambda: g.connecte())(mails_lire)
outil("mail_ouvrir", "Lit le contenu complet d'un mail de la dernière liste, par son numéro.",
      {"numero": {"type": "integer"}}, ("numero",), personnel=True, disponible=lambda: g.connecte())(mail_ouvrir)
outil("mail_brouillon", "Enregistre un brouillon de mail dans Gmail (rien n'est envoyé).", _P_MAIL,
      ("destinataire", "objet", "corps"), ecriture=True, apercu=_apercu_mail("Enregistrer ce BROUILLON"),
      disponible=lambda: g.connecte())(mail_brouillon)
outil("mail_envoyer", "Envoie un mail depuis le Gmail de Romain.", _P_MAIL,
      ("destinataire", "objet", "corps"), ecriture=True, apercu=_apercu_mail("ENVOYER ce mail"),
      disponible=lambda: g.connecte())(mail_envoyer)
