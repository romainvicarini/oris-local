"""Pont miroir -> ORIS : lance (à la demande seulement) le client caméra de suivi des articulations et de pilotage Windows.

Le client tourne dans un processus séparé, avec le Python du prototype de miroir (qui possède déjà MediaPipe et
OpenCV) : l'environnement d'ORIS n'est pas modifié. Arrêter le pont tue le processus, donc éteint la caméra.
"""
from __future__ import annotations

import ctypes
import json
import threading
import time
from collections import deque
import os
import subprocess
from pathlib import Path

from . import db
from .config import CFG, RACINE, jeton_api

_proc: subprocess.Popen | None = None


_main = {}
_condition = threading.Condition()
_frames = deque(maxlen=50)
_capture = threading.Lock()


def suivi():
    if _proc is not None and _proc.poll() is not None:
        return {"erreur": "Suivi interrompu. Voir data/logs/gestes.log."}
    return _main if actif() else {}


def lire(proc):
    global _main
    try:
        for ligne in proc.stdout:
            if proc is _proc:
                data = json.loads(ligne)
                with _condition:
                    _main = data
                    if data.get("capture"):
                        _frames.append((time.monotonic(),data.get("points"),data.get("poignet")))
                    _condition.notify_all()
    finally:
        if proc is _proc and _main.get("tenu"):
            ctypes.windll.user32.mouse_event(4, 0, 0, 0, 0)


def actif() -> bool:
    return _proc is not None and _proc.poll() is None


def demarrer() -> bool:
    global _proc, _main
    if actif():
        return True
    _main = {}
    python = Path(CFG["camera"]["python"])
    if not python.is_file():
        raise RuntimeError(f"Python du miroir introuvable ({python}) : règle camera.python dans config.json.")
    from .peripheriques import camera_index
    index = camera_index()
    env = dict(os.environ, ORIS_LOCAL_TOKEN=jeton_api(), ORIS_PORT=str(CFG["port"]),
               ORIS_CAMERA=str(index), ORIS_MIROIR=CFG["camera"]["miroir"],
               ORIS_MODELE_MAIN=str(RACINE / "data" / "hand_landmarker.task"))
    journal = open(RACINE / "data" / "logs" / "gestes.log", "a", encoding="utf-8")  # noqa: SIM115 — vit avec le processus
    _proc = subprocess.Popen([str(python), str(RACINE / "clients" / "geste_poing.py")], env=env, cwd=CFG["camera"]["miroir"],
                             stdout=subprocess.PIPE, stderr=journal, stdin=subprocess.PIPE,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    journal.close()
    threading.Thread(target=lire,args=(_proc,),daemon=True).start()
    db.journaliser("gestes.actif", f"caméra {index}")
    return True


def signature_tolerante(fenetre):
    """Signature d'une répétition à partir des images de la seconde de capture : `(21 repères, poignet)` ou `([], [])` sans main."""
    from clients.modeles_signes import signature
    if not fenetre:
        db.journaliser("gestes.capture.refusee", "aucune image reçue de la caméra", ok=False)
        raise ValueError("La caméra n’envoie plus d’images. Désactive puis réactive la caméra.")
    # Une image sans la main (doigts qui se croisent, flou) ne fait plus perdre la répétition : on garde les autres.
    prises = [(p,w) for p,w in fenetre if p and w and len(p)==21 and len(w)==2]
    if len(prises)<6 or len(prises)<.6*len(fenetre):
        db.journaliser("gestes.capture.refusee", f"main vue sur {len(prises)} images sur {len(fenetre)}", ok=False)
        raise ValueError(f"Ta main n’était visible que sur {len(prises)} images sur {len(fenetre)}. "
                         "Garde-la bien dans le champ de la caméra, bien éclairée, et reprends.")
    return signature(prises).tolist()


def repetition():
    proc = _proc
    if not actif() or proc.stdin is None:
        raise ValueError("Active la caméra avant la capture.")
    if not _capture.acquire(blocking=False):
        raise ValueError("Une capture est déjà en cours.")
    try:
        with _condition:
            _frames.clear()
            proc.stdin.write(b"capture\n")
            proc.stdin.flush()
            debut = time.monotonic()+1
            fin = debut+1
            while time.monotonic()<fin+.12 and proc is _proc and proc.poll() is None:
                _condition.wait(timeout=.12)
            fenetre = [(p,w) for t,p,w in _frames if debut<=t<=fin]
        if proc is not _proc or proc.poll() is not None:
            raise ValueError("Le suivi de la caméra s’est arrêté. Désactive puis réactive la caméra.")
        return signature_tolerante(fenetre)
    finally:
        _capture.release()


def arreter() -> bool:
    global _proc
    if actif():
        _proc.terminate()
        try:
            _proc.wait(5)
        except subprocess.TimeoutExpired:
            _proc.kill()
        ctypes.windll.user32.mouse_event(4, 0, 0, 0, 0)
        db.journaliser("gestes.inactif")
    _proc = None
    return False
