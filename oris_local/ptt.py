"""Parler à ORIS sans ouvrir de fenêtre : raccourci clavier global (Ctrl+Alt+O par défaut).

Le micro n'est ouvert QU'APRÈS l'appui sur le raccourci, jusqu'à la fin de la phrase (silence)
ou un second appui. Rien n'est enregistré en permanence. Désactivable depuis l'interface.
"""
from __future__ import annotations
from .peripheriques import audio_index

import threading
from time import perf_counter

import numpy as np

from . import eveil, db, mode
from .config import CFG

TAUX = 16000
_hook = None
_occupe = threading.Event()
_stop = threading.Event()


def actif() -> bool:
    return _hook is not None


def _bip(freq: float = 880, duree: float = 0.12) -> None:
    import sounddevice as sd
    t = np.linspace(0, duree, int(TAUX * duree), False)
    sd.play((0.2 * np.sin(2 * np.pi * freq * t)).astype(np.float32), TAUX, device=audio_index("sortie"))
    sd.wait()


def enregistrer(max_s: float = 15.0, silence_s: float = 0.85, attente_s: float = 6, suite: bool = False) -> np.ndarray:
    """Enregistre jusqu'à un silence après la parole, un second appui, ou max_s."""
    import sounddevice as sd
    bloc = int(TAUX * 0.1)
    morceaux: list[np.ndarray] = []
    bruit: list[float] = []
    parle, silence = False, 0.0
    with sd.InputStream(device=audio_index("microphone"), samplerate=TAUX, channels=1, dtype="float32", blocksize=bloc) as flux:
        for i in range(int(max_s / 0.1)):
            if eveil.micro_coupe() or (suite and (mode.discret() or eveil.dictee_en_cours())):
                return np.zeros(0, dtype=np.float32)
            if _stop.is_set():
                break
            data, _ = flux.read(bloc)
            data = data[:, 0].copy()
            morceaux.append(data)
            e = float(np.sqrt(np.mean(data ** 2)))
            if i < 3:  # 0,3 s pour mesurer le bruit ambiant
                bruit.append(e)
                continue
            seuil = max(0.01, 3 * (sum(bruit) / len(bruit)))
            if e > seuil:
                parle, silence = True, 0.0
            elif parle:
                silence += 0.1
                if silence >= silence_s:
                    break
            elif i * 0.1 >= attente_s:
                break
    return np.concatenate(morceaux) if morceaux and (parle or not suite) else np.zeros(0, dtype=np.float32)


def _session(commande=None, suite=False) -> None:
    from . import brain, scheduler, voice
    try:
        while True:
            if eveil.micro_coupe() or (suite and (mode.discret() or eveil.dictee_en_cours())):
                return
            dictee_ms = 0
            if commande:
                texte = commande
            else:
                _bip()
                audio = enregistrer(max_s=25, attente_s=10, suite=True) if suite else enregistrer()
                _bip(660, 0.08)
                debut = perf_counter()
                texte = voice.transcrire(audio, rapide=True) if audio.size else ""
                dictee_ms = round((perf_counter() - debut) * 1000)
            if eveil.micro_coupe() or (suite and (mode.discret() or eveil.dictee_en_cours())):
                return
            if not texte:
                if not suite:
                    scheduler.publier("ORIS", "Je n'ai rien entendu.")
                return
            debut = perf_counter()
            rep = brain.traiter(texte)
            traitement_ms = round((perf_counter() - debut) * 1000)
            scheduler.publier("ORIS", f"« {texte} » → {rep.texte}" + (f"\n\n{rep.details}" if rep.details else ""))
            if eveil.micro_coupe() or mode.discret():   # cours, réunion : réponse en notification seulement, pas de question de suite
                return
            debut = perf_counter()
            db.journaliser("voix.durees", f"dictée {dictee_ms} ms, traitement {traitement_ms} ms")
            premier_ms = voice.dire_en_flux(rep.texte)
            db.journaliser("voix.durees", f"premier son après {premier_ms} ms")
            if not rep.texte.rstrip().endswith("?") or _stop.is_set():
                return
            suite, commande = True, None
    except Exception as e:  # noqa: BLE001
        db.journaliser("raccourci.erreur", f"{type(e).__name__}: {e}", ok=False)
    finally:
        _occupe.clear()


def _declencher() -> None:
    if eveil.micro_coupe():
        return
    if _occupe.is_set():
        _stop.set()  # second appui : fin de la phrase
        return
    _stop.clear()
    _occupe.set()
    threading.Thread(target=_session, daemon=True, name="parole").start()


def commencer(suite=False) -> bool:
    """Ouvre le micro pour une phrase (client externe : geste, téléphone). Sans effet si une écoute est en cours."""
    if eveil.micro_coupe() or _occupe.is_set():
        return False
    if suite and (mode.discret() or eveil.dictee_en_cours()):
        return False
    _stop.clear()
    _occupe.set()
    threading.Thread(target=_session, kwargs={"suite": suite}, daemon=True, name="parole").start()
    return True


def commande_reconnue(texte):
    if not eveil.micro_coupe() and not _occupe.is_set():
        _stop.clear()
        _occupe.set()
        threading.Thread(target=_session,args=(texte,),daemon=True,name="commande-vocale").start()


def terminer() -> bool:
    """Fin de phrase demandée par le client (poing relâché). Sans effet si rien n'est en cours."""
    if not _occupe.is_set():
        return False
    _stop.set()
    return True


def demarrer() -> None:
    global _hook
    if _hook is not None or not CFG["voix"]["raccourci"]:
        return
    try:
        import keyboard
        _hook = keyboard.add_hotkey(CFG["voix"]["raccourci"], _declencher, suppress=False)
        db.journaliser("raccourci.actif", CFG["voix"]["raccourci"])
    except Exception as e:  # noqa: BLE001
        db.journaliser("raccourci.erreur", f"{type(e).__name__}: {e}", ok=False)


def arreter() -> None:
    global _hook
    if _hook is None:
        return
    import keyboard
    keyboard.remove_hotkey(_hook)
    _hook = None
    db.journaliser("raccourci.inactif")
