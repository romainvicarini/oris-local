"""Outils tâches : tracker Notion « Tâches » si branché (écriture confirmée), sinon liste locale.

Jamais de suppression, jamais de doublon. Le statut des mails est modifiable après confirmation.
Daily HQ reste en lecture seule.
"""
from __future__ import annotations

import os
from datetime import datetime

from .. import db
from .. import integrations as integ
from ..config import CFG
from ..timeparse import dire_date
from . import ErreurOutil, outil, quand


def taches_lire() -> str:
    ts = integ.toutes_les_taches()
    if not ts:
        return "Aucune tâche ouverte."
    return "\n".join(f"- {t.titre}" + (f" (échéance {t.echeance[:10]})" if t.echeance else "")
                     + (f" [{t.statut}]" if t.statut else "") for t in ts[:30])


def _echeance(echeance: str):
    return quand(echeance) if echeance else None


def _apercu_ajouter(titre: str, echeance: str = "") -> str:
    d = _echeance(echeance)
    existante = integ.trouver_tache(titre)
    if existante and existante.titre.strip().lower() == titre.strip().lower():
        raise ErreurOutil(f"« {titre} » existe déjà dans tes tâches, je ne crée pas de doublon")
    return f"Ajouter à ton tracker Notion « Tâches » : « {titre} »" + (f", pour {dire_date(d, False)}" if d else "") + "."


def tache_ajouter(titre: str, echeance: str = "") -> str:
    d = _echeance(echeance)
    try:
        ou = integ.ajouter_tache(titre, d)
    except integ.Doublon as e:
        raise ErreurOutil(str(e)) from e
    return f"Ajouté à {ou} : {titre}" + (f", pour {dire_date(d, False)}" if d else "") + "."


def _cible_statut(titre: str, statut: str):
    t = integ.trouver_tache(titre)
    if t is None:
        raise ErreurOutil(f"je ne trouve pas de tâche ouverte « {titre} »")
    possibles = integ.statuts_possibles()
    choisi = next((s for s in possibles if s.lower() == statut.strip().lower()), None)
    if choisi is None:
        raise ErreurOutil("statut inconnu ; possibles : " + ", ".join(possibles))
    return t, choisi


def _apercu_statut(titre: str, statut: str):
    t, s = _cible_statut(titre, statut)
    apercu = f"Dans Notion, passer « {t.titre} » de « {t.statut or 'sans statut'} » à « {s} »."
    return apercu, {"titre": titre, "statut": s, "page_id": t.id, "ancien": t.statut}


def tache_statut(titre: str, statut: str, page_id: str = "", ancien: str = "") -> str:
    if not integ.notion_disponible() and page_id:
        raise ErreurOutil("Le tracker Notion est indisponible.")
    if not integ.notion_disponible():  # liste locale : seul « fait » existe
        t = next((x for x in db.taches_ouvertes() if titre.strip().lower() in x["titre"].lower()), None)
        if t is None:
            raise ErreurOutil(f"je ne trouve pas de tâche ouverte « {titre} »")
        db.terminer_tache(t["id"])
        return f"Tâche terminée : {t['titre']}."
    t, s = _cible_statut(titre, statut)
    if page_id and (t.id != page_id or t.statut != ancien):
        raise ErreurOutil("La tâche a changé depuis la confirmation. Redemande la mise à jour.")
    integ.changer_statut_notion(t.id, s)
    return f"C'est fait : {t.titre} est maintenant « {s} »."


def _base(cle: str, nom: str) -> str:
    lignes = integ.lire_base(CFG["notion"][cle], 12)
    if not lignes:
        return f"La base {nom} est vide."
    return "\n".join("- " + " | ".join(f"{k} : {v}" for k, v in l.items()) for l in lignes)


def _a(cle: str):
    return lambda: bool(os.getenv("NOTION_TOKEN") and CFG["notion"][cle])


outil("taches_lire", "Liste les tâches ouvertes de Romain (tracker Notion ou liste locale).", personnel=True)(taches_lire)
outil("tache_ajouter", "Ajoute une tâche à la liste de Romain.",
      {"titre": {"type": "string"}, "echeance": {"type": "string", "description": "ex. vendredi, 20 novembre ; vide si aucune"}},
      ("titre",), ecriture=integ.notion_disponible, apercu=_apercu_ajouter)(tache_ajouter)
outil("tache_statut", "Change le statut d'une tâche existante (par exemple la marquer faite).",
      {"titre": {"type": "string"}, "statut": {"type": "string", "description": "ex. Fait, En cours"}},
      ("titre", "statut"), ecriture=integ.notion_disponible, apercu=_apercu_statut)(tache_statut)
outil("tri_mails_lire", "Lit le tableau Notion « Tri des mails » (mails déjà triés par les routines du matin). Lecture seule.",
      personnel=True, disponible=_a("tri_mails_database_id"))(lambda: _base("tri_mails_database_id", "Tri des mails"))
outil("daily_hq_lire", "Lit le Daily HQ BurstFlow dans Notion. Lecture seule.",
      personnel=True, disponible=_a("daily_hq_database_id"))(lambda: _base("daily_hq_database_id", "Daily HQ"))


