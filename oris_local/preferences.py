"""Préférences éditables à chaud depuis la console."""
import json
import os
import re
import threading
from tempfile import NamedTemporaryFile

from .config import CFG, CONFIG_PATH

LOCK = threading.RLock()
# groupe, libellé, type, options ou bornes
CHAMPS = {
    "voix.mot_activation": ("Voix","Réagir au mot « ORIS »","bool",None),
    "voix.parler_les_rappels": ("Voix","Lire les rappels à voix haute","bool",None),
    "voix.tts_vitesse": ("Voix","Vitesse de la voix Piper","number",(.5,2.5)),
    "silence.debut": ("Notifications","Début des heures silencieuses","time",None),
    "silence.fin": ("Notifications","Fin des heures silencieuses","time",None),
    "briefing.actif": ("Organisation","Briefing quotidien","bool",None),
    "briefing.heure": ("Organisation","Heure du briefing","time",None),
    "veille.taches": ("Organisation","Surveiller les échéances des tâches","bool",None),
    "veille.rappel_cours_minutes": ("Organisation","Préavis avant un cours (minutes, 0 pour couper)","integer",(0,180)),
    "mail.client": ("Applications","Brouillons de mail","select",["outlook_app","outlook_web","gmail"]),
    "trajets.depart": ("Applications","Départ habituel des trajets","text",None),

    "llm.reflexion": ("Assistant local","Réflexion du modèle local","bool",None),
}


def liste():
    with LOCK:
        return [dict(cle=k,groupe=g,label=l,type=t,options=o,valeur=CFG[k.split(".")[0]][k.split(".")[1]])
                for k,(g,l,t,o) in CHAMPS.items()]


def changer(cle,valeur):
    if cle not in CHAMPS:
        raise ValueError("Réglage inconnu.")
    _,_,kind,options=CHAMPS[cle]
    valid = ((kind=="bool" and type(valeur) is bool)
             or (kind in ("number","integer") and type(valeur) in (int,float) and options[0]<=valeur<=options[1] and (kind=="number" or type(valeur) is int))
             or (kind=="time" and isinstance(valeur,str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",valeur))
             or (kind=="text" and isinstance(valeur,str) and 0<len(valeur.strip())<=180)
             or (kind=="select" and valeur in options))
    if not valid:
        raise ValueError("Valeur invalide.")
    section,nom=cle.split(".")
    with LOCK:
        enregistrer(section,nom,valeur)
        if cle=="voix.mot_activation":
            from . import eveil
            eveil.demarrer() if valeur else eveil.arreter()
        return liste()


def enregistrer(section,nom,valeur):
    with LOCK:
        doc=json.loads(CONFIG_PATH.read_text("utf-8-sig"))
        doc.setdefault(section,{})[nom]=valeur
        with NamedTemporaryFile("w",encoding="utf8",dir=CONFIG_PATH.parent,delete=False) as f:
            json.dump(doc,f,ensure_ascii=False,indent=2)
        try:
            os.replace(f.name,CONFIG_PATH)
        finally:
            if os.path.exists(f.name): os.unlink(f.name)
        CFG[section][nom]=valeur
