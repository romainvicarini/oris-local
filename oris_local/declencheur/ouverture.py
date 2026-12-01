"""Préparer puis ouvrir, sous Windows ou macOS. Jamais de shell, jamais de commande venue d'un événement."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

from .. import db
from ..config import CFG
from . import choix_brouillon, contacts, cours, ecran, redaction_mail
from .regles import Action, Element, plat

MAC = sys.platform == "darwin"
LIMITE_LIEN = 7000
LIMITE_MAILTO = 1800
# le nouvel Outlook de Windows, celui que Romain utilise ; dossier et brouillon choisis par `choix_brouillon`
NOUVEL_OUTLOOK = r"shell:AppsFolder\Microsoft.OutlookForWindows_8wekyb3d8bbwe!Microsoft.OutlookforWindows"


class Refus(Exception):
    """Rien ne sera ouvert ; le message est montré à Romain."""


@dataclass
class Ouverture:
    genre: str                       # notion | url | application | mail | brouillons
    cible: str                       # lien, nom d'application, ou destinataire d'un mail
    resume: str
    mail: dict = field(default_factory=dict)
    choix: list = field(default_factory=list)   # mots désignant chaque brouillon à retrouver


def url_sure(adresse: str) -> str:
    a = adresse.strip()
    p = urlsplit(a)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or len(a) > 2000 or re.search(r"[\s\x00-\x1f\"<>]", a):
        raise Refus("adresse refusée : seules les adresses http(s) simples sont ouvertes")
    return a


def application_permise(nom: str) -> str:
    table = CFG["declencheur"]["applications_mac"] if MAC else CFG["pc"]["applications"]
    for cle, cible in table.items():
        if plat(cle) == plat(nom):   # nom exact : pas d'approximation
            return cible
    raise Refus(f"application « {nom} » hors liste blanche")


def lien_notion(page: str) -> str:
    """Nouvel onglet : la page que Romain est en train de lire reste ouverte."""
    identifiant, _, ancre = page.partition("#")
    return f"notion://www.notion.so/{identifiant}?deepLinkOpenNewTab=true" + (f"#{ancre}" if ancre else "")


def preparer(action: Action, e: Element, rediger=redaction_mail.rediger,
             destinataire=contacts.sans_demander) -> Ouverture:
    p = action.params
    if action.type == "revision":
        page, libelle = cours.trouver(p["matiere"], p.get("chapitre", ""), p.get("precision", ""))
        return Ouverture("notion", lien_notion(page), f"fiche Notion « {libelle} »")
    if action.type == "taches":
        base = CFG["notion"]["tasks_database_id"]
        if not base:
            raise Refus("base Notion des tâches non configurée")
        return Ouverture("notion", lien_notion(base), "tâches Notion (bilan du jour)")
    if action.type == "cours_visio":
        eleve = p["eleve"]
        numero = CFG["declencheur"]["cours_visio"].get(eleve, "")
        if MAC or not numero:
            raise Refus(f"visio de cours : pas de numéro WhatsApp pour « {eleve} » (ou pas sous Windows)")
        return Ouverture("cours_visio", numero,
                         f"visio du cours : Meet, Paint partagé, code envoyé à {eleve.title()} sur WhatsApp")
    if action.type == "url":
        a = url_sure(p["adresse"])
        return Ouverture("url", a, f"page {a}")
    if action.type == "application":
        return Ouverture("application", application_permise(p["nom"]), f"application {p['nom']}")
    if action.type == "mail":
        if not p and plat(e.titre).startswith("envoyer"):   # « Envoyer un mail à X » déjà écrit : on le montre
            nom = contacts.nom_du_titre(e.titre)
            proche = redaction_mail.contexte(e, "") == "perso"
            compte = CFG["declencheur"]["comptes_brouillon"]["perso" if proche else "ecole"]
            if nom and choix_brouillon.existant(compte, nom):
                return Ouverture("brouillons", compte, f"ton brouillon pour {nom} ({compte})", choix=[plat(nom).split()])
        a = p.get("destinataire", "")
        if a and not contacts.ADRESSE.fullmatch(a):
            raise Refus("destinataire illisible : écris une adresse complète")
        if not a:
            a, nom = destinataire(e, redaction_mail.contexte(e, p.get("contexte", "")) == "perso")
            if nom:
                p = {**p, "nom_destinataire": nom}
        m = rediger(e, p)
        repli = " (texte à compléter : pas de rédaction Claude)" if m["repli"] else ""
        return Ouverture("mail", a, f"brouillon « {m['objet']} » à {a or 'destinataire à compléter'}{repli}", m)
    if action.type == "brouillons":
        demande = plat(p.get("compte", "ecole"))
        contexte = {"ecole": "ecole", "gmail": "perso", "perso": "perso"}.get(demande)
        if not contexte:
            raise Refus("compte inconnu : écris ecole ou gmail")
        compte = CFG["declencheur"]["comptes_brouillon"][contexte]
        return Ouverture("brouillons", compte, f"Outlook, pour relire les Brouillons ({compte})",
                         choix=choix_brouillon.groupes(p.get("objet") or e.titre))
    raise Refus(f"action « {action.type} » hors liste blanche")


# --- ouverture réelle --------------------------------------------------------
def _systeme_ouvre(cible: str) -> None:
    if MAC:
        subprocess.run(["open", cible], check=True, timeout=30)
    else:
        os.startfile(cible)  # noqa: S606 — lien construit ici ou cible de la liste blanche


def notion_installe() -> bool:
    if MAC:
        return True   # `open` renvoie une erreur si aucune application ne gère notion://
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "notion"))
        return True
    except OSError:
        return False


def _navigateur(url: str) -> None:
    if not MAC:
        from ..atelier import chrome
        exe = chrome()
        if exe:
            subprocess.Popen([str(exe), url])
            return
    _systeme_ouvre(url)


def _compte_outlook(compte: str):
    """Compte d'Outlook classique dont l'adresse contient `compte`. COM doit être initialisé par l'appelant."""
    import comtypes.client
    comptes = comtypes.client.CreateObject("Outlook.Application", dynamic=True).GetNamespace("MAPI").Accounts
    choisi = next((comptes.Item(i) for i in range(1, comptes.Count + 1)
                   if compte.casefold() in comptes.Item(i).SmtpAddress.casefold()), None)
    if choisi is None:
        raise LookupError(f"compte « {compte} » absent d'Outlook classique")
    return choisi


