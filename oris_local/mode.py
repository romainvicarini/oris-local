"""Mode d'ORIS : « disponible » (écoute du mot « ORIS », réponses à voix haute) ou « discret » (cours, réunion :
rien n'est écouté, rien n'est dit à voix haute, seulement des notifications). Le réveil du matin sonne quand même
et repasse ORIS en mode disponible.
"""
from __future__ import annotations

import json

from . import db
from .config import DATA

FICHIER = DATA / "mode.json"


def discret() -> bool:
    try:
        return bool(json.loads(FICHIER.read_text(encoding="utf-8")).get("discret"))
    except (OSError, ValueError):
        return False


def regler(est_discret: bool) -> bool:
    FICHIER.write_text(json.dumps({"discret": est_discret}), encoding="utf-8")
    db.journaliser("mode.discret" if est_discret else "mode.disponible")
    from . import eveil
    eveil.arreter() if est_discret else eveil.demarrer()
    return est_discret
