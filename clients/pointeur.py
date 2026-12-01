"""Gestes Windows à partir des repères de la main (image miroir)."""
import ctypes
import math
from ctypes.wintypes import POINT
from placement import placer


from miroir_commun import angle_doigt


class Pointeur:
    def __init__(self, filtre, delai_perte, windows=None, placer_fenetre=placer):
        self.windows = windows or ctypes.windll.user32
        self.filtre = filtre
        self.placer_fenetre = placer_fenetre
        self.derniere_cible = None
        self.cible_clic = None
        self.clic_verrouille = False
        self.ancre = None
        self.flexion = None
        self.delai_perte = delai_perte
        self.derniere_vue = None
        self.tenu = self.arme = False
        self.origine = None
        self.geste = "Repos"

    def relacher(self):
        if self.tenu:
            self.windows.mouse_event(4, 0, 0, 0, 0)
        self.tenu = self.arme = False
        self.ancre = self.flexion = None
        self.derniere_cible = None
        self.cible_clic = None
        self.filtre.reset()
        self.origine = None
        self.geste = "Repos"

    def cible(self, point, maintenant):
        x, y = self.filtre.update(1-point[0], point[1], maintenant)
        return [round((self.windows.GetSystemMetrics(i)-1)*n) for i,n in enumerate((x,y))]

    def maintenir(self, cible):
        pos = POINT()
        if not self.windows.GetCursorPos(ctypes.byref(pos)):
            return
        self.ancre = (cible, (pos.x, pos.y))
        self.windows.mouse_event(2,0,0,0,0)
        self.tenu = True
        self.geste = "Sélection maintenue"

    def fenetre(self, point, maintenant):
        if self.origine is None:
            self.origine = (*point[:2], maintenant)
            return
        x,y,t = self.origine
        dx,dy = x-point[0], point[1]-y
        if self.geste == "Fenêtre placée":
            return
        if max(abs(dx),abs(dy)) >= .095 and maintenant-t >= .08:
            direction = ("droite" if dx>0 else "gauche") if abs(dx)>abs(dy) else ("bas" if dy>0 else "haut")
            if self.placer_fenetre(direction):
                self.geste = "Fenêtre placée"

    def voir(self, main, maintenant, monde=None):
        if self.derniere_vue is not None and maintenant - self.derniere_vue >= self.delai_perte:
            self.relacher()
            self.derniere_vue = None
            self.clic_verrouille = False
        if not main:
            self.flexion = None
            return
        self.derniere_vue = maintenant
        pose = monde or main
        index = main[8]
        cible = self.cible(index, maintenant)
        largeur = max(.0001, math.dist(pose[5], pose[17]))
        pince = math.dist(pose[4], pose[8]) / largeur
        if self.tenu:
            if pince > .48:
                self.relacher()
            else:
                depart, souris = self.ancre
                if self.geste == "Glisser" or math.dist(cible, depart) >= 12:
                    self.geste = "Glisser"
                    self.windows.SetCursorPos(*(max(0, min(self.windows.GetSystemMetrics(i)-1,
                        souris[i]+cible[i]-depart[i])) for i in (0,1)))
            return
        longs = sum(angle_doigt(pose, base) < -.85 for base in (9,13,17))
        angle = angle_doigt(pose, 5)
        if pince < .27 and ((self.arme and angle < -.90) or longs >= 2) and self.cible_clic is None:
            self.flexion = None
            self.maintenir(cible)
            return
        if all(angle_doigt(pose,b)<-.68 for b in (5,9,13,17)) and pince>.32:
            self.arme = False
            self.flexion = None
            if self.origine is None:
                self.geste = "Paume ouverte"
            self.fenetre(main[9], maintenant)
            return
        self.origine = None
        if longs <= int(self.arme) and (pince >= .48 or (self.arme and angle >= -.90)):
            if angle < -.92:
                self.arme = True
                self.clic_verrouille = False
                self.cible_clic = self.flexion = None
                self.geste = "Pointage"
                self.derniere_cible = tuple(cible)
                self.windows.SetCursorPos(*cible)
                return
            if self.arme and self.derniere_cible is not None and self.cible_clic is None:
                self.cible_clic = self.derniere_cible
                self.windows.SetCursorPos(*self.cible_clic)
            if self.arme and angle > -.72 and self.cible_clic is not None:
                if self.flexion is None:
                    self.flexion = maintenant
                elif maintenant - self.flexion >= .055:
                    self.windows.SetCursorPos(*self.cible_clic)
                    self.windows.mouse_event(2,0,0,0,0)
                    self.windows.mouse_event(4,0,0,0,0)
                    self.arme = False
                    self.clic_verrouille = True
                    self.geste = "Clic gauche"
                return
        self.flexion = None
        if longs > 1:
            self.arme = False
        self.geste = "Repos"
