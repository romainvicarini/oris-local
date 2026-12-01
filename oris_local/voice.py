"""Voix 100 % locale : reconnaissance faster-whisper, synthèse Piper. Aucun audio ne quitte la machine."""
from __future__ import annotations
from .peripheriques import audio_index

import io
import os
import re
import threading
import time
import uuid
import wave
from pathlib import Path

from .config import CFG, DATA

_stt = None
_tts = None
_verrou_stt = threading.Lock()
_verrou_tts = threading.Lock()
AUDIO = DATA / "audio"


_verrou_chargement = threading.Lock()   # un seul chargement du modèle, même si deux demandes arrivent en même temps
_chargement = threading.Event()


def _modele_stt():
    global _stt
    if _stt is None:
        with _verrou_chargement:
            if _stt is None:
                _chargement.set()
                try:
                    from faster_whisper import WhisperModel
                    _stt = WhisperModel(CFG["voix"]["stt_model"], device="cpu", compute_type="int8",
                                        cpu_threads=int(CFG["voix"].get("stt_threads", 8)), download_root=str(DATA / "whisper"))
                finally:
                    _chargement.clear()
    return _stt


def etat_moteur() -> dict:
    """Pour les clients (Murmure) : le moteur est-il prêt, en cours de chargement, ou pas encore démarré ?"""
    return {"pret": _stt is not None, "chargement": _chargement.is_set(), "modele": CFG["voix"]["stt_model"]}


def lancer_chargement() -> None:
    """Démarre le chargement en arrière-plan s'il n'a pas commencé (ne bloque pas l'appelant)."""
    if _stt is None and not _chargement.is_set():
        threading.Thread(target=_modele_stt, daemon=True, name="chargement-stt").start()


_stt_commande = None


def _modele_commande():
    """Modèle plus léger pour les ordres vocaux courts (latence) ; Murmure garde le modèle précis de `stt_model`."""
    global _stt_commande
    nom = CFG["voix"].get("stt_model_commande")
    if not nom or nom == CFG["voix"]["stt_model"]:
        return _modele_stt()
    if _stt_commande is None:
        with _verrou_chargement:
            if _stt_commande is None:
                from faster_whisper import WhisperModel
                _stt_commande = WhisperModel(nom, device="cpu", compute_type="int8",
                                             cpu_threads=int(CFG["voix"].get("stt_threads", 8)), download_root=str(DATA / "whisper"))
    return _stt_commande


def _voix():
    global _tts
    if _tts is None:
        from piper import PiperVoice
        _tts = PiperVoice.load(str(DATA / "voix" / f"{CFG['voix']['tts_voice']}.onnx"))
    return _tts


def prechauffer() -> None:
    _modele_stt()
    _voix()


def transcrire(source, langue: str | None = "fr", rapide: bool = False) -> str:
    """source : chemin, bytes (webm/ogg/wav…) ou tableau numpy float32 16 kHz.
    Moteur UNIQUE : Murmure (/api/dictee) et les demandes vocales d'ORIS passent ici, avec les mêmes poids, les mêmes
    réglages et la même bibliothèque (vocabulaire + corrections), relue à chaque appel."""
    if isinstance(source, (bytes, bytearray)):
        source = io.BytesIO(source)
    from . import bibliotheque
    with _verrou_stt:
        vocab = ", ".join(bibliotheque.vocabulaire())
        # Pas de `hotwords` : mesuré le 18/11, ils font halluciner large-v3-turbo (« RAPELLE-MAIL » répété).
        segments, _ = (_modele_commande() if rapide else _modele_stt()).transcribe(
            source, language=langue, beam_size=1, vad_filter=True, condition_on_previous_text=False,
            # Le « prompt » oriente Whisper vers les mots de Romain (écoles, outils, projets, prénoms).
            initial_prompt=("ORIS, rappelle-moi demain à 14 h. Ajoute à mes tâches. Qu'est-ce que j'ai demain ? "
                            + (f"Vocabulaire : {vocab}." if vocab else ""))[:800])
        texte = " ".join(s.text.strip() for s in segments).strip()
        return bibliotheque.appliquer(texte)


def _pour_la_voix(texte: str) -> str:
    t = re.sub(r"[*_#`>|]", "", texte)
    t = re.sub(r"\b(\d{1,2}) h (\d{2})\b", r"\1 heure \2", t)
    t = re.sub(r"\b1 h\b", "1 heure", t)
    t = re.sub(r"\b(\d{1,2}) h\b", r"\1 heures", t)
    return t


PAUSE_PARAGRAPHE = 0.8   # secondes, entre les parties d'un briefing (lignes vides)
PAUSE_PHRASE = 0.3

