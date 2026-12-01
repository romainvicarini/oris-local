"""Assistant de connexion : agenda Google (adresses iCal secrètes) et Notion (jeton d'intégration).

Les secrets sont saisis ici, écrits dans .env (jamais versionné), puis la connexion est testée.
Usage : CONFIGURER.cmd   (ou  python -m oris_local.configurer)
"""
from __future__ import annotations

import getpass
import json
import os
import re
from datetime import datetime, timedelta

from .config import CONFIG_PATH, ENV_PATH


def _ecrire_env(cle: str, valeur: str) -> None:
    lignes = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    lignes = [l for l in lignes if l.strip() and not l.startswith(cle + "=")] + [f"{cle}={valeur}"]
    ENV_PATH.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    os.environ[cle] = valeur


def agenda() -> None:
    print("\n=== Google Agenda (lecture seule) ===")
    print("Pour chaque agenda : calendar.google.com > Paramètres (roue dentée) > clic sur l'agenda dans la colonne de gauche >")
    print("« Intégrer l'agenda » > copie « Adresse secrète au format iCal » (elle finit par basic.ics).")
    urls = []
    while True:
        u = getpass.getpass(f"Adresse iCal n°{len(urls) + 1} (collage invisible ; Entrée vide pour finir) : ").strip()
        if not u:
            break
        if not u.startswith("https://calendar.google.com/") or not u.endswith(".ics"):
            print("  Ce n'est pas une adresse iCal Google (https://calendar.google.com/...ics) : ignorée.")
            continue
        urls.append(u)
        print("  ✔ reçue")
    if not urls:
        print("Agenda : rien de changé.")
        return
    _ecrire_env("ORIS_ICS_URLS", ";".join(urls))
    from . import integrations as integ
    from .timeparse import TZ
    demain = datetime.now(TZ).date() + timedelta(days=1)
    evs = integ.evenements_du_jour(demain)
    print(f"✔ {len(urls)} agenda(s) enregistré(s). Test : {len(evs)} événement(s) demain.")
    for e in evs[:8]:
        print("   -", "journée" if e.journee else e.debut.strftime("%H:%M"), e.titre)


def notion() -> None:
    print("\n=== Notion (tâches) ===")
    print("1) https://www.notion.so/profile/integrations > « Nouvelle intégration » > type Interne,")
    print("   nom « ORIS local », espace de travail de ta base de tâches > Enregistrer > copie le « Secret ».")
    print("2) Ouvre ta base de tâches dans Notion > ••• en haut à droite > Connexions > ajoute « ORIS local ».")
    jeton = getpass.getpass("Secret de l'intégration (collage invisible ; Entrée vide pour passer) : ").strip()
    if not jeton:
        print("Notion : rien de changé.")
        return
    lien = input("Lien de la base de tâches (••• > Copier le lien) : ").strip()
    m = re.search(r"([0-9a-f]{32})", lien.replace("-", ""))
    if not m:
        print("Lien non reconnu : il doit contenir l'identifiant à 32 caractères de la base.")
        return
    _ecrire_env("NOTION_TOKEN", jeton)
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    cfg.setdefault("notion", {})["tasks_database_id"] = m.group(1)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    from . import config, integrations as integ
    config.CFG["notion"]["tasks_database_id"] = m.group(1)
    try:
        s = integ._proprietes()
        ts = integ.taches_notion()
        print(f"✔ Notion connecté. Colonnes : titre « {s['titre']} », statut « {s['statut']} », échéance « {s['echeance']} ».")
        print(f"  {len(ts)} tâche(s) ouverte(s). Exemples : " + ", ".join(t.titre for t in ts[:5]))
    except Exception as e:  # noqa: BLE001
        print(f"✘ Échec ({type(e).__name__}). Vérifie que la base est partagée avec l'intégration (••• > Connexions).")
    # Bases en lecture seule : ORIS n'a aucun outil pour y écrire. Pour une vraie garantie côté Notion, crée
    # l'intégration avec la seule capacité « Lire le contenu » ou ne partage ces bases qu'en lecture.
    for cle, nom in (("tri_mails_database_id", "📬 Tri des mails — ORIS"), ("daily_hq_database_id", "Daily HQ BurstFlow")):
        lien = input(f"Lien de la base « {nom} » (lecture seule ; Entrée vide pour passer) : ").strip()
        m = re.search(r"([0-9a-f]{32})", lien.replace("-", ""))
        if not m:
            continue
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        cfg.setdefault("notion", {})[cle] = m.group(1)
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        try:
            print(f"  ✔ {nom} : {len(integ.lire_base(m.group(1), 5))} ligne(s) lue(s). Pense à ajouter la connexion « ORIS local » sur cette base.")
        except Exception as e:  # noqa: BLE001
            print(f"  ✘ {nom} : illisible ({type(e).__name__}). Ouvre la base > ••• > Connexions > ajoute « ORIS local ».")


SERVICES = (
    ("VERCEL_TOKEN", "Vercel (déploiements BurstFlow, lecture seule)"),
    ("RAILWAY_API_TOKEN", "Railway (services BurstFlow, lecture seule)"),
    ("SUPABASE_ACCESS_TOKEN", "Supabase (projets BurstFlow, lecture seule)"),
    ("GOOGLE_MAPS_API_KEY", "Google Maps / Routes (trafic et transports, plafonnés)"),
)


def services() -> None:
    print("\n=== Services BurstFlow et Maps ===")
    print("Colle chaque jeton quand on te le demande (rien ne s'affiche) ; Entrée vide pour passer celui-ci.")
    donnes = []
    for cle, nom in SERVICES:
        valeur = getpass.getpass(f"{nom}\n  {cle} : ").strip().strip('"\'')
        if not valeur:
            print("  — passé")
            continue
        _ecrire_env(cle, valeur)
        donnes.append(cle)
        print("  ✔ enregistré dans .env")
    if "GOOGLE_MAPS_API_KEY" in donnes:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        cfg.setdefault("trajets", {}).setdefault("google", {})["actif"] = True
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        print("  ✔ Maps activé (plafond ORIS : 20 appels par jour, 150 par mois)")
    print("\nTerminé : " + (", ".join(donnes) if donnes else "rien de changé") + ". Relance ORIS pour tout prendre en compte.")


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["services"]:
        services()
        input("Entrée pour fermer…")
        raise SystemExit
    agenda()
    notion()
    print("\nTerminé. Relance ORIS (ARRETER-ORIS puis ORIS) pour prendre en compte les changements.")
    input("Entrée pour fermer…")
