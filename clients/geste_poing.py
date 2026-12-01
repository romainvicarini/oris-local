"""Caméra locale. Seuls les repères numériques sortent du processus."""
import ctypes
from collections import deque
from statistics import median
import json
import os
import sys
import time
import threading
import cv2
from pointeur import Pointeur
from signes import PROFILE, Signes, Commandes
from modeles_signes import SUIVI_DOIGT, SUIVI_DOIGT_NOM, suivi_doigt_actif
from suivi_doigt import SuiviDoigt


class Calibrage:
    coins = ("haut gauche", "haut droit", "bas droit", "bas gauche")

    def __init__(self):
        self.positions = None
        self.appuye = False
        self.recents = deque(maxlen=7)

    def suivre(self, points, touche, annuler, mapping):
        front = touche and not self.appuye
        self.appuye = touche
        if self.positions is None:
            if not front:
                return None
            self.positions = []
            self.recents.clear()
            front = False
        if annuler:
            self.positions = None
            return "Calibrage annulé"
        if points:
            self.recents.append((1-points[8][0], points[8][1]))
        else:
            self.recents.clear()
        if front and len(self.recents) >= 3:
            self.positions.append(tuple(map(median, zip(*self.recents))))
            self.recents.clear()
            if len(self.positions) == 4:
                try:
                    mapping.calibrate(self.positions)
                except (OSError, ValueError) as exc:
                    return f"Calibrage refusé · {exc}"
                finally:
                    self.positions = None
                return "Calibrage enregistré"
        return "Vise en " + self.coins[len(self.positions)] + " · F8 pour valider · Échap pour annuler"


def main():
    sys.path.insert(0, os.environ["ORIS_MIROIR"])
    from camera.hand_tracker import HandTracker
    from camera.pointing import CursorMapping
    from config import HAND_LOSS_GRACE_S

    mapping = CursorMapping()
    pointeur = Pointeur(mapping, HAND_LOSS_GRACE_S)
    signes = Signes()
    commandes = Commandes(pointeur.windows, signes, cible=pointeur.cible)
    pause_jusqua = 0.
    version = PROFILE.stat().st_mtime_ns if PROFILE.exists() else 0
    suivi = SuiviDoigt(pointeur.windows, pointeur.cible, mapping)
    reglage = SUIVI_DOIGT.stat().st_mtime_ns if SUIVI_DOIGT.exists() else 0
    suivi_actif = suivi_doigt_actif()
    def lire_commandes():
        nonlocal pause_jusqua
        for line in sys.stdin:
            if line.strip()=="capture":
                pause_jusqua = time.monotonic()+3.5
    if sys.stdin and not sys.stdin.isatty():
        threading.Thread(target=lire_commandes,daemon=True).start()
    demande_edition = 0.
    f9_precedent = False
    calibrage = Calibrage()
    clavier = ctypes.windll.user32.GetAsyncKeyState
    message, expiration = "", 0
    camera = cv2.VideoCapture(int(os.environ["ORIS_CAMERA"]),cv2.CAP_DSHOW)
    try:
        if not camera.isOpened():
            raise RuntimeError("Caméra indisponible")
        with HandTracker(os.environ["ORIS_MODELE_MAIN"]) as detecteur:
            while True:
                debut = time.monotonic()
                ok,image = camera.read()
                points, monde = [], []
                if ok:
                    res = detecteur.process(image)
                    if res.hand_landmarks:
                        points = [(p.x,p.y,p.z) for p in res.hand_landmarks[0]]
                        monde = [(p.x,p.y,p.z) for p in res.hand_world_landmarks[0]]
                maintenant = time.monotonic()
                f9 = bool(clavier(0x78) & 0x8000)
                if f9 and not f9_precedent:
                    demande_edition = time.time()
                f9_precedent = f9
                nouvelle_version = PROFILE.stat().st_mtime_ns if PROFILE.exists() else 0
                if nouvelle_version != version:
                    commandes.reset()
                    commandes.signes = Signes()
                    version = nouvelle_version
                nouveau_reglage = SUIVI_DOIGT.stat().st_mtime_ns if SUIVI_DOIGT.exists() else 0
                if nouveau_reglage != reglage:
                    reglage, suivi_actif = nouveau_reglage, suivi_doigt_actif()
                    suivi.reset()
                suspendu = maintenant < pause_jusqua
                if suspendu:
                    commandes.reset()
                    indication = "Apprentissage dans ORIS"
                else:
                    indication = calibrage.suivre(points, bool(clavier(0x77) & 0x8000),
                                                  bool(clavier(0x1B) & 0x8000), mapping)
                    if indication:
                        commandes.reset()
                if indication:
                    suivi.reset()
                    pointeur.relacher()
                    message, expiration = indication, maintenant + .25
                else:
                    nom = commandes.voir(points, monde, maintenant)
                    # Un signe enregistré passe avant : le suivi du doigt ne prend la main que si aucun signe n'agit.
                    libre = nom not in commandes.signes.items and not commandes.tenu and commandes.dernier_match is None
                    if suivi_actif and libre and suivi.voir(points, monde, maintenant):
                        pointeur.geste = SUIVI_DOIGT_NOM
                    else:
                        suivi.reset()
                        pointeur.geste = nom or "Repos"
                diagnostic = (message if maintenant < expiration else
                              pointeur.geste if points else "Main absente")
                print(json.dumps(dict(points=monde, geste=pointeur.geste, tenu=commandes.tenu,
                                      diagnostic=diagnostic, capture=suspendu, edition=demande_edition,
                                      poignet=points[0][:2] if points else []), ensure_ascii=True), flush=True)
                time.sleep(max(0., 1/30 - (time.monotonic()-debut)))
    finally:
        commandes.reset()
        pointeur.relacher()
        camera.release()


if __name__ == "__main__":
    main()
