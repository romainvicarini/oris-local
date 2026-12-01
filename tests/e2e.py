"""Tests de bout en bout contre un serveur ORIS lancé sur 127.0.0.1:8790.

Usage : .venv\\Scripts\\python tests\\e2e.py [securite texte voix declenchement]
"""
from __future__ import annotations

import sys
import os
import time
from pathlib import Path

import httpx

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
JETON = next(l.split("=", 1)[1].strip() for l in (RACINE / ".env").read_text().splitlines() if l.startswith("ORIS_LOCAL_TOKEN="))
# x-oris-simulation : pendant les tests, ORIS n'ouvre aucun navigateur, n'appuie sur aucune touche, n'appelle aucun cloud.
PORT = int(os.getenv("ORIS_TEST_PORT", "8790"))
BASE = f"http://127.0.0.1:{PORT}"
C = httpx.Client(base_url=BASE, headers={"x-oris-token": JETON, "x-oris-simulation": "1"}, timeout=300)
RESULTATS: list[tuple[str, bool, str]] = []
DISCRET = C.get("/api/etat").json().get("mode", {}).get("discret", False)


def verifier(nom: str, ok: bool, detail: str = "") -> None:
    RESULTATS.append((nom, ok, detail))
    print(("OK   " if ok else "ÉCHEC"), nom, "—", detail[:220])


def chat(texte: str, voix: bool = False) -> dict:
    t = time.time()
    r = C.post("/api/chat", json={"texte": texte, "voix": voix}).json()
    r["_duree"] = round(time.time() - t, 1)
    return r


def securite():
    verifier("refus sans jeton", httpx.post(BASE + "/api/chat", json={"texte": "x"}).status_code == 401)
    verifier("refus mauvais jeton", httpx.get(BASE + "/api/etat", headers={"x-oris-token": "faux"}).status_code == 401)
    verifier("audio : nom invalide refusé", C.get("/api/audio/..%2F.env").status_code == 404)


def texte():
    r = chat("ORIS, rappelle-moi d'appeler Paul demain à 14 h", voix=True)
    verifier("rappel demain 14 h", r["intention"] == "rappel.cree" and "T14:00" in r["donnees"]["echeance"], r["texte"])
    if DISCRET:
        verifier("mode discret : aucune réponse audio", r["audio"] is None, str(r["audio"]))
    else:
        verifier("réponse audio générée", bool(r["audio"]) and C.get(r["audio"]).status_code == 200, str(r["audio"]))
    rs = C.get("/api/rappels").json()
    verifier("rappel présent en base", any(x["texte"] == "appeler Paul" and x["statut"] == "en_attente" for x in rs))
    r = chat("rappelle-moi de sortir le linge")
    r2 = chat("ce soir à 21h")
    verifier("question « pour quand ? » puis réponse", r["intention"] == "rappel.question" and r2["intention"] == "rappel.cree", r2["texte"])
    r = chat("Ajoute acheter du dentifrice à mes tâches")
    if r["intention"] == "confirmation.demande":   # Notion branché : écriture externe, donc confirmation
        cid = r["donnees"]["confirmation"]["id"]
        refus = C.post(f"/api/confirmations/{cid}/refuser").json()
        verifier("ajout tâche Notion : confirmation demandée, puis refusée par le test (rien écrit)", refus["ok"], r["texte"])
    else:
        verifier("ajout tâche (liste locale)", r["intention"] == "tache.ajout", r["texte"])
    r = chat("Retiens que je préfère réviser le matin")
    verifier("mémoire : ajout", r["intention"] == "memoire.ajout", r["texte"])
    r = chat("qu'est-ce que j'ai à faire demain ?")
    verifier("résumé de demain", r["intention"] == "agenda" and "appeler Paul" in r["texte"], r["texte"])
    r = chat("Salut ORIS, donne-moi une idée de dîner rapide")
    import re
    propre = not re.search(r"[぀-ヿ㐀-鿿가-힯]", r["texte"])
    verifier("conversation locale (français, sans dérive)", r["moteur"] == "local" and len(r["texte"]) > 20 and propre,
             f"{r['_duree']} s — {r['texte']}")
    # v2 : « demande à Claude » passe par Claude Code sans écran (abonnement, 0 €), simulé pendant les tests ;
    # si `llm.cloud` vaut "aucun" et que le transfert est coupé, c'est toujours le repli local annoncé.
    r = chat("demande à Claude combien font 17 fois 23")
    verifier("« demande à Claude » -> Claude Code simulé, ou repli local annoncé",
             (r["moteur"] == "claude_code" and "simulation" in r["texte"]) or r["moteur"] == "transfert"
             or (r["moteur"] == "local" and "pas autorisé" in r["texte"]), f"{r['moteur']} — {r['texte']}")
    r = chat("prépare un mail pour mon professeur pour lui demander un délai sur le TP de réseaux")
    verifier("brouillon de mail (jamais envoyé)", r["intention"] == "mail.brouillon" and "Objet" in r["details"], r["details"][:120])
    e = C.get("/api/etat").json()
    verifier("aucune dépense cloud", e["cloud"]["depense_mois_eur"] == 0.0, str(e["cloud"]))
    nettoyer()