_eleven_hs_jusqua = 0.0   # horloge monotone : après un refus (quota, plan, réseau) on reste sur Piper jusque-là


def _eleven_actif(texte: str) -> bool:
    """ElevenLabs seulement si demandé, clé présente, hors tests, et réponse assez courte pour ménager le quota."""
    v = CFG["voix"]
    if v.get("moteur") != "elevenlabs" or os.getenv("ORIS_DATA") or not os.getenv("ELEVENLABS_API_KEY"):
        return False
    return time.monotonic() >= _eleven_hs_jusqua and len(texte) <= int(v.get("elevenlabs_max_caracteres", 600))


def _eleven_phrase(phrase: str):
    import httpx
    import numpy as np
    v = CFG["voix"]
    r = httpx.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{v['elevenlabs_voice_id']}", params={"output_format": "pcm_24000"},
        headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}, timeout=20,
        json={"text": phrase, "model_id": v.get("elevenlabs_modele", "eleven_flash_v2_5"), "language_code": "fr",
              "voice_settings": {"speed": min(1.2, max(0.7, float(v.get("elevenlabs_vitesse", 1.2))))}})
    r.raise_for_status()
    return np.frombuffer(r.content, dtype=np.int16), 24000


_fish_hs_jusqua = 0.0   # idem pour Fish Audio


def _fish_actif() -> bool:
    return (CFG["voix"].get("moteur") == "fish" and not os.getenv("ORIS_DATA") and bool(os.getenv("FISH_API_KEY"))
            and time.monotonic() >= _fish_hs_jusqua)


def _fish_phrase(phrase: str):
    import httpx
    import numpy as np
    v = CFG["voix"]
    r = httpx.post(
        "https://api.fish.audio/v1/tts",
        headers={"Authorization": f"Bearer {os.environ['FISH_API_KEY']}", "model": v.get("fish_modele", "s2.1-pro-free")},
        json={"text": phrase, "reference_id": v["fish_reference_id"], "format": "pcm", "sample_rate": 24000,
              "latency": "balanced",
              "prosody": {"speed": min(2.0, max(0.5, float(v.get("fish_vitesse", 1.3))))}}, timeout=30)
    r.raise_for_status()
    return np.frombuffer(r.content, dtype=np.int16), 24000


