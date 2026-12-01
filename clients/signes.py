"""Reconnaissance locale de séquences et actions Windows."""
from collections import deque
import json
import os
from urllib.request import Request, urlopen

from placement import placer

from modeles_signes import ACTIONS, PROFILE, Signes, signature


def voix(action):
    req = Request(f"http://127.0.0.1:{os.environ['ORIS_PORT']}/api/ecouter?action={action}",
                  method="POST",headers={"x-oris-token":os.environ["ORIS_LOCAL_TOKEN"]})
    try:
        with urlopen(req,timeout=.8) as r:
            return json.load(r)["ok"]
    except (OSError, ValueError):
        return False


class Commandes:
    def __init__(self, windows, signes, micro=voix, cible=None):
        self.windows, self.signes, self.micro = windows, signes, micro
        self.cible = cible
        self.tenu = False
        self.frames = deque()
        self.ecoute = False
        self.last_seen = None
        self.reset()

    def reset(self):
        self.relacher()
        self.frames.clear()
        self.last_seen = None

    def relacher(self):
        if self.ecoute:
            self.micro("fin")
        self.ecoute = False
        if self.tenu:
            self.windows.mouse_event(4,0,0,0,0)
        self.tenu = False
        self.nom = self.dernier_match = None

    def action(self, action):
        if action == "pointer":
            return
        if action == "clic":
            self.windows.mouse_event(2,0,0,0,0)
            self.windows.mouse_event(4,0,0,0,0)
            return
        if action == "glisser":
            self.windows.mouse_event(2,0,0,0,0)
            self.tenu = True
            return
        if action == "parler":
            self.ecoute = self.micro("debut")
            return
        if action.startswith("fenetre_"):
            placer(action.removeprefix("fenetre_"))
            return
        if action in ("haut","bas"):
            self.windows.mouse_event(0x800,0,0,120 if action=="haut" else -120,0)
            return
        keys = {"lecture":[0xb3],"suivante":[0x12,9],"precedente":[0x12,0x10,9]}[action]
        for k in keys:
            self.windows.keybd_event(k,0,0,0)
        for k in reversed(keys):
            self.windows.keybd_event(k,0,2,0)

    def voir(self, points, pose, now):
        if not points:
            if self.last_seen is not None and now-self.last_seen >= .15:
                self.reset()
                self.last_seen = None
            return None
        self.last_seen = now
        if not self.signes.items:
            return "Aucun signe enregistré"
        self.frames.append((now,(pose,points[0][:2])))
        while now-self.frames[0][0] > 1.05:
            self.frames.popleft()
        if now-self.frames[0][0] >= .85:
            name = self.signes.match([f for _,f in self.frames])
            if name:
                action = self.signes.items[name]["action"]
                if name != self.nom:
                    if self.nom is not None:
                        self.relacher()
                    self.action(action)
                self.nom,self.dernier_match = name,now
                self.last_seen = now
                if action in ("pointer", "glisser") and self.cible:
                    self.windows.SetCursorPos(*self.cible(points[8], now))
                return name
        if self.dernier_match is not None and now-self.dernier_match > .35:
            self.reset()
        return None