TEXTES_TEST = ("appeler Paul", "sortir le linge", "boire de l'eau", "tester ORIS")


def nettoyer():
    """Les tests tournent sur la vraie base : on annule les rappels et on retire les souvenirs qu'ils ont créés."""
    for r in C.get("/api/rappels").json():
        if r["statut"] == "en_attente" and r["texte"] in TEXTES_TEST:
            C.delete(f"/api/rappels/{r['id']}")
    for m in C.get("/api/memoire").json():
        if m["contenu"] == "je préfère réviser le matin":
            C.delete(f"/api/memoire/{m['id']}")


def outils():
    """ORIS v2 : règles fixes, outils appelés par le modèle local, transfert, confirmations, réveil (actions simulées)."""
    r = chat("quel temps fait-il demain ?")
    verifier("météo réelle (Open-Meteo) par règle fixe", r["intention"] == "meteo" and r["moteur"] == "regles" and "Lille" in r["texte"],
             f"{r['_duree']} s — {r['texte']}")
    r = chat("monte le son")
    verifier("PC : volume (simulé)", r["intention"] == "outil.media", r["texte"])
    r = chat("mets du lofi sur youtube")
    verifier("PC : YouTube (simulé)", r["intention"] == "outil.youtube", r["texte"])
    r = chat("combien j'ai dépensé ce mois-ci ?")
    verifier("dépenses du mois", r["intention"] == "depenses" and "euros" in r["texte"], r["texte"])
    r = chat("demande à ChatGPT de m'écrire un plan détaillé de révision pour mes partiels")
    verifier("transfert vers ChatGPT (simulé : rien n'est ouvert)", r["intention"] == "transfert.chatgpt" and "partiels" in r["details"], r["texte"])
    r = chat("combien de temps pour aller à la gare Lille Flandres à vélo ?")
    verifier("modèle local -> outil itinéraire (OSRM réel)", r["moteur"] == "local" and r["intention"] == "outil.itineraire" and "minutes" in r["texte"],
             f"{r['_duree']} s — {r['intention']} — {r['texte']}")
    r = chat("explique-moi en deux phrases ce qu'est une dérivée")
    verifier("modèle local : réponse directe sans outil", r["moteur"] == "local" and r["intention"] == "conversation" and len(r["texte"]) > 40,
             f"{r['_duree']} s — {r['texte']}")
    e = C.get("/api/etat").json()
    verifier("état : Google, transfert, réveil, gestes exposés", {"google", "transfert", "reveil", "gestes"} <= set(e), str(sorted(e)))
    verifier("réveil : état exposé (actif ou non, heure réglée)", isinstance(e["reveil"]["actif"], bool) and bool(e["reveil"]["heure"]))
    verifier("aucune confirmation fantôme", C.post("/api/confirmations/999999/confirmer").json()["ok"] is False)
    if not e["reveil"]["musique"]:
        r = C.post("/api/reveil/test").json()
        verifier("réveil sans musique choisie : refus clair", r["ok"] is False and "musique" in r["texte"].lower(), r["texte"])
    verifier("écoute par geste : refus sans jeton", httpx.post(BASE + "/api/ecouter").status_code == 401)
    verifier("aucune dépense cloud après les tests", C.get("/api/etat").json()["cloud"]["depense_mois_eur"] == 0.0)