def _audio_phrase(phrase: str, cfg, eleven: bool):
    """(audio int16, taux) d'une phrase : Fish Audio ou ElevenLabs si possible, sinon Piper (hors ligne, gratuit)."""
    global _eleven_hs_jusqua, _fish_hs_jusqua
    import numpy as np
    from . import db
    v = CFG["voix"]
    if _fish_actif():
        try:
            return _fish_phrase(_pour_la_voix(phrase))
        except Exception as e:  # noqa: BLE001 — crédit épuisé, fin de l'offre gratuite, réseau coupé : Piper prend le relais
            _fish_hs_jusqua = time.monotonic() + (60 if isinstance(e, __import__("httpx").TransportError) else 900)
            db.journaliser("voix.fish", f"repli sur Piper : {type(e).__name__} {getattr(getattr(e, 'response', None), 'text', '')[:160]}", ok=False)
    if v.get("moteur") == "chatterbox":
        import subprocess
        import tempfile
        try:
            installation = Path(v["chatterbox_dossier"]).resolve(strict=True)
            with _verrou_tts, tempfile.TemporaryDirectory() as tmp:
                wav = Path(tmp) / "phrase.wav"
                commande = [str(installation / "venv-chatterbox/Scripts/python.exe"),
                            str(installation / "phrase_oris.py"), str(wav)]
                if v.get("chatterbox_reference"):
                    commande.append(v["chatterbox_reference"])
                subprocess.run(commande, input=_pour_la_voix(phrase).encode("utf-8"),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=float(v.get("chatterbox_timeout", 120)), check=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
                with wave.open(str(wav), "rb") as lecteur:
                    if lecteur.getsampwidth() != 2 or lecteur.getnchannels() != 1 or not lecteur.getnframes():
                        raise ValueError("Format audio Chatterbox")
                    return np.frombuffer(lecteur.readframes(lecteur.getnframes()), dtype="<i2"), lecteur.getframerate()
        except (OSError, KeyError, ValueError, wave.Error, EOFError, subprocess.SubprocessError) as erreur:
            db.journaliser("voix.chatterbox", f"Repli Piper : {type(erreur).__name__}", ok=False)
    if eleven and time.monotonic() >= _eleven_hs_jusqua:
        try:
            return _eleven_phrase(_pour_la_voix(phrase))
        except Exception as e:  # noqa: BLE001 — plan gratuit, quota épuisé, réseau coupé : Piper prend le relais
            _eleven_hs_jusqua = time.monotonic() + (60 if isinstance(e, __import__("httpx").TransportError) else 900)
            db.journaliser("voix.elevenlabs", f"repli sur Piper : {type(e).__name__} {getattr(getattr(e, 'response', None), 'text', '')[:160]}", ok=False)
    with _verrou_tts:
        morceaux = [(c.audio_int16_array, c.sample_rate) for c in _voix().synthesize(_pour_la_voix(phrase), syn_config=cfg)]
    if not morceaux:
        return np.zeros(1, dtype=np.int16), 22050
    return np.concatenate([m[0] for m in morceaux]), morceaux[0][1]


def _vers_taux(audio, de: int, vers: int):
    import numpy as np
    if de == vers or not audio.size:
        return audio
    n = int(audio.size * vers / de)
    return np.interp(np.linspace(0, audio.size - 1, n), np.arange(audio.size), audio).astype(np.int16)


def synthetiser(texte: str) -> Path:
    """Écrit un WAV dans data/audio et renvoie son chemin. Les lignes vides deviennent des pauses longues, les fins
    de phrase des pauses courtes : la voix respire au lieu d'enchaîner d'un trait."""
    import numpy as np
    from piper import SynthesisConfig
    chemin = AUDIO / f"{uuid.uuid4().hex}.wav"
    v = CFG["voix"]
    cfg = SynthesisConfig(length_scale=1.0 / max(0.5, float(v["tts_vitesse"])),
                          noise_scale=float(v.get("expressivite", 0.75)), noise_w_scale=float(v.get("rythme", 0.95)))
    morceaux, taux, eleven = [], None, _eleven_actif(texte)
    for paragraphe in [p for p in re.split(r"\n\s*\n", texte) if p.strip()]:
        for phrase in [s for s in re.split(r"(?<=[.!?…])\s+", paragraphe.strip()) if s.strip()]:
            audio, taux_p = _audio_phrase(phrase, cfg, eleven)
            taux = taux or taux_p
            morceaux.append(_vers_taux(audio, taux_p, taux))
            morceaux.append(np.zeros(int(taux * PAUSE_PHRASE), dtype=np.int16))
        morceaux.append(np.zeros(int((taux or 22050) * (PAUSE_PARAGRAPHE - PAUSE_PHRASE)), dtype=np.int16))
    taux = taux or 22050
    with wave.open(str(chemin), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(taux)
        w.writeframes((np.concatenate(morceaux) if morceaux else np.zeros(1, dtype=np.int16)).tobytes())
    _menage()
    return chemin


def _menage(age_s: int = 3600) -> None:
    limite = time.time() - age_s
    for f in AUDIO.glob("*.wav"):
        try:
            if f.stat().st_mtime < limite:
                f.unlink()
        except OSError:
            pass


def jouer(chemin: Path) -> None:
    """Lecture sur les haut-parleurs du PC (rappels, raccourci clavier)."""
    import numpy as np
    import sounddevice as sd
    with wave.open(str(chemin), "rb") as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        rate = w.getframerate()
    sd.play(data, rate, device=audio_index("sortie"))
    sd.wait()


def dire_en_flux(texte: str) -> int:
    """Lit la réponse phrase par phrase : la 1re phrase part dès qu'elle est synthétisée, pendant que les suivantes se
    préparent. Renvoie le délai (ms) avant le premier son."""
    import queue

    import numpy as np
    import sounddevice as sd
    from piper import SynthesisConfig
    v = CFG["voix"]
    cfg = SynthesisConfig(length_scale=1.0 / max(0.5, float(v["tts_vitesse"])),
                          noise_scale=float(v.get("expressivite", 0.75)), noise_w_scale=float(v.get("rythme", 0.95)))
    file: queue.Queue = queue.Queue(maxsize=3)
    debut = time.perf_counter()
    eleven = _eleven_actif(texte)

    def produire():
        try:
            for paragraphe in [p for p in re.split(r"\n\s*\n", texte) if p.strip()]:
                for phrase in [s for s in re.split(r"(?<=[.!?…])\s+", paragraphe.strip()) if s.strip()]:
                    audio, taux = _audio_phrase(phrase, cfg, eleven)
                    file.put((np.concatenate([audio, np.zeros(int(taux * PAUSE_PHRASE), dtype=np.int16)]), taux))
        finally:
            file.put(None)

    threading.Thread(target=produire, daemon=True, name="synthese-flux").start()
    premier_ms = -1
    while (element := file.get()) is not None:
        if premier_ms < 0:
            premier_ms = round((time.perf_counter() - debut) * 1000)
        sd.play(*element, device=audio_index("sortie"))
        sd.wait()
    return max(premier_ms, 0)


def dire(texte: str) -> None:
    jouer(synthetiser(texte))
