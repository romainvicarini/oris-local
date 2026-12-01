"""python -m oris_local.declencheur [commande]

lancer (défaut) · statut · pause · reprendre · arreter · rattraper <n°…|tout> · ignorer · journal
installer · desinstaller (démarrage avec la session)
progression <matière> <lien Notion ou chapitre> : la prochaine révision de la matière ouvrira cet endroit
Options de « lancer » : --dry-run (affiche sans rien ouvrir), --une-fois, --apercu 48, --a 2026-11-29T08:58, --rediger
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import datetime

from .. import db
from ..config import CFG, DATA, RACINE
from ..timeparse import TZ
from . import cours, ouverture, redaction_mail
from .agent import Agent, etat, regler

NOM_WINDOWS = "ORIS - declencheur.cmd"
NOM_MAC = "fr.oris.declencheur.plist"


def verrou():
    """Une seule instance. Renvoie le fichier verrouillé (à garder ouvert), ou None si un agent tourne déjà."""
    f = open(DATA / "declencheur.lock", "a+")  # noqa: SIM115
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def lancer(a) -> int:
    if a.dry_run:
        agent = Agent(True, rediger=redaction_mail.rediger if a.rediger else None)
        instant = datetime.fromisoformat(a.a).replace(tzinfo=TZ) if a.a else None
        if a.apercu:
            agent.apercu(a.apercu, instant)
            return 0
        while True:
            agent.passage(instant)
            if a.une_fois or instant:
                print("[simulation] passage terminé : rien n'a été ouvert ni mémorisé.")
                return 0
            time.sleep(CFG["declencheur"]["periode_secondes"])
    if sys.stdout is None:   # pythonw : journal fichier
        sys.stdout = sys.stderr = open(DATA / "logs" / "declencheur.log", "a", encoding="utf-8", buffering=1)
    garde = verrou()
    if garde is None:
        print("Le déclencheur tourne déjà.")
        return 0
    regler("arret", "")
    agent = Agent(en_fil=not a.une_fois)
    # préparée mais jamais ouverte : on la reprend. Interrompue pendant l'ouverture : pas rejouée
    db.ex("DELETE FROM declencheur WHERE statut='attente'")
    db.ex("UPDATE declencheur SET statut='echec', detail='interrompu' WHERE statut='en_cours'")
    db.journaliser("declencheur.demarre", sys.platform)
    while not etat("arret"):
        try:
            agent.passage()
            regler("dernier_passage", datetime.now(TZ).isoformat(timespec="seconds"))
        except Exception as exc:  # noqa: BLE001 — l'agent ne doit pas mourir
            db.journaliser("declencheur.erreur", f"{type(exc).__name__}: {exc}", ok=False)
        if a.une_fois:
            break
        for _ in range(CFG["declencheur"]["periode_secondes"]):
            if etat("arret"):
                break
            time.sleep(1)
    db.journaliser("declencheur.arrete")
    return 0


def installer() -> str:
    dossier = ouverture.dossier_demarrage()
    dossier.mkdir(parents=True, exist_ok=True)
    if ouverture.MAC:
        from xml.sax.saxutils import escape
        fichier = dossier / NOM_MAC
        fichier.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>Label</key><string>fr.oris.declencheur</string>
<key>ProgramArguments</key><array><string>{escape(sys.executable)}</string><string>-m</string><string>oris_local.declencheur</string></array>
<key>WorkingDirectory</key><string>{escape(str(RACINE))}</string>
<key>RunAtLoad</key><true/>
</dict></plist>
""", encoding="utf-8")
    else:
        fichier = dossier / NOM_WINDOWS
        python = RACINE / ".venv" / "Scripts" / "pythonw.exe"
        # page de codes UTF-8 : le chemin peut contenir des accents
        fichier.write_text(f'@echo off\nchcp 65001 >nul\ncd /d "{RACINE}"\nstart "" "{python}" -m oris_local.declencheur\n',
                           encoding="utf-8")
    return f"Démarrage avec la session installé : {fichier}"


def main(argv: list[str] | None = None) -> int:
    for flux in (sys.stdout, sys.stderr):
        if flux and hasattr(flux, "reconfigure"):
            flux.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="declencheur", description="Déclencheur d'ouverture d'ORIS")
    p.add_argument("commande", nargs="?", default="lancer", choices=[
        "lancer", "statut", "pause", "reprendre", "arreter", "rattraper", "ignorer", "journal", "installer", "desinstaller", "progression"])
    p.add_argument("numeros", nargs="*")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--une-fois", action="store_true")
    p.add_argument("--apercu", type=int, metavar="HEURES")
    p.add_argument("--a", metavar="DATE_ISO", help="simuler cet instant (avec --dry-run)")
    p.add_argument("--rediger", action="store_true", help="avec --dry-run : faire vraiment rédiger par Claude")
    a = p.parse_args(argv)
    if (a.a or a.apercu or a.rediger) and not a.dry_run:
        p.error("--a, --apercu et --rediger demandent --dry-run")
    if a.dry_run and a.commande != "lancer":
        p.error("--dry-run ne s'utilise qu'avec « lancer »")
    c = a.commande
    if c == "lancer":
        return lancer(a)
    if c == "pause":
        regler("pause", "oui")
        print("En pause. « reprendre » pour continuer.")
    elif c == "reprendre":
        regler("pause", "")
        print("Reprise. Ce qui a été manqué depuis moins d'une heure te sera proposé.")
    elif c == "arreter":
        regler("arret", "oui")
        print("Arrêt demandé (effectif dans la seconde si l'agent tourne).")
    elif c == "statut":
        garde = verrou()
        print("Agent :", "arrêté" if garde else "en marche", "| pause :", "oui" if etat("pause") else "non",
              "| dernier passage :", etat("dernier_passage", "jamais"))
        if garde:
            garde.close()
        for r in db.q("SELECT id, titre, debut FROM declencheur WHERE statut IN ('manque','propose') ORDER BY debut"):
            print(f"  à rattraper n° {r['id']} : {r['titre']} ({r['debut'][:16]})")
    elif c == "rattraper":
        if a.numeros == ["tout"]:
            numeros = [r["id"] for r in db.q("SELECT id FROM declencheur WHERE statut IN ('manque','propose') ORDER BY debut")]
        elif a.numeros and all(n.isdigit() for n in a.numeros):
            numeros = [int(n) for n in a.numeros]
        else:
            p.error("donne des numéros (voir « statut ») ou « tout »")
        print("\n".join(Agent().rattraper(numeros)) or "Rien à rattraper.")
    elif c == "ignorer":
        db.ex("UPDATE declencheur SET statut='ignore', maj=? WHERE statut IN ('manque','propose')", (db.maintenant(),))
        print("Actions manquées ignorées.")
    elif c == "progression":
        if len(a.numeros) != 2:
            p.error('usage : progression "matière" "lien Notion ou chapitre"')
        try:
            print("Noté.", cours.noter_progression(*a.numeros))
        except cours.Introuvable as exc:
            print(exc)
            return 1
    elif c == "journal":
        for r in reversed(db.q("SELECT ts, action, detail FROM journal WHERE action LIKE 'declencheur.%' ORDER BY id DESC LIMIT 30")):
            print(r["ts"], r["action"], r["detail"])
    elif c == "installer":
        print(installer())
    elif c == "desinstaller":
        (ouverture.dossier_demarrage() / (NOM_MAC if ouverture.MAC else NOM_WINDOWS)).unlink(missing_ok=True)
        print("Démarrage avec la session retiré.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