def _dossier_brouillons(compte: str) -> None:
    """Affiche les Brouillons du compte dans Outlook classique. Rien n'est créé ni envoyé."""
    import comtypes
    comtypes.CoInitialize()
    try:
        fenetre = _compte_outlook(compte).DeliveryStore.GetDefaultFolder(16).GetExplorer()
        fenetre.Display()
        fenetre.Activate()
    finally:
        comtypes.CoUninitialize()


def _brouillon_outlook(a: str, objet: str, corps: str, compte: str) -> None:
    """Brouillon rangé dans les Brouillons du bon compte d'Outlook classique, puis affiché. Aucun appel d'envoi."""
    import comtypes
    comtypes.CoInitialize()
    try:
        element = _compte_outlook(compte).DeliveryStore.GetDefaultFolder(16).Items.Add(0)   # 16 = Brouillons
        element.To, element.Subject, element.Body = a, objet, corps
        element.Save()
        element.Display()
    finally:
        comtypes.CoUninitialize()


def lien_outlook(a: str, objet: str, corps: str) -> str:
    return f"https://{CFG['mail']['outlook_hote']}/mail/deeplink/compose?" + urlencode(
        {"to": a, "subject": objet, "body": corps}, quote_via=quote)


def lien_mailto(a: str, objet: str, corps: str) -> str:
    return "mailto:" + quote(a, safe="@") + "?" + urlencode(
        {"subject": objet, "body": corps.replace("\n", "\r\n")}, quote_via=quote)


