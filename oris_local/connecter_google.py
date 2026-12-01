"""Connexion de Google Agenda et Gmail à ORIS (une fois). Usage : CONNECTER-GOOGLE.cmd

Ouvre l'écran de consentement Google dans le navigateur, enregistre le jeton dans data/google_token.json,
puis vérifie l'accès. Aucun secret n'est affiché.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from . import google_api as g
from .timeparse import TZ

AIDE = """
=== Avant de cliquer ===
ORIS demande les autorisations suivantes :
  - créer et gérer ses propres salles Google Meet (activer Google Meet REST API dans le projet du client OAuth)
  - voir et modifier les ÉVÉNEMENTS de tes agendas (pas les agendas eux-mêmes)
  - voir la liste de tes agendas
  - lire tes mails Gmail
  - créer des brouillons et envoyer des mails (ORIS te montre toujours le texte et attend ton « oui »)
Il ne peut ni supprimer, ni archiver, ni étiqueter un mail : cette permission n'est pas demandée.

Si Google affiche « Google n'a pas validé cette application » : clique « Paramètres avancés » puis
« Accéder à … (non sécurisé) ». C'est normal pour une application personnelle.

Si Google affiche « Accès bloqué » ou « erreur 403 access_denied » : l'application est en mode Test et ton
adresse n'est pas dans les testeurs. Va sur https://console.cloud.google.com/auth/audience (projet du client OAuth),
puis soit ajoute ton adresse dans « Utilisateurs de test », soit clique « Publier l'application ».

IMPORTANT, mode Test : le jeton expire au bout de 7 jours et il faudra relancer ce script chaque semaine.
Pour l'éviter : même page > « Publier l'application » > Confirmer (statut « En production »). Aucune validation
Google n'est nécessaire pour ton seul usage ; l'écran « application non validée » restera, c'est tout.
"""


def main() -> None:
    if not g.CLIENT.exists():
        print(f"Fichier client OAuth absent : {g.CLIENT}")
        return
    print(AIDE)
    input("Entrée pour ouvrir le navigateur (tu as 5 minutes pour accepter)…")
    try:
        g.consentir()
    except Exception as e:  # noqa: BLE001
        print(f"\n✘ Connexion non terminée : {e}")
        return
    print("\n✔ Consentement enregistré. Vérification…")
    manquantes = [p.rsplit("/", 1)[-1] for p in g.PORTEES if p not in g.portees_accordees()]
    if manquantes:
        print("  ⚠ Autorisations non cochées : " + ", ".join(manquantes) + " (les fonctions correspondantes seront indisponibles).")
    try:
        ags = g.agendas()
        demain = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        evs = g.evenements(demain, demain + timedelta(days=1))
        print(f"  ✔ Agenda : {len(ags)} agenda(s) ({', '.join(a['nom'] for a in ags[:6])}), {len(evs)} événement(s) demain.")
    except Exception as e:  # noqa: BLE001
        print(f"  ✘ Agenda : {e}\n    Si le message parle d'API désactivée : https://console.cloud.google.com/apis/library/calendar-json.googleapis.com > Activer")
    try:
        profil = g._api("GET", f"{g.GM}/profile")
        print(f"  ✔ Gmail : {profil.get('emailAddress')}, {len(g.mails('is:unread in:inbox', 10))} mail(s) non lu(s) récents.")
    except Exception as e:  # noqa: BLE001
        print(f"  ✘ Gmail : {e}\n    Si le message parle d'API désactivée : https://console.cloud.google.com/apis/library/gmail.googleapis.com > Activer")
    print("\nRelance ORIS (ARRETER-ORIS puis ORIS) : la pastille « Google » doit passer au vert.")


if __name__ == "__main__":
    main()
    input("Entrée pour fermer…")
