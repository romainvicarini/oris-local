"""Suivi du doigt : index tendu, trois autres doigts repliés = le pointeur suit le bout de l'index. Jamais de clic."""
from miroir_commun import angle_doigt

TENDU = -.88        # cosinus à l'articulation de l'index : proche de -1 = doigt droit
REPLIE = -.6        # majeur, annulaire, auriculaire : au-dessus = pas tendus
ENGAGEMENT_S = .15  # la pose doit tenir ce temps avant que le pointeur bouge (évite un passage de main)
PERTE_S = .25       # une image sans la pose ne coupe pas le suivi avant ce délai


def pose_pointage(pose):
    return angle_doigt(pose, 5) < TENDU and all(angle_doigt(pose, base) > REPLIE for base in (9, 13, 17))


class SuiviDoigt:
    def __init__(self, windows, cible, filtre):
        self.windows, self.cible, self.filtre = windows, cible, filtre
        self.reset()

    def reset(self):
        self.depuis = self.vu = None
        self.actif = False

    def voir(self, points, pose, now):
        """`points` : repères image (position à l'écran) ; `pose` : repères en mètres (forme des doigts). Vrai si le doigt pilote."""
        if points and pose and pose_pointage(pose):
            self.vu = now
            if self.depuis is None:
                self.depuis = now
            if not self.actif and now - self.depuis >= ENGAGEMENT_S:
                self.filtre.reset()   # le pointeur part de la position du doigt, sans saut
                self.actif = True
            if self.actif:
                self.windows.SetCursorPos(*self.cible(points[8], now))
            return self.actif
        if self.actif and self.vu is not None and now - self.vu < PERTE_S:
            return True
        self.reset()
        return False
