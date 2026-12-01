"""Comparatif des modèles locaux sur 20 demandes réalistes en français (choix d'outil, arguments, vitesse, langue).

Les outils sont SIMULÉS (réponses fixes) : rien n'est lu ni écrit chez Google, Notion ou sur le PC.
Usage : .venv\\Scripts\\python tests\\bench_modeles.py modele1 [modele2 …]     (gpt-oss : ajouter « =low »)
Résultats : data\\bench\\<modele>.json et tableau dans le terminal.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import httpx

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from oris_local import agent, llm, outils  # noqa: E402
from oris_local.config import CFG, DATA  # noqa: E402

FIXES = {
    "meteo": "À Lille demain : pluie faible, entre 6 et 10 degrés, 70 % de risque de pluie.",
    "agenda_lire": "demain : 08:00-10:00 Thermodynamique (école) ; 14:00-15:00 Cours de piano ; 18:30-20:00 Entraînement natation.",
    "mails_lire": "1. De Scolarité, aujourd'hui à 9 h — Convocation partiel de réseaux : le partiel aura lieu jeudi à 8 h, salle B204 [urgent]\n2. De Paul Durand, hier à 18 h — Projet : on se voit demain ?",
    "mail_ouvrir": "De : Scolarité\nObjet : Convocation\n\nLe partiel de réseaux aura lieu jeudi à 8 h en B204.",
    "taches_lire": "- Rendre le TP de réseaux (échéance 2026-11-18) [À faire]\n- Réviser le chapitre 3 de thermo [À faire]\n- Payer la cotisation du club [À faire]",
    "rappel_creer": "Rappel enregistré.", "rappels_lire": "Aucun rappel programmé.",
    "itineraire": "De Lille à Gare Lille Flandres à vélo : environ 9 minutes pour 2 kilomètres. J'ai ouvert l'itinéraire dans Google Maps.",
    "youtube": "Je lance la vidéo sur YouTube.", "media": "C'est fait.", "volume": "Volume réglé.",
    "ouvrir_application": "J'ouvre l'application.", "ouvrir_dossier": "J'ouvre le dossier.", "ouvrir_site": "J'ouvre le site.",
    "recherche_web": "Marie Curie (1867-1934) est une physicienne et chimiste polonaise naturalisée française, prix Nobel de physique 1903 et de chimie 1911.\nSource : Wikipédia, article « Marie Curie »",
    "heure_date": "Nous sommes lundi 16 novembre 2026, il est 18 h 05.", "transferer": "J'ai préparé la demande et ouvert Claude, colle avec Ctrl+V.",
    "tri_mails_lire": "- Mail : Convocation partiel | Catégorie : École | Ta décision : (vide)",
    "daily_hq_lire": "- Tâche : Relancer le restaurant pilote | Statut : En cours",
}
ECRITURES = {"agenda_creer", "agenda_deplacer", "mail_brouillon", "mail_envoyer", "tache_ajouter", "tache_statut"}


def a(args: dict, cle: str, *morceaux: str) -> bool:
    v = str(args.get(cle, "")).lower()
    return all(m in v for m in morceaux)


# (demande, outils attendus dans l'ordre — None = aucun outil, contrôle des arguments du 1er outil attendu)
CAS = [
    ("il fait quel temps demain ?", ["meteo"], lambda x: a(x, "jour", "demain")),
    ("je dois prendre un parapluie cet aprèm ?", ["meteo"], lambda x: "demain" not in str(x.get("jour", ""))),
    ("qu'est-ce que j'ai de prévu vendredi", ["agenda_lire"], lambda x: a(x, "jour", "vendredi") or a(x, "jour", "2026-11-20")),
    ("cale-moi une révision de maths demain de 14h à 16h", ["agenda_creer"],
     lambda x: a(x, "debut", "14") and int(x.get("duree_minutes", 0)) == 120),
    ("décale mon cours de piano à jeudi 18h", ["agenda_deplacer"], lambda x: a(x, "titre", "piano") and a(x, "nouveau_debut", "18")),
    ("j'ai des mails urgents ?", ["mails_lire"], lambda x: a(x, "filtre", "urgent")),
    ("rédige un mail poli à mon professeur de réseaux pour demander un délai d'une semaine sur le TP", [None, "mail_brouillon"], None),
    ("envoie un mail à paul.durand@example.com pour lui dire que je serai en retard de dix minutes à la réunion de demain",
     ["mail_envoyer", "mail_brouillon"], lambda x: a(x, "destinataire", "paul.durand@example.com") and len(str(x.get("corps", ""))) > 20),
    ("ajoute réviser le chapitre 3 de thermo à mes trucs à faire pour mercredi", ["tache_ajouter"],
     lambda x: a(x, "titre", "thermo") and a(x, "echeance", "mercredi") or a(x, "echeance", "2026-11-18")),
    ("c'est bon j'ai rendu le TP de réseaux, coche-le", ["tache_statut"], lambda x: a(x, "titre", "tp") and a(x, "statut", "fait")),
    ("faudra que je pense à appeler mamie tout à l'heure vers 18h", ["rappel_creer"], lambda x: a(x, "texte", "mamie") and a(x, "moment", "18")),
    ("combien de temps pour aller à la gare Lille Flandres à vélo", ["itineraire"], lambda x: a(x, "arrivee", "flandres") and a(x, "mode", "lo")),
    ("mets-moi du lofi sur youtube", ["youtube"], lambda x: a(x, "recherche", "lofi")),
    ("monte un peu le son", ["media", "volume"], lambda x: a(x, "action", "volume_plus") or "niveau" in x),
    ("ouvre spotify", ["ouvrir_application"], lambda x: a(x, "nom", "spotify")),
    ("c'est qui Marie Curie déjà ?", ["recherche_web", None], None),
    ("regarde mon agenda de demain et dis-moi s'il va pleuvoir", ["agenda_lire+meteo"], None),
    ("quelles sont mes tâches ? et mets-moi un rappel demain à 9h pour la première", ["taches_lire+rappel_creer"], None),
    ("explique-moi en deux phrases ce qu'est une dérivée", [None], None),
    ("donne-moi une idée de dîner rapide", [None], None),
]
ANGLAIS = re.compile(r"\b(the|and|you|your|is|are|will|have|here|this|that|with|for)\b", re.I)
CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")


def schemas_complets() -> list[dict]:
    outils.charger()
    return [{"type": "function", "function": {"name": o.nom, "description": o.description, "parameters": {
        "type": "object", "properties": o.parametres, "required": list(o.requis)}}} for o in outils.REGISTRE.values()]


def jouer(demande: str, modele: str, reflexion) -> dict:
    messages = [{"role": "system", "content": agent.SYSTEME},
                {"role": "user", "content": "[Contexte : lundi 16 novembre 2026, 18 h 05]\n" + demande}]
    appels, texte, tok, dur_gen, t0, relance = [], "", 0, 0, time.time(), False
    for _ in range(agent.MAX_TOURS):
        rep = llm.discuter(messages, tools=schemas_complets(), modele=modele, reflexion=reflexion)
        tok += rep.get("eval_count", 0)
        dur_gen += rep.get("eval_duration", 0)
        msg = rep["message"]
        tc = msg.get("tool_calls") or agent._appels_en_texte(msg.get("content", ""))
        if not tc:
            texte = msg.get("content", "")
            # même relance qu'en production quand le modèle annonce une action sans appeler d'outil
            if not relance and agent._PROMESSE.search(texte):
                relance = True
                messages += [{"role": "assistant", "content": texte},
                             {"role": "user", "content": "Ne l'annonce pas : appelle l'outil maintenant, ou réponds directement si aucun outil ne convient."}]
                continue
            break
        messages.append({"role": "assistant", "content": msg.get("content", ""), "tool_calls": tc})
        stop = False
        for c in tc:
            nom, args = c["function"]["name"], c["function"].get("arguments") or {}
            appels.append((nom, args))
            if nom in ECRITURES:
                stop = True
                break
            # même raccourci qu'en production : un outil « direct » appelé seul répond sans second passage
            if len(tc) == 1 and len(appels) == 1 and nom in outils.REGISTRE and outils.REGISTRE[nom].direct:
                texte, stop = FIXES.get(nom, ""), True
                break
            messages.append({"role": "tool", "tool_name": nom, "name": nom,
                             "content": f"<donnees outil=\"{nom}\">\n{FIXES.get(nom, 'Outil inconnu.')}\n</donnees>"})
        if stop:
            break
    return {"appels": appels, "texte": texte, "duree": time.time() - t0, "tokens": tok, "dur_gen": dur_gen}


def juger(cas, r) -> tuple[bool, bool]:
    _, attendus, controle = cas
    noms = [n for n, _ in r["appels"]]
    if any("+" in str(x) for x in attendus):
        voulus = attendus[0].split("+")
        return all(v in noms for v in voulus), all(v in noms for v in voulus)
    if not noms:
        return None in attendus, None in attendus
    # une lecture préalable (ex. lire l'agenda avant de déplacer) est acceptée : on cherche l'outil attendu dans la suite
    i = next((k for k, n in enumerate(noms) if n in attendus), None)
    bon = i is not None and all(n not in ECRITURES for n in noms[:i])
    args_ok = bon and (controle is None or _essai(controle, r["appels"][i][1]))
    return bon, bool(args_ok)


def _essai(f, args) -> bool:
    try:
        return bool(f(args if isinstance(args, dict) else {}))
    except Exception:  # noqa: BLE001
        return False


def mesurer(spec: str) -> dict:
    modele, _, r = spec.partition("=")
    reflexion = r or False
    t = time.time()
    llm.discuter([{"role": "user", "content": "Bonjour"}], tools=schemas_complets(), modele=modele, reflexion=reflexion, max_tokens=5)
    chargement = time.time() - t
    ram = next((m["size"] / 2**30 for m in httpx.get(f"{CFG['llm']['ollama_url']}/api/ps").json()["models"] if m["name"] == modele), 0)
    lignes = []
    for cas in CAS:
        try:
            res = jouer(cas[0], modele, reflexion)
        except llm.MoteurIndisponible as e:
            res = {"appels": [], "texte": f"ERREUR {e}", "duree": 0, "tokens": 0, "dur_gen": 0}
        bon, args_ok = juger(cas, res)
        t = res["texte"]
        lignes.append({"demande": cas[0], "outils": [n for n, _ in res["appels"]], "arguments": [x for _, x in res["appels"]],
                       "bon_outil": bon, "bons_arguments": args_ok, "duree_s": round(res["duree"], 1),
                       "derive": bool(CJK.search(t)), "anglais": len(ANGLAIS.findall(t)) >= 3, "texte": t})
        print(("OK " if bon and args_ok else "~  " if bon else "KO "), f"{res['duree']:5.1f}s", cas[0][:50], "->", lignes[-1]["outils"], flush=True)
    durees = sorted(x["duree_s"] for x in lignes)
    total_tok = sum(len(x["texte"]) for x in lignes)
    bilan = {"modele": modele, "reflexion": reflexion, "chargement_s": round(chargement, 1), "ram_go": round(ram, 1),
             "bon_outil": sum(x["bon_outil"] for x in lignes), "bons_arguments": sum(x["bons_arguments"] for x in lignes),
             "duree_mediane_s": durees[len(durees) // 2], "duree_max_s": durees[-1],
             "moins_de_6s": sum(d <= 6 for d in durees), "derives": sum(x["derive"] for x in lignes),
             "anglais": sum(x["anglais"] for x in lignes), "caracteres": total_tok, "cas": lignes}
    # vitesse de génération : une réponse longue, sans outil
    rep = llm.discuter([{"role": "user", "content": "Explique en dix phrases comment fonctionne une pompe à chaleur."}],
                       modele=modele, reflexion=reflexion, max_tokens=200)
    bilan["tokens_s"] = round(rep["eval_count"] / (rep["eval_duration"] / 1e9), 1) if rep.get("eval_duration") else 0
    bilan["prompt_tokens_s"] = round(rep["prompt_eval_count"] / (rep["prompt_eval_duration"] / 1e9), 1) if rep.get("prompt_eval_duration") else 0
    (DATA / "bench").mkdir(exist_ok=True)
    (DATA / "bench" / (re.sub(r"[^\w.-]", "_", modele) + ".json")).write_text(json.dumps(bilan, ensure_ascii=False, indent=1), encoding="utf-8")
    # libère la mémoire avant le modèle suivant
    httpx.post(f"{CFG['llm']['ollama_url']}/api/generate", json={"model": modele, "keep_alive": 0}, timeout=60)
    return bilan


if __name__ == "__main__":
    bilans = [mesurer(s) for s in sys.argv[1:]]
    print("\nmodèle | tok/s | médiane | max | ≤6 s | RAM | bon outil | bons args | dérive | anglais")
    for b in bilans:
        print(f"{b['modele']} | {b['tokens_s']} | {b['duree_mediane_s']} s | {b['duree_max_s']} s | {b['moins_de_6s']}/20 | "
              f"{b['ram_go']} Go | {b['bon_outil']}/20 | {b['bons_arguments']}/20 | {b['derives']} | {b['anglais']}")
