"""Configuration ORIS local : config.json (réglages) + .env (secrets)."""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

RACINE = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("ORIS_DATA") or RACINE / "data")   # ORIS_DATA : dossier jetable pour les tests hors ligne
DATA.mkdir(exist_ok=True)
(DATA / "audio").mkdir(exist_ok=True)
(DATA / "logs").mkdir(exist_ok=True)

ENV_PATH = RACINE / ".env"
CONFIG_PATH = RACINE / "config.json"

DEFAUTS: dict = {
    "fuseau": "Europe/Paris",
    "port": 8790,
    "llm": {
        # retenu le 2026-11-17 après comparatif (tests/bench_modeles.py, résultats dans LIVRAISON.md)
        "local_model": "qwen3:30b-a3b-instruct-2507-q4_K_M",
        "reflexion": False,
        "ollama_url": "http://127.0.0.1:11434",
        # moteur cloud : "aucun" | "claude_code" (CLI, inclus dans l'abonnement) | "anthropic_api" (payant)
        "cloud": "aucun",
        # plafond mensuel GLOBAL des API payantes (Anthropic + OpenAI) ; 0 = coupé
        "budget_mensuel_eur": 10.0,
        "alerte_budget": 0.8,
        "anthropic_model": "claude-haiku-5-5",
        "openai_model": "gpt-5-mini",
        # API payante préférée quand une clé existe : "anthropic" | "openai"
        "payant": "anthropic",
        # API gratuite (compatible OpenAI), questions générales uniquement : {"url", "modele"} + ORIS_GRATUIT_API_KEY
        "gratuit": {"url": "", "modele": ""},
        # mode transfert (0 €) : prompt copié + ouverture de Claude / ChatGPT / Claude Code
        "transfert": {"actif": True, "cible": "claude",
                      "dossiers": {"oris": str(RACINE), "projets": str(Path.home() / "projets")}},
        "outils": True,
        "num_ctx": 8192,
    },
    "voix": {
        "stt_model": "small",
        "tts_voice": "fr_FR-siwis-medium",
        "tts_vitesse": 1.3,
        "parler_les_rappels": True,
        "raccourci": "ctrl+alt+o",
        "mot_activation": False,      # écoute locale du mot « ORIS » (Vosk), coupée en mode discret
        "seuil_activation": 0.85,
        "vocabulaire": [],            # mots propres à Romain, donnés à Whisper pour mieux les reconnaître
    },
    "agenda": {"ics_urls": [], "cache_minutes": 5},
    # Google (OAuth « application de bureau ») : agenda où ORIS crée les événements, agendas lus ([] = tous)
    "google": {"agenda_ecriture": "primary", "agendas_lus": [], "compte_gmail": ""},
    "notion": {"tasks_database_id": "", "titre": "", "statut": "", "echeance": "",
               "statuts_finis": ["Fait", "Terminé", "Done"],
               # bases en LECTURE SEULE (identifiants à 32 caractères)
               "tri_mails_database_id": "", "daily_hq_database_id": ""},
    # rédaction des mails : "outlook" (web, compte de l'école, ouvert dans Chrome) ou "gmail" ; lecture : toujours Gmail
    "mail": {"client": "outlook_app", "outlook_hote": "outlook.office.com"},   # "outlook_app" | "outlook_web" | "gmail"
    # BurstFlow et tâches : terminal "powershell" ou "cmd" ; claude_code=True lance `claude` dans le terminal du code
    "burstflow": {"dossier": str(Path.home() / "Documents" / "Business"), "terminal": "powershell",
                  "nouveau_bureau": True, "claude_code": False},
    # veilles : tâches Notion à échéance (contrôle toutes les 30 min) et rappel + fiche avant un cours (0 = coupé)
    "veille": {"taches": True, "rappel_cours_minutes": 30},
    "meteo": {"ville": "Lille", "latitude": 50.6292, "longitude": 3.0573},
    # trajets : OpenStreetMap gratuit par défaut ; API Google Routes (trafic, transports) seulement si `actif` et
    # GOOGLE_MAPS_API_KEY dans .env, avec plafonds d'appels locaux (offre gratuite Google : milliers d'appels par mois)
    "trajets": {"depart": "Lille", "google": {"actif": False, "max_par_jour": 20, "max_par_mois": 150}},
    "pc": {
        "eleves_whatsapp": {},
        # liste blanche : nom dit à voix haute -> cible lancée (jamais de commande libre)
        "applications": {"spotify": "spotify:", "chrome": "chrome", "edge": "msedge", "notion": "notion:",
                         "explorateur": "explorer", "calculatrice": "calc", "bloc-notes": "notepad",
                         "vs code": "code", "paramètres": "ms-settings:", "whatsapp": "whatsapp:",
                         "word": "winword", "excel": "excel", "powerpoint": "powerpnt", "outlook": "outlook",
                         "teams": "msteams:", "discord": "discord:"},
        "dossiers": {"documents": "~\\Documents", "téléchargements": "~\\Downloads", "bureau": "~\\Desktop",
                     "images": "~\\Pictures", "musique": "~\\Music", "vidéos": "~\\Videos", "projets": "~\\projets"},
    },
    "briefing": {"actif": False, "heure": "07:30"},
    # musique : lien Spotify (application ouverte, volume Windows monté par paliers) ou fichier audio local
    # mode "adaptatif" : heure calculée chaque jour d'après l'agenda (heure = secours) ; "fixe" : toujours `heure`
    "reveil": {"actif": False, "mode": "adaptatif", "heure": "07:00", "marge_minutes": 60, "heure_sans_cours": "08:30",
               "plus_tot": "06:00", "plus_tard": "10:00", "heure_question": "21:15",
               "fichier_musique": "", "spotify": "", "volume_cible": 0.6,
               "volume_depart": 0.1, "montee_secondes": 60,
               "duree_musique_secondes": 90},
    # pont gestes : caméra éteinte tant que tu ne l'actives pas ; Python et code du prototype de miroir (lecture seule)
    "camera": {"index": 0, "miroir": str(Path.home() / "projets" / "smart_mirror"),
               "python": str(Path.home() / "projets" / "smart_mirror" / "venv" / "Scripts" / "python.exe")},
    "silence": {"debut": "22:30", "fin": "07:00"},
    # déclencheur d'ouverture (`python -m oris_local.declencheur`) : fiche ou brouillon au début d'un événement
    "declencheur": {
        "preparation_minutes": 2, "periode_secondes": 60, "tolerance_minutes": 5, "rattrapage_minutes": 60,
        # cours donnés en visio : élève (minuscules) -> numéro WhatsApp +33…, à mettre dans config.json
        "cours_visio": {},
        "cours_visio_avance_minutes": 5,   # la visio part avant l'heure du cours (demande du 2026-11-30)
        # ne pas déranger : la nuit (jours 0 = lundi) + activités physiques ou dehors de l'agenda principal.
        # « Sommeil » n'est pas dans les titres : c'est le créneau qui fixe la nuit pour ORIS.
        "creneaux": [{"jours": [0, 1, 2, 3, 4, 5, 6], "debut": "23:30", "fin": "06:30"}],
        "titres_ne_pas_deranger": [r"^\W*sieste\b", r"^\W*rugby\s*\W\s*(entraînement|match)",
                                   r"^\W*(entraînement|match)\b", r"^\W*IM\s*·",
                                   r"^\W*(footing|jogging|running|courses?|natation|piscine|v[ée]lo|trail|muscu\w*|sport|"
                                   r"salle de sport|randonn[ée]e)\b",
                                   r"^\W*(cours|maths?|soutien)\b.*\bcamille\b"],
        # l'agenda est la seule source (2026-11-29) : les tâches Notion servent au suivi, pas aux ouvertures
        "taches_notion": False, "responsable": "Romain",   # si activé : Responsable vide ou contenant ce nom
        # fiches de révision : index local écrit par le skill maj-cours (lecture seule)
        "index_cours": "",
        # facultatif : lecture des bases de cours (autre espace Notion), jeton NOTION_COURS_TOKEN dans .env
        "bases_cours": {"matieres": "", "chapitres": ""},
        # pages Notion des matières : {"Nom de la matière": "identifiant de page"}
        "pages_matieres": {},
        "alias_matieres": {},
        # mails : "claude_code" (abonnement, 0 €) ou "anthropic_api" (clé et budget requis)
        "moteur_mail": "claude_code",
        "signatures": {"rugby": "Respectueusement,\nRomain Vicarini\nResponsable de l'équipe de rugby",
                       "ecole": "Respectueusement,\nRomain Vicarini", "perso": "Romain"},
        # compte d'Outlook classique où ranger le brouillon (fragment de l'adresse)
        "comptes_brouillon": {"rugby": "", "ecole": "", "perso": ""},
        "proches": ["papa", "maman"],
        # brouillon enregistré dans Outlook classique : seulement avec ton accord
        "brouillon_outlook_autorise": False,
        "applications_mac": {"notion": "Notion", "outlook": "Microsoft Outlook", "spotify": "Spotify",
                             "chrome": "Google Chrome", "teams": "Microsoft Teams"},
    },
    # pont Telegram : jeton et identifiant dans .env ; sans eux (ou sans accord), il ne démarre pas
    "telegram": {"actif": True},
}


def _fusion(base: dict, ajout: dict) -> dict:
    out = dict(base)
    for k, v in ajout.items():
        out[k] = _fusion(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def charger() -> dict:
    load_dotenv(ENV_PATH)
    cfg = DEFAUTS
    if CONFIG_PATH.exists():
        cfg = _fusion(DEFAUTS, json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    else:
        CONFIG_PATH.write_text(json.dumps(DEFAUTS, indent=2, ensure_ascii=False), encoding="utf-8")
    return cfg


def jeton_api() -> str:
    """Jeton qui protège l'API locale ; généré au premier lancement."""
    load_dotenv(ENV_PATH)
    tok = os.getenv("ORIS_LOCAL_TOKEN")
    if not tok:
        tok = secrets.token_urlsafe(24)
        with ENV_PATH.open("a", encoding="utf-8") as f:
            f.write(f"\nORIS_LOCAL_TOKEN={tok}\n")
        os.environ["ORIS_LOCAL_TOKEN"] = tok
    return tok


CFG = charger()
