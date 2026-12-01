"""Parcours de travail Windows déclenchés par une commande explicite de Romain."""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import quote, urlencode
import uuid

import httpx

from . import db, google_api, outils, transfert
from .config import CFG, DATA
from .outils import ErreurOutil, SIMULATION


def chrome():
    return next((p for base in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
                 if (p := Path(os.environ.get(base, "")) / "Google/Chrome/Application/chrome.exe").is_file()), None)


def ouvrir_url(url):
    """Ouvre l'adresse dans Chrome (navigateur choisi par Romain), à défaut dans le navigateur par défaut."""
    exe = chrome()
    if exe:
        subprocess.Popen([str(exe), url])
    else:
        os.startfile(url)  # noqa: S606 — URL https construite ici


LIMITE_MAILTO = 1800   # au-delà, Windows tronque l'adresse : le texte complet passe par le presse-papier


def mail_relire(corps, objet="", destinataire=""):
    """Ouvre un brouillon à relire (jamais envoyé) : application Outlook par défaut, Outlook web ou Gmail en repli."""
    client = CFG["mail"]["client"]
    if client == "gmail":
        ouvrir_url("https://mail.google.com/mail/u/?" + urlencode({
            "authuser": CFG["google"].get("compte_gmail", ""), "view": "cm", "fs": "1",
            "to": destinataire, "su": objet, "body": corps}))
        return "Le brouillon est ouvert dans Gmail pour relecture et envoi."
    if client == "outlook_web":
        ouvrir_url(f"https://{CFG['mail']['outlook_hote']}/mail/deeplink/compose?" + urlencode({
            "to": destinataire, "subject": objet, "body": corps}, quote_via=quote))
        return "Le brouillon est ouvert dans Outlook sur le web pour relecture et envoi."
    # Application Outlook : lien mailto: pris en charge par le gestionnaire de courrier de Windows.
    texte = corps.replace("\r\n", "\n").replace("\n", "\r\n")
    long = len(quote(texte)) > LIMITE_MAILTO
    lien = "mailto:" + quote(destinataire, safe="@,;") + "?" + urlencode(
        {"subject": objet, "body": "" if long else texte}, quote_via=quote)
    if long:
        transfert._copier(corps)
    os.startfile(lien)  # noqa: S606 — lien mailto: construit ici et encodé
    return ("Le brouillon est ouvert dans Outlook. Le texte est trop long pour le lien : colle-le avec Ctrl+V."
            if long else "Le brouillon est ouvert dans Outlook pour relecture et envoi.")


outils.outil("mail_relire", "Ouvrir la rédaction d'un mail", {k: {"type": "string"} for k in ("objet", "corps", "destinataire")},
             ("corps",), ecriture=True,
             apercu=lambda corps, objet="", destinataire="": f"Ouvrir dans {'Gmail' if CFG['mail']['client'] == 'gmail' else 'Outlook'}\nÀ : {destinataire or 'à compléter'}\nObjet : {objet}\n\n{corps}")(mail_relire)


def presentation(consigne):
    if not consigne:
        raise ErreurOutil("Ajoute le texte ou le lien après « ouvre ma présentation : ».")
    if SIMULATION.get():
        return "Simulation de la consigne à gauche et de Claude à droite."
    navigateur = chrome()
    if not navigateur:
        raise ErreurOutil("Google Chrome est introuvable.")
    if re.fullmatch(r"https?://[^\s]+", consigne, re.I):
        gauche = consigne
    elif re.match(r"^[A-Za-z]:[\\/]", consigne) and Path(consigne).suffix.lower() in (".pdf", ".txt"):
        if not Path(consigne).is_file():
            raise ErreurOutil("Le fichier de consigne est introuvable.")
        gauche = Path(consigne).as_uri()
    else:
        with tempfile.NamedTemporaryFile(dir=DATA, suffix=".txt", prefix="consigne-", mode="w",
                                         encoding="utf-8-sig", delete=False) as f:
            f.write(consigne)
        gauche = Path(f.name).as_uri()
    rect = wintypes.RECT()
    if not ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(rect), 0):
        raise ErreurOutil("Windows ne fournit pas les dimensions de l’écran.")
    largeur = (rect.right - rect.left) // 2
    for i, url in enumerate((gauche, "https://claude.ai/new")):
        subprocess.Popen([str(navigateur), "--new-window", "--app=" + url,
                          f"--window-position={rect.left + i * largeur},{rect.top}",
                          f"--window-size={largeur},{rect.bottom - rect.top}"])
    return "J’ai demandé l’ouverture de la consigne à gauche et de Claude à droite."