def voix():
    from oris_local import voice
    wav = voice.synthetiser("ORIS, rappelle-moi de boire de l'eau dans 2 heures.")
    t = time.time()
    r = C.post("/api/voice", files={"audio": ("voix.wav", wav.read_bytes(), "audio/wav")}).json()
    verifier("entrée vocale -> rappel", r["intention"] == "rappel.cree", f"{round(time.time() - t, 1)} s — « {r['transcription']} » -> {r['texte']}")
    verifier("réponse vocale (aucune en mode discret)", (r["audio"] is None) if DISCRET else bool(r["audio"]))
    nettoyer()


def declenchement():
    r = chat("rappelle-moi de tester ORIS dans 1 minute")
    rid = r["donnees"]["id"]
    n0 = max([x["id"] for x in C.get("/api/notifs").json()] or [0])
    ns: list = []
    fin = time.time() + 100
    while time.time() < fin and not ns:
        try:
            ns = [x for x in C.get(f"/api/notifs?depuis={n0}").json() if "tester ORIS" in x["texte"]]
        except httpx.TransportError:  # coupure locale ponctuelle : on réessaie
            pass
        time.sleep(5)
    statut = next(x["statut"] for x in C.get("/api/rappels").json() if x["id"] == rid)
    verifier("rappel déclenché à l'heure", bool(ns) and statut == "envoye", f"statut={statut}")