def voies_mail() -> list[str]:
    com = CFG["declencheur"]["brouillon_outlook_autorise"] and not MAC
    # avec Outlook autorisé, jamais de lien web : il ouvrait Chrome (demande de Romain, 2026-11-29)
    return ["brouillon_outlook" if com else "lien_outlook", "mailto"]


def _ouvrir_mail(a: str, m: dict) -> str:
    objet, corps = m["objet"], m["corps"]
    for voie in voies_mail():
        try:
            if voie == "brouillon_outlook":
                _brouillon_outlook(a, objet, corps, CFG["declencheur"]["comptes_brouillon"][m.get("contexte", "ecole")])
            elif voie == "lien_outlook":
                lien = lien_outlook(a, objet, corps)
                if len(lien) > LIMITE_LIEN:
                    continue
                _navigateur(lien)
            else:
                lien = lien_mailto(a, objet, corps)
                if len(lien) > LIMITE_MAILTO:   # Windows tronque : texte au presse-papier
                    from .. import transfert
                    transfert._copier(corps)
                    lien = lien_mailto(a, objet, "[colle le texte avec Ctrl+V]")
                _systeme_ouvre(lien)
            return voie
        except Exception as exc:  # noqa: BLE001 — on passe à la voie suivante
            db.journaliser("declencheur.mail_voie", f"{voie}: {type(exc).__name__}", ok=False)
    raise Refus("aucun moyen d'ouvrir le brouillon (Outlook et mailto ont échoué)")