_MAIL = re.compile(r"\b(mails?|e-mails?|courriels?|relance|relancer|répondre à|écrire à)\b", re.I)
_CODE = re.compile(r"\b(code|coder|bug|corrig\w*|modifi\w*|développ\w*|fonctionnalité|déploi\w*|repo|build|tests?|api|"
                   r"refactor\w*|script|supabase|railway|vercel|next\.?js|dashboard|site|impression|interface)\b", re.I)


def orienter(tache):
    """Ce que demande une tâche : « mail », « code » (terminal) ou « claude » (réflexion, rédaction, analyse)."""
    if _MAIL.search(tache):
        return "mail"
    return "code" if _CODE.search(tache) else "claude"


def dossier_tache(tache, burstflow):
    """Dossier de travail : Business (ou un de ses sous-dossiers nommés dans la tâche), sinon le projet cité."""
    bas = tache.casefold()
    if burstflow:
        racine = Path(CFG["burstflow"]["dossier"])
        if not racine.is_dir():
            raise ErreurOutil(f"Le dossier {racine} est introuvable.")
        for base in (racine / "BurstFlow", racine):
            noms = [d for d in base.iterdir() if d.is_dir() and len(d.name) >= 4 and d.name.casefold() != "burstflow"
                    and not d.name.startswith((".", "impression-backup")) and d.name.casefold() in bas]
            if noms:
                return max(noms, key=lambda d: len(d.name))
        return racine
    dossiers = CFG["llm"]["transfert"]["dossiers"]
    nom = next((n for n in dossiers if n != "projets" and n.casefold() in bas), "projets")
    chemin = Path(dossiers[nom]).expanduser()
    if not chemin.is_dir():
        raise ErreurOutil(f"Le dossier {chemin} est introuvable.")
    return chemin


def nouveau_bureau():
    clavier = ctypes.windll.user32.keybd_event
    for touche in (0x5B, 0x11, 0x44):  # Windows + Ctrl + D
        clavier(touche, 0, 0, 0)
    for touche in (0x44, 0x11, 0x5B):
        clavier(touche, 0, 2, 0)
    time.sleep(0.5)


def ouvrir_terminal(dossier):
    reglage = CFG["burstflow"]
    if reglage["terminal"] == "cmd":
        commande = ["cmd.exe", "/k"]
    else:
        commande = ["powershell.exe", "-NoLogo", "-NoExit"] + (["-Command", "claude"] if reglage["claude_code"] else [])
    subprocess.Popen(commande, cwd=str(dossier), creationflags=subprocess.CREATE_NEW_CONSOLE)


def ouvrir_claude(consigne):
    """Application Claude (à défaut claude.ai) ; la consigne est dans le presse-papier, à coller avec Ctrl+V."""
    transfert._copier(consigne)
    try:
        os.startfile("claude://")  # noqa: S606 — protocole de l'application Claude
        return "Claude"
    except OSError:
        ouvrir_url("https://claude.ai/new")
        return "Claude sur le web"


def travailler(tache="", burstflow=False):
    """Prépare le poste selon la tâche : terminal dans le bon dossier pour le code, Claude pour réfléchir ou rédiger."""
    tache = tache.strip()
    genre = orienter(tache) if tache else "code"   # les tâches « mail » sont aiguillées avant, par brain._mail
    cible = "claude" if genre == "claude" else "terminal"
    dossier = dossier_tache(tache, burstflow) if cible == "terminal" or burstflow else None
    quoi = (f"un terminal {CFG['burstflow']['terminal']} dans {dossier}" if cible == "terminal"
            else "l'application Claude avec la tâche prête à coller")
    if not SIMULATION.get():
        if CFG["burstflow"]["nouveau_bureau"]:
            nouveau_bureau()
        if cible == "terminal":
            ouvrir_terminal(dossier)
        else:
            ouvrir_claude(tache)
    db.journaliser("travail.ouverture", f"{cible} ({'burstflow' if burstflow else 'tâche'})")
    return f"Nouveau bureau demandé, avec {quoi}."


def burstflow(tache=""):
    return travailler(tache, burstflow=True)


def cours_teams(sujet=""):
    """Ouvre le formulaire de réunion Teams (compte de l'école) : le lien se crée à l'enregistrement."""
    titre = "Cours" + (f" avec {sujet}" if sujet else "")
    if not SIMULATION.get():
        os.startfile("msteams:/l/meeting/new?" + urlencode({"subject": titre}, quote_via=quote))  # noqa: S606
    return f"Formulaire de réunion Teams ouvert pour « {titre} ». Enregistre-le pour obtenir le lien à envoyer."