def dictee():
    """Moteur partagé et rédaction avec le vrai Whisper et le vrai modèle local. Audio de test : voix Piper d'ORIS.
    Écrit dans la vraie bibliothèque avec des mots « Zz… » qu'il efface ensuite ; n'envoie rien (mode simulation, sans adresse)."""
    import re
    from oris_local import voice
    mail_dit = ("Fais un mail à mon prof, euh, en gros j'ai avancé sur le dossier mais il me manque son retour sur la deuxième "
                "partie, demande-lui si on peut se voir jeudi, enfin vendredi plutôt. Fais simple, on se tutoie.")
    audios = {}
    for nom, phrase in {"dictee": "Envoie un mail à Paul. Rappelle-moi de boire de l'eau demain à midi.", "mail": mail_dit}.items():
        audios[nom] = voice.synthetiser(phrase).read_bytes()
    moteur = C.get("/api/moteur").json()
    verifier("moteur partagé prêt (un seul modèle chargé dans ORIS)", moteur["pret"] and moteur["modele"] == "large-v3-turbo", str(moteur))
    rappels0 = len(C.get("/api/rappels").json())
    t = time.time()
    r = C.post("/api/dictee?langue=fr", files={"audio": ("d.wav", audios["dictee"], "audio/wav")}).json()
    verifier("dictée Murmure : « envoie un mail » reste du texte", "mail" in r["texte"].lower() and "paul" in r["texte"].lower(), r["texte"])
    verifier("dictée Murmure : aucun rappel créé, aucune confirmation, rien exécuté",
             len(C.get("/api/rappels").json()) == rappels0 and not C.get("/api/confirmation").json(), r["texte"])
    verifier("dictée : durée raisonnable", time.time() - t < 30, f"{time.time() - t:.1f} s")
    voc = C.post("/api/voice", files={"audio": ("m.wav", audios["mail"], "audio/wav")}).json()
    d = voc.get("details", "")
    verifier("commande vocale ORIS : brouillon de mail préparé", voc.get("intention") == "mail.brouillon" and "Objet" in d, str(voc)[:200])
    corps = d.lower().split("\n\n", 1)[-1]
    verifier("brouillon : retour sur la deuxième partie demandé", "deuxième partie" in corps or "2e partie" in corps, corps[:300])
    verifier("brouillon : vendredi proposé, jamais jeudi", "vendredi" in corps and "jeudi" not in corps, corps[:300])
    verifier("brouillon : tutoiement (ni « vous » ni « votre »)", not re.search(r"\b(vous|votre|vos)\b", corps) and re.search(r"\b(tu|ton|ta|te)\b", corps), corps[:300])
    verifier("brouillon : « fais simple », hésitations et heure inventée absents",
             not any(x in corps for x in ("fais simple", "euh", "heures")) and not re.search(r"\b\d{1,2} ?h\b|\d{1,2}:\d{2}", corps), corps[:300])
    verifier("brouillon : montré sans adresse, rien d'envoyé ni en attente", not C.get("/api/confirmation").json() and "adresse" in voc.get("texte", ""), voc.get("texte", ""))
    source = voc["transcription"]
    rendus = {m: C.post("/api/dictee/reecrire", json={"texte": source, "mode": m}).json() for m in ("fidele", "naturel", "professionnel", "mail")}
    verifier("quatre rendus d'un même texte, tous différents", len({v["texte"] for v in rendus.values()}) == 4, str({m: v["texte"][:60] for m, v in rendus.items()}))
    verifier("mode mail : objet séparé, salutation et signature", rendus["mail"]["objet"] and rendus["mail"]["corps"].startswith(("Bonjour", "Salut")) and rendus["mail"]["corps"].rstrip().endswith("Romain"), rendus["mail"]["texte"])
    verifier("mode fidèle : proche de la transcription", len(rendus["fidele"]["texte"]) >= 0.85 * len(source), rendus["fidele"]["texte"])
    verifier("mode professionnel : pas de « euh »", "euh" not in rendus["professionnel"]["texte"].lower())
    # bibliothèque : une correction dite à ORIS sert à la dictée suivante ; une correction ajoutée côté « Murmure » aussi
    mot = "ZzTestMot"
    ids = []
    try:
        rep = chat(f"quand je dis zzbidule pour parler de mon assistant, écris {mot}")
        verifier("correction vocale ORIS enregistrée", rep["intention"] == "bibliotheque.correction", rep["texte"])
        bib = C.get("/api/bibliotheque").json()
        ids = [x["id"] for x in bib["termes"] if x["voulu"] == mot]
        verifier("correction visible dans la bibliothèque partagée", len(ids) == 1)
        r = C.post("/api/dictee/reecrire", json={"texte": "bonjour zzbidule", "mode": "fidele"}).json()
        verifier("correction utilisée par la réécriture suivante, sans redémarrage", mot in r["texte"], r["texte"])
        a = C.post("/api/bibliotheque/termes", json={"voulu": "ZzAutreMot", "entendu": "zzautre"})
        ids += [a.json()["id"]]
        verifier("correction ajoutée côté Murmure acceptée", a.status_code == 200)
        rep = chat("quand je dis zzautre, écris ZzAutreMot")
        verifier("ORIS connaît déjà la correction ajoutée côté Murmure (aucun doublon)", rep["intention"] in ("bibliotheque.correction", "bibliotheque.erreur"), rep["texte"])
    finally:
        for i in ids:
            C.delete(f"/api/bibliotheque/termes/{i}")
    verifier("bibliothèque nettoyée après l'essai", not any(x["voulu"] in (mot, "ZzAutreMot") for x in C.get("/api/bibliotheque").json()["termes"]))


if __name__ == "__main__":
    for s in (sys.argv[1:] or ["securite", "texte", "outils", "voix", "dictee"]):
        globals()[s]()
    echecs = [r for r in RESULTATS if not r[1]]
    print(f"\n{len(RESULTATS) - len(echecs)}/{len(RESULTATS)} tests réussis")
    sys.exit(1 if echecs else 0)