def _cours_visio(numero: str) -> None:
    """Processus à part : un blocage de l'interface ne fige pas l'agent. Aucun second essai (un envoi au plus)."""
    try:
        p = subprocess.run([sys.executable, "-m", "oris_local.declencheur.cours_visio", numero], capture_output=True,
                           timeout=420, cwd=Path(__file__).resolve().parents[2],
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        r = json.loads(p.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
    except (subprocess.TimeoutExpired, OSError, ValueError, IndexError) as exc:
        raise Refus(f"visio de cours interrompue ({type(exc).__name__}) : vérifie Meet et WhatsApp") from exc
    suite = " ; ".join(r.get("problemes", []))
    if not r.get("envoye"):
        raise Refus(f"visio de cours incomplète : {suite or 'code non envoyé'}")
    if suite:
        notifier("ORIS - cours", f"Code {r['code']} envoyé. À faire : {suite}.")


def ouvrir(o: Ouverture) -> str:
    """Ouvre et renvoie la voie utilisée."""
    if o.genre == "cours_visio":
        _cours_visio(o.cible)
    elif o.genre == "notion":
        if not notion_installe():
            raise Refus("l'application Notion n'est pas installée sur cet ordinateur")
        _systeme_ouvre(o.cible)
    elif o.genre == "url":
        _navigateur(url_sure(o.cible))
    elif o.genre == "application":
        if MAC:
            subprocess.run(["open", "-a", o.cible], check=True, timeout=30)
        else:
            os.startfile(o.cible)  # noqa: S606 — cible de la liste blanche
    elif o.genre == "brouillons":
        if MAC:
            raise Refus("ouverture des Brouillons non prévue sur macOS")
        try:
            _systeme_ouvre(NOUVEL_OUTLOOK)
        except OSError as exc:   # nouvel Outlook absent : les Brouillons d'Outlook classique
            db.journaliser("declencheur.mail_voie", f"nouvel_outlook: {type(exc).__name__}", ok=False)
            if not CFG["declencheur"]["brouillon_outlook_autorise"]:
                raise Refus("impossible d'ouvrir Outlook sur cet ordinateur") from exc
            _dossier_brouillons(o.cible)
            return "brouillons_classique"
    elif o.genre == "mail":
        return _ouvrir_mail(o.cible, o.mail)
    else:
        raise Refus("ouverture inconnue")
    return o.genre


# programme dont la fenêtre doit passer devant, quand il ne se déduit pas de la cible
_PROGRAMMES = {"calc": ("calculatorapp.exe", "applicationframehost.exe"), "code": ("code.exe",),
               "msteams:": ("ms-teams.exe",), "whatsapp:": ("whatsapp.exe", "whatsapp.root.exe"),
               "ms-settings:": ("systemsettings.exe", "applicationframehost.exe")}
_NAVIGATEURS = ("chrome.exe", "msedge.exe", "firefox.exe")


def programmes_attendus(o: Ouverture, voie: str) -> tuple[str, ...]:
    if voie == "notion":
        return ("notion.exe",)
    if voie in ("url", "lien_outlook"):
        from ..atelier import chrome
        return ("chrome.exe",) if chrome() else _NAVIGATEURS
    if voie == "application":
        return _PROGRAMMES.get(o.cible) or (o.cible.rstrip(":").lower() + ".exe",)
    if voie == "brouillons":
        return ("olk.exe",)
    if voie in ("brouillons_classique", "brouillon_outlook"):
        return ("outlook.exe",)
    return ("olk.exe", "outlook.exe") + _NAVIGATEURS   # mailto : application par défaut inconnue


def _choisir_brouillon(o: Ouverture) -> None:
    """Brouillons du bon compte, premier mail désigné sélectionné. Un raté laisse Outlook ouvert et le dit."""
    try:
        trouves = choix_brouillon.selectionner(o.cible, o.choix)
    except Exception as exc:  # noqa: BLE001 — Outlook est ouvert : un raté de sélection ne devient pas un échec
        db.journaliser("declencheur.brouillon", f"{type(exc).__name__}: {exc}"[:200], ok=False)
        notifier("ORIS - mails", "Outlook est ouvert, mais je n'ai pas pu aller dans les Brouillons.")
        return
    noms = [" ".join(mots) for mots in o.choix]
    manquants = [n for n, ok in zip(noms, trouves) if not ok]
    presents = [n for n, ok in zip(noms, trouves) if ok]
    if manquants:
        notifier("ORIS - mails", f"Brouillon non trouvé : {', '.join(manquants)}. Je te laisse sur les Brouillons.")
    if len(presents) > 1:
        notifier("ORIS - mails", f"{len(presents)} mails à relire : {', '.join(presents)}.")


def ouvrir_devant(o: Ouverture) -> str:
    """Ouvre, puis met la fenêtre au premier plan et en plein écran."""
    ecran.allumer()
    if o.genre == "cours_visio":   # gère lui-même ses fenêtres
        return ouvrir(o)
    avant = ecran.fenetres()
    voie = ouvrir(o)
    try:
        if not ecran.amener(programmes_attendus(o, voie), avant):
            db.journaliser("declencheur.premier_plan", f"{o.resume} : ouvert, mais pas passé devant", ok=False)
    except Exception as exc:  # noqa: BLE001 — c'est ouvert : un raté d'affichage ne devient pas un échec
        db.journaliser("declencheur.premier_plan", type(exc).__name__, ok=False)
    if voie == "brouillons":
        _choisir_brouillon(o)
    return voie


def notifier(titre: str, texte: str) -> None:
    if MAC:   # texte passé en argument : jamais interprété comme du script
        script = "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run"
        subprocess.run(["osascript", "-e", script, titre, texte], check=False, timeout=15)
        return
    from .. import scheduler
    scheduler.publier(titre, texte)


_FENETRE_OUI_NON = """
import sys, tkinter as tk
from tkinter import messagebox
racine = tk.Tk(); racine.withdraw(); racine.attributes('-topmost', True)
print('oui' if messagebox.askyesno('ORIS - action manquée', sys.argv[1], parent=racine) else 'non')
"""


def confirmer(question: str) -> bool | None:
    """Fenêtre Oui / Non. None si personne ne répond en 5 minutes."""
    try:
        p = subprocess.run([sys.executable, "-c", _FENETRE_OUI_NON, question], capture_output=True, timeout=300)
    except (subprocess.TimeoutExpired, OSError):
        return None
    return {b"oui": True, b"non": False}.get(p.stdout.strip())


def dossier_demarrage() -> Path:
    if MAC:
        return Path.home() / "Library" / "LaunchAgents"
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