def numero_eleve(texte):
    contact = db.q("SELECT numero FROM eleves_cours WHERE nom=?", (texte.casefold(),))
    valeur = contact[0]["numero"] if contact else next((v for k, v in CFG["pc"]["eleves_whatsapp"].items()
                   if k.casefold() == texte.casefold()), texte)
    numero = re.sub(r"[\s().-]", "", valeur)
    if not re.fullmatch(r"\+[1-9]\d{7,14}", numero):
        raise ErreurOutil("Indique le numéro international, ou mémorise le contact avec « associe mon élève Prénom au +33… ».")
    return numero


def partager_paint(code):
    from .scheduler import publier
    try:
        script = Path(__file__).with_name("partage_paint.py")
        execution = subprocess.run([sys.executable, str(script), code], timeout=100, capture_output=True,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        ok = execution.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    db.journaliser("cours.partage_paint", "choix validé" if ok else "choix manuel requis", ok=ok)
    if not ok:
        publier("ORIS — cours", "Dans Meet, choisis Présenter maintenant → Fenêtre → Paint.")


def cours(numero):
    if "https://www.googleapis.com/auth/meetings.space.created" not in google_api.portees_accordees():
        raise ErreurOutil("Autorise Google Meet via CONNECTER-GOOGLE.cmd et active Google Meet REST API dans le projet Google.")
    espace = google_api._api("POST", "https://meet.googleapis.com/v2/spaces", json={})
    code = espace.get("meetingCode", "")
    if not re.fullmatch(r"[a-z]{3}-[a-z]{4}-[a-z]{3}", code):
        raise ErreurOutil("Google a répondu sans code Meet exploitable.")
    lien = "https://meet.google.com/" + code
    message = f"Bonjour, voici notre cours sur Google Meet : {lien} (code {code})."
    args = {"numero": numero, "message": message, "envoi_id": str(uuid.uuid4())}
    suite = outils.appeler("invitation_whatsapp", args)
    notes = [f"Réunion créée : {lien}."]
    paint_deja_ouvert = ctypes.windll.user32.FindWindowW(None, "Sans titre - Paint") or ctypes.windll.user32.FindWindowW(None, "Untitled - Paint")
    for action, echec in ((lambda: transfert._copier(code), "Copie du code indisponible."),
                          (lambda: ouvrir_url(lien), "Ouvre le lien Meet ci-dessus."),
                          (lambda: subprocess.Popen(["mspaint.exe"]), "Ouvre Paint.")):
        try:
            action()
        except OSError:
            notes.append(echec)
    if not paint_deja_ouvert and "Ouvre Paint." not in notes:
        threading.Thread(target=partager_paint, args=(code,), daemon=True, name="partage-paint").start()
    notes.append("Rejoins la réunion. Si le sélecteur reste ouvert, choisis Fenêtre → Paint.")
    if suite.confirmation:
        notes.append(suite.confirmation["apercu"] + "\nTu confirmes ?")
    else:
        notes.append(suite.texte)
    return outils.Resultat("\n".join(notes), confirmation=suite.confirmation)


def envoyer_invitation(numero, message, envoi_id):
    from .tableau import relais_whatsapp
    try:
        url, headers = relais_whatsapp()
    except ValueError:
        ouvrir_url("https://wa.me/" + numero[1:] + "?" + urlencode({"text": message}))
        return "Invitation préremplie dans WhatsApp. Clique sur Envoyer."
    try:
        r = httpx.post(url + "whatsapp_outbox", headers=headers, timeout=10,
                       json={"id": envoi_id, "chat_id": numero[1:] + "@c.us", "content": message})
        r.raise_for_status()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 409:
            return "Cette invitation existe déjà dans la file WhatsApp."
        if exc.response.status_code in (401, 403, 404):
            ouvrir_url("https://wa.me/" + numero[1:] + "?" + urlencode({"text": message}))
            return "Le relais est indisponible. WhatsApp est ouvert avec l’invitation à envoyer."
        raise ErreurOutil("Le relais a refusé l’invitation. Le lien Meet reste utilisable.") from exc
    except httpx.RequestError as exc:
        raise ErreurOutil("Réception par le relais inconnue. Vérifie WhatsApp avant de renvoyer.") from exc
    return "Invitation en file chez le relais WhatsApp. La livraison dépend de sa connexion."


outils.outil("cours_meet", "Démarrer le cours", {"numero": {"type": "string"}}, ("numero",),
             ecriture=True, apercu=lambda numero: f"Créer une salle Google Meet pour le cours avec {numero}, copier le code et présenter la fenêtre Paint sans titre après ton entrée dans la réunion.")(cours)
outils.outil("invitation_whatsapp", "Invitation de cours", {k: {"type": "string"} for k in ("numero", "message", "envoi_id")},
             ("numero", "message", "envoi_id"), ecriture=True,
             apercu=lambda numero, message, envoi_id: f"Envoyer sur WhatsApp à {numero}\n{message}")(envoyer_invitation)
