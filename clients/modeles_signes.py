"""Modèles de gestes communs au pilote caméra et à la console."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import numpy as np

ACTIONS = {"suivante": "Application suivante", "precedente": "Application précédente",
           "haut": "Défiler vers le haut", "bas": "Défiler vers le bas",
           "lecture": "Lecture / pause", "pointer": "Déplacer le pointeur", "clic": "Cliquer",
           "glisser": "Maintenir et déplacer", "parler": "Maintenir pour parler",
           **{f"fenetre_{d}": f"Placer la fenêtre · {d}" for d in ("gauche","droite","haut","bas")}}
PROFILE = Path(__file__).resolve().parents[1] / "data" / "signes.json"

# Geste intégré (hors bibliothèque, sans prises à enregistrer) : index tendu, autres doigts repliés = le pointeur suit le doigt.
SUIVI_DOIGT = PROFILE.with_name("suivi_doigt.json")
SUIVI_DOIGT_NOM = "Suivi du doigt"
SUIVI_DOIGT_AIDE = "Index tendu, les trois autres doigts repliés : le pointeur de la souris suit ton doigt. Aucun clic."


def suivi_doigt_actif():
    try:
        return bool(json.loads(SUIVI_DOIGT.read_text("utf8"))["actif"])
    except (OSError, ValueError, KeyError, TypeError):
        return True


def regler_suivi_doigt(actif):
    with NamedTemporaryFile("w", dir=SUIVI_DOIGT.parent, delete=False, encoding="utf8") as f:
        json.dump({"actif": bool(actif)}, f)
    try:
        os.replace(f.name, SUIVI_DOIGT)
    finally:
        Path(f.name).unlink(missing_ok=True)


def signature(frames):
    """Huit instants, forme relative à la paume et trajectoire du poignet."""
    indices = np.linspace(0, len(frames)-1, 8).round().astype(int)
    poses = np.asarray([frames[i][0] for i in indices])
    wrists = np.asarray([frames[i][1] for i in indices])
    size = np.maximum(.001, np.linalg.norm(poses[:, 5]-poses[:, 17], axis=1))
    shape = (poses[:, 1:] - poses[:, :1]) / size[:, None, None]
    return np.column_stack((shape.reshape(8,-1), (wrists-wrists[0])*4))


def distance(a,b,forme_seule=False):
    d = (a-b)**2
    forme = d[..., :60].mean(axis=(-2,-1))
    return np.sqrt(forme if forme_seule else forme + d[...,60:].mean(axis=(-2,-1)))


def apercu(exemples):
    """Prise la plus représentative (celle qui ressemble le plus aux autres), à rejouer en animation dans la console.
    Même format qu'une signature : 8 instants de 62 valeurs. Aucune image n'est conservée, seulement les repères de la main."""
    prises = np.asarray(exemples, dtype=float)
    if len(prises) == 1:
        return prises[0].round(4).tolist()
    ecarts = [sum(float(distance(a, b)) for b in prises) for a in prises]
    return prises[int(np.argmin(ecarts))].round(4).tolist()


class Signes:
    def __init__(self, path=PROFILE):
        self.path = path
        self.items = json.loads(path.read_text("utf8")) if path.exists() else {}
        self.refresh()

    def refresh(self):
        self.models = {}
        for name,item in self.items.items():
            samples = np.asarray(item["exemples"])
            forme_seule = item["action"] in ("pointer", "glisser")
            nearest = [min(distance(s,t,forme_seule) for j,t in enumerate(samples) if i!=j)
                       for i,s in enumerate(samples)]
            self.models[name] = samples, min(.28,max(.09,np.median(nearest)*1.7)), forme_seule

    def save(self, old, name, action, examples):
        items = dict(self.items)
        if name != old and name in items:
            raise ValueError("Ce nom existe déjà.")
        if old:
            items.pop(old)
        if name:
            items[name] = {"action":action,"exemples":examples}
        with NamedTemporaryFile("w",dir=self.path.parent,delete=False,encoding="utf8") as f:
            json.dump(items,f,ensure_ascii=False)
        try:
            os.replace(f.name,self.path)
        finally:
            Path(f.name).unlink(missing_ok=True)
        self.items = items
        self.refresh()

    def match(self, frames):
        if not self.models:
            return None
        sig = signature(frames)
        scores = sorted((float(np.partition(distance(samples,sig,forme_seule),1)[1]),name,limit)
                        for name,(samples,limit,forme_seule) in self.models.items())
        best,name,limit = scores[0]
        if best <= limit and (len(scores)==1 or scores[1][0]-best > .035):
            return name


