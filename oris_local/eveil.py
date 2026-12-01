"""Écoute locale, déclenchée par le mot ORIS."""
from __future__ import annotations
from .peripheriques import audio_index

import json
import threading
import time

from . import db
from .config import CFG, DATA

MOTS = ["oris", "auris", "horis", "orice"]
_fil: threading.Thread | None = None
_stop = threading.Event()


_dictee_jusqua = 0.0   # horloge monotone : tant qu'elle n'est pas dépassée, une dictée Murmure est en cours
DELAI_SECURITE_S = 330  # plus long que la dictée maximale de Murmure (300 s) : un « fin » perdu ne bloque pas ORIS


def signaler_dictee(en_cours: bool) -> None:
    """Murmure annonce qu'il enregistre : le mot « ORIS » prononcé DANS la dictée reste du texte, il ne déclenche rien."""
    global _dictee_jusqua
    _dictee_jusqua = time.monotonic() + DELAI_SECURITE_S if en_cours else 0.0


def dictee_en_cours() -> bool:
    return time.monotonic() < _dictee_jusqua


_visible_jusqua = _silence_jusqua = 0.0


def presence(visible: bool, silencieux: bool):
    global _visible_jusqua, _silence_jusqua
    maintenant = time.monotonic()
    _visible_jusqua = maintenant + 4 if visible else 0
    _silence_jusqua = maintenant + 4 if silencieux else 0


def micro_coupe():
    return (DATA / "micro-coupe").exists()


def couper_micro(coupe):
    from . import ptt
    fichier = DATA / "micro-coupe"
    if coupe:
        fichier.touch()
        ptt.terminer()
        arreter()
    else:
        fichier.unlink(missing_ok=True)
        demarrer()


def actif() -> bool:
    return _fil is not None and _fil.is_alive()


def _boucle() -> None:
    import sounddevice as sd
    from vosk import KaldiRecognizer, Model, SetLogLevel

    from . import ptt
    SetLogLevel(-1)
    modele = Model(str(DATA / "vosk" / "vosk-model-small-fr-0.22"))
    libre = KaldiRecognizer(modele, 16000)
    try:
        with sd.RawInputStream(device=audio_index("microphone"), samplerate=16000, blocksize=4000, dtype="int16", channels=1) as flux:
            db.journaliser("eveil.actif")
            while not _stop.is_set():
                data, _ = flux.read(4000)
                if ptt._occupe.is_set() or dictee_en_cours() or time.monotonic() < _silence_jusqua:
                    libre.Reset()
                    continue
                if not libre.AcceptWaveform(bytes(data)):
                    continue
                mots = json.loads(libre.Result()).get("text", "").split()
                if not mots:
                    continue
                if mots[0] not in MOTS or _stop.is_set():
                    continue
                mots = mots[1:]
                if mots:
                    ptt.commande_reconnue(" ".join(mots))
                else:
                    ptt.commencer()
    except Exception as e:  # noqa: BLE001 — micro absent, modèle manquant : ORIS continue sans mot d'activation
        db.journaliser("eveil.erreur", f"{type(e).__name__}: {e}", ok=False)


def demarrer() -> bool:
    global _fil
    from . import mode
    if micro_coupe() or actif() or not CFG["voix"].get("mot_activation") or mode.discret():
        return actif()
    _stop.clear()
    _fil = threading.Thread(target=_boucle, daemon=True, name="mot-activation")
    _fil.start()
    return True


def arreter() -> bool:
    if actif():
        _stop.set()
        _fil.join(3)
        db.journaliser("eveil.inactif")
    return False