def _cible_mail(sujet: str, boite: str = ""):
    if not sujet.strip():
        raise ErreurOutil("Indique le sujet exact du mail.")
    base = CFG["notion"]["tri_mails_database_id"]
    filtre = {"property": "Mail", "title": {"equals": sujet.strip()}}
    if boite:
        filtre = {"and": [filtre, {"property": "Boîte", "select": {"equals": boite}}]}
    resultat = integ._notion("POST", f"databases/{base}/query", {"filter": filtre, "page_size": 2})
    pages = resultat["results"]
    if not pages:
        raise ErreurOutil("Aucun mail trouvé dans Notion avec ce sujet exact et cette boîte.")
    if len(pages) != 1 or resultat.get("has_more"):
        raise ErreurOutil("Plusieurs mails ont ce sujet. Précise la boîte ou mets à jour le mail depuis Notion.")
    props = pages[0]["properties"]
    return pages[0]["id"], integ._valeur(props["Mail"]), integ._valeur(props.get("Boîte", {})), integ._valeur(props["Statut"])


MAIL_FAIT = "✔️ Fait"
MAIL_IGNORE = "🗑 Ignoré"
MAIL_A_DECIDER = "🆕 À décider"


def _preparer_statut(cible: str):
    def preparer(sujet: str, boite: str = ""):
        page_id, titre, compte, ancien = _cible_mail(sujet, boite)
        if ancien == cible:
            raise ErreurOutil(f"Ce mail est déjà « {cible} » dans Notion : {titre}.")
        apercu = f"Dans Notion, passer « {titre} » ({compte or 'boîte inconnue'}) de « {ancien or 'sans statut'} » à « {cible} »."
        return apercu, {"sujet": sujet, "boite": boite, "page_id": page_id, "ancien": ancien}
    return preparer


def _ecrire_statut(cible: str, sujet: str, page_id: str, ancien: str, boite: str = "") -> str:
    identifiant, titre, _, actuel = _cible_mail(sujet, boite)
    if identifiant != page_id or actuel != ancien:
        raise ErreurOutil("La fiche a changé depuis la confirmation. Redemande la mise à jour.")
    integ._notion("PATCH", f"pages/{page_id}", {"properties": {"Statut": {"select": {"name": cible}}}})
    return f"« {titre} » est marqué « {cible} » dans le tri des mails Notion."


_preparer_mail = _preparer_statut(MAIL_FAIT)


@outil("tri_mail_fait", "Marque Fait une fiche du tableau Notion Tri des mails lorsque Romain indique que le mail est traité "
       "ou demande de le marquer traité. Sujet exact requis, boîte Perso ou École si connue.",
       {"sujet": {"type": "string"}, "boite": {"type": "string", "enum": ["Perso", "École"]}},
       ("sujet",), ecriture=True, apercu=_preparer_mail, disponible=_a("tri_mails_database_id"))
def tri_mail_fait(sujet: str, page_id: str, ancien: str, boite: str = "") -> str:
    return _ecrire_statut(MAIL_FAIT, sujet, page_id, ancien, boite)


@outil("tri_mail_ignorer", "Marque Ignoré une fiche du tableau Notion Tri des mails lorsque Romain dit qu'il n'y a rien à faire "
       "pour ce mail ou demande de l'ignorer. Sujet exact requis, boîte Perso ou École si connue.",
       {"sujet": {"type": "string"}, "boite": {"type": "string", "enum": ["Perso", "École"]}},
       ("sujet",), ecriture=True, apercu=_preparer_statut(MAIL_IGNORE), disponible=_a("tri_mails_database_id"))
def tri_mail_ignorer(sujet: str, page_id: str, ancien: str, boite: str = "") -> str:
    return _ecrire_statut(MAIL_IGNORE, sujet, page_id, ancien, boite)


def _perimes() -> list[tuple[str, str]]:
    """Fiches « À décider » dont la date d'événement est déjà passée : (identifiant, titre)."""
    aujourdhui = datetime.now(integ.TZ).date().isoformat()
    res = integ._notion("POST", f"databases/{CFG['notion']['tri_mails_database_id']}/query", {"page_size": 100, "filter": {"and": [
        {"property": "Statut", "select": {"equals": MAIL_A_DECIDER}},
        {"property": "Date événement", "date": {"before": aujourdhui}}]}})
    return [(p["id"], integ._valeur(p["properties"]["Mail"])) for p in res["results"]]


def _apercu_perimes():
    fiches = _perimes()
    if not fiches:
        raise ErreurOutil("Aucun mail périmé à ignorer.")
    liste = "\n".join(f"- {t or '(sans objet)'}" for _, t in fiches[:12]) + (f"\n… et {len(fiches) - 12} autres" if len(fiches) > 12 else "")
    return (f"Dans Notion, passer {len(fiches)} mails dont la date est dépassée de « {MAIL_A_DECIDER} » à « {MAIL_IGNORE} » :\n{liste}",
            {"page_ids": [i for i, _ in fiches]})


@outil("tri_mails_ignorer_perimes", "Ignore d'un coup les mails du tri dont la date d'événement est passée.",
       ecriture=True, apercu=_apercu_perimes, disponible=_a("tri_mails_database_id"))
def tri_mails_ignorer_perimes(page_ids: list) -> str:
    # Seules les fiches encore « À décider » et toujours périmées sont modifiées : rien d'autre ne bouge.
    encore = {i for i, _ in _perimes()}
    faits = 0
    for page_id in page_ids:
        if page_id in encore:
            integ._notion("PATCH", f"pages/{page_id}", {"properties": {"Statut": {"select": {"name": MAIL_IGNORE}}}})
            faits += 1
    return f"{faits} mail{'s' if faits > 1 else ''} périmé{'s' if faits > 1 else ''} passé{'s' if faits > 1 else ''} en « Ignoré »."
