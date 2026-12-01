"""Réveil : musique (fichier que Romain possède) avec montée progressive du volume, puis briefing lu à voix haute.

- Test à la demande : « ORIS, lance le réveil maintenant » ou bouton dans la fenêtre.
- Alarme automatique : seulement si `reveil.actif` est mis à true par Romain (false par défaut).
- Jamais de son pendant les heures calmes (`silence.*`). Arrêt : « arrête le réveil » ou bouton.
Le volume monté est celui d'ORIS ; le volume général de Windows doit être audible.
"""
from __future__ import annotations
from .peripheriques import audio_index

import os
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from . import db
from .config import CFG
from .timeparse import TZ

TAUX = 44100
_arret = threading.Event()
_fil: threading.Thread | None = None


class ErreurReveil(RuntimeError):
    pass


def en_cours() -> bool:
    return _fil is not None and _fil.is_alive()


def spotify_uri() -> str:
    """`reveil.spotify` accepte un lien open.spotify.com ou une adresse spotify:track:… ; renvoie l'adresse spotify:…"""
    s = (CFG["reveil"].get("spotify") or "").strip()
    m = re.search(r"(track|playlist|album)[/:]([A-Za-z0-9]{22})", s)
    return f"spotify:{m.group(1)}:{m.group(2)}" if m else ""


def _audio(fn, *args):
    """Exécute un réglage de volume Windows (COM) dans un fil à part. Mélangé dans le même fil aux notifications
    Windows (WinRT), il faisait planter Python (violation d'accès dans _winrt, constaté le 17/11)."""
    res: dict = {}

    def fil():
        import comtypes
        comtypes.CoInitialize()
        try:
            res["v"] = fn(*args)
        except Exception as e:  # noqa: BLE001 — le réveil continue même si le volume ne se règle pas
            db.journaliser("reveil.volume.erreur", f"{type(e).__name__}: {e}", ok=False)
        finally:
            comtypes.CoUninitialize()
    t = threading.Thread(target=fil, daemon=True)
    t.start()
    t.join(10)
    return res.get("v")


def _volume_general(niveau: float) -> None:
    """Volume général de Windows (0 à 1), réglé directement : précis, sans appuis de touches."""
    from pycaw.pycaw import AudioUtilities
    AudioUtilities.GetSpeakers().EndpointVolume.SetMasterVolumeLevelScalar(max(0.0, min(1.0, niveau)), None)


def volume_spotify(niveau: float) -> bool:
    """Volume propre à Spotify dans le mélangeur de Windows (la voix d'ORIS n'est pas touchée)."""
    from pycaw.pycaw import AudioUtilities
    ok = False
    for s in AudioUtilities.GetAllSessions():
        if s.Process and s.Process.name().lower() == "spotify.exe":
            s.SimpleAudioVolume.SetMasterVolume(max(0.0, min(1.0, niveau)), None)
            ok = True
    return ok


def _spotify(montee: float) -> None:
    """Ouvre le titre dans Spotify, lance la lecture et monte le volume général de `volume_depart` à `volume_cible`.
    La musique continue ensuite : elle est seulement baissée pendant que l'ORIS parle (voir `_routine`)."""
    from .outils import pc
    r = CFG["reveil"]
    depart, cible = float(r["volume_depart"]), float(r.get("volume_cible", 0.75))
    _audio(_volume_general, depart)
    os.startfile(spotify_uri())  # noqa: S606 — adresse spotify: construite ici à partir d'un identifiant validé
    if _arret.wait(6):           # le temps que Spotify ouvre la page du titre
        return
    pc._touche(pc.TOUCHES["lecture_pause"])
    _audio(volume_spotify, 1.0)
    pas = 20
    for i in range(1, pas + 1):
        if _arret.wait(montee / pas):
            return
        _audio(_volume_general, depart + (cible - depart) * i / pas)


def fichier() -> Path:
    f = CFG["reveil"]["fichier_musique"]
    if not f:
        raise ErreurReveil("Aucune musique n'est choisie : indique un lien Spotify (reveil.spotify) ou un fichier (reveil.fichier_musique) dans config.json.")
    p = Path(f).expanduser()
    if not p.is_file():
        raise ErreurReveil(f"Le fichier musical est introuvable : {p}.")
    return p


def decoder(chemin: Path, duree_s: float) -> np.ndarray:
    """Décode le début du fichier (mp3, m4a, flac, wav, ogg…) en stéréo float32 44,1 kHz."""
    import av
    morceaux, total, besoin = [], 0, int(duree_s * TAUX)
    with av.open(str(chemin)) as conteneur:
        flux = next((s for s in conteneur.streams if s.type == "audio"), None)
        if flux is None:
            raise ErreurReveil("Ce fichier ne contient pas de piste audio.")
        conv = av.AudioResampler(format="flt", layout="stereo", rate=TAUX)
        for trame in conteneur.decode(flux):
            for t in conv.resample(trame):
                bloc = t.to_ndarray().reshape(-1, 2)
                morceaux.append(bloc)
                total += len(bloc)
            if total >= besoin:
                break
    if not morceaux:
        raise ErreurReveil("Impossible de lire ce fichier audio.")
    return np.concatenate(morceaux)[:besoin].astype(np.float32)


def gains(n: int, depart: float, montee_s: float, fondu_s: float = 3.0) -> np.ndarray:
    """Courbe de volume : de `depart` à 1 pendant `montee_s`, palier, puis fondu de sortie."""
    t = np.arange(n) / TAUX
    g = depart + (1.0 - depart) * np.clip(t / max(montee_s, 0.1), 0, 1)
    fin = np.clip((n / TAUX - t) / fondu_s, 0, 1)
    return (g * fin).astype(np.float32)


_mix = {"gain": 1.0}   # baissé pendant que l'ORIS parle : la musique continue dessous


def _jouer(audio: np.ndarray):
    """Lance la musique sans bloquer ; renvoie (flux, événement de fin). La voix d'ORIS peut jouer en même temps."""
    import sounddevice as sd
    pos = 0

    def rappel(sortie, trames, _temps, _etat):
        nonlocal pos
        bloc = audio[pos:pos + trames] * _mix["gain"]
        sortie[:len(bloc)] = bloc
        sortie[len(bloc):] = 0
        pos += trames
        if pos >= len(audio) or _arret.is_set():
            raise sd.CallbackStop

    fini = threading.Event()
    flux = sd.OutputStream(device=audio_index("sortie"), samplerate=TAUX, channels=2, dtype="float32", callback=rappel, finished_callback=fini.set)
    flux.start()
    return flux, fini


def _routine(test: bool) -> None:
    from . import brain, mode, scheduler, voice
    r = CFG["reveil"]
    if not test and mode.discret():
        mode.regler(False)   # le matin, ORIS redevient disponible (le mode discret de la veille ne bloque pas le réveil)
    try:
        montee = min(float(r["montee_secondes"]), 20.0) if test else float(r["montee_secondes"])
        duree = montee + 10 if test else max(float(r["duree_musique_secondes"]), montee + 5)
        spotify = bool(spotify_uri())
        bas = float(r.get("volume_musique_pendant_voix", 0.25))
        flux = fini = None
        if spotify:
            _spotify(montee)
        else:
            # Volume Windows réglé au niveau final ; la montée se fait dans le signal (de départ/final à 100 %).
            depart, cible = float(r["volume_depart"]), float(r.get("volume_cible", 0.75))
            _audio(_volume_general, cible)
            audio = decoder(fichier(), 60 if test else max(float(r["duree_musique_secondes"]), montee + 30))
            audio = audio * gains(len(audio), depart / max(cible, 0.01), montee)[:, None]
            _mix["gain"] = 1.0
            flux, fini = _jouer(audio)
        _arret.wait(montee + 5)   # quelques secondes de musique au volume final avant de parler
        if _arret.is_set():
            db.journaliser("reveil.arrete")
            return
        texte = brain.briefing().texte
        scheduler.publier("ORIS — réveil", texte)
        if spotify:
            _audio(volume_spotify, bas)   # la musique continue, plus bas
        _mix["gain"] = bas
        try:
            voice.dire(texte)
        finally:
            _mix["gain"] = 1.0
            if spotify:
                _audio(volume_spotify, 1.0)
        if fini is not None:   # fichier local : la musique continue jusqu'au bout (ou « arrête le réveil »)
            while not fini.wait(0.5) and not _arret.is_set():
                pass
            flux.close()
        db.journaliser("reveil.termine", "test" if test else "automatique")
    except Exception as e:  # noqa: BLE001
        db.journaliser("reveil.erreur", f"{type(e).__name__}: {e}", ok=False)
        scheduler.publier("ORIS — réveil", f"Le réveil a échoué : {e}")


def lancer(test: bool = True) -> str:
    global _fil
    from . import scheduler
    if en_cours():
        return "Le réveil est déjà en cours. Dis « arrête le réveil » pour le couper."
    if test and scheduler.heures_calmes():   # le vrai réveil sonne à l'heure choisie, même avant la fin des heures calmes
        raise ErreurReveil(f"Nous sommes dans les heures calmes ({CFG['silence']['debut']} à {CFG['silence']['fin']}) : pas de son.")
    if not spotify_uri():
        fichier()  # échoue tout de suite, avec un message clair, si la musique manque
    _arret.clear()
    _fil = threading.Thread(target=_routine, args=(test,), daemon=True, name="reveil")
    _fil.start()
    db.journaliser("reveil.lance", "test" if test else "automatique")
    return "C'est parti : la musique monte doucement, puis je te donne ton briefing."


def arreter() -> str:
    if not en_cours():
        return "Aucun réveil en cours."
    _arret.set()
    try:
        import sounddevice as sd
        sd.stop()
    except Exception:  # noqa: BLE001
        pass
    if spotify_uri():
        from .outils import pc
        pc._touche(pc.TOUCHES["lecture_pause"])
    return "Réveil arrêté."


# --- heure de réveil adaptée à la journée --------------------------------------------
_ROUTINE = re.compile(r"sommeil|bilan du jour|pause|déjeuner|dejeuner", re.I)


def _hm(texte: str) -> tuple[int, int]:
    h, m = (int(x) for x in texte.split(":"))
    return h, m


def _a(jour, hm: tuple[int, int]) -> datetime:
    return datetime(jour.year, jour.month, jour.day, hm[0], hm[1], tzinfo=TZ)


def proposer(jour) -> tuple[str, str]:
    """Heure de réveil proposée pour `jour` (HH:MM) et sa raison, d'après l'agenda. Règles, dans l'ordre :
    engagement avant midi -> `marge_minutes` avant ; sinon fin du « Sommeil » de l'agenda, ou `heure_sans_cours` ;
    veille tardive (engagement fini après 23 h) -> au moins 8 h de nuit. Toujours entre `plus_tot` et `plus_tard`."""
    from . import integrations as integ
    from .brain import _heure_parlee, titre_parle
    r = CFG["reveil"]
    debut = _a(jour, (0, 0))
    evs = [e for e in integ.evenements(debut - timedelta(hours=12), debut + timedelta(days=1)) if not e.journee]
    du_jour = [e for e in evs if e.debut >= debut and not _ROUTINE.search(e.titre)]
    if du_jour and du_jour[0].debut < debut + timedelta(hours=12):
        premier = du_jour[0]
        h = premier.debut - timedelta(minutes=int(r.get("marge_minutes", 60)))
        raison = f"votre premier engagement, {titre_parle(premier.titre)}, est à {_heure_parlee(premier.debut)}"
    else:
        sommeil = [e for e in evs if re.search("sommeil", e.titre, re.I)
                   and debut + timedelta(hours=5) <= e.fin <= debut + timedelta(hours=11)]
        if sommeil:
            h, raison = sommeil[0].fin, "c'est la fin de votre sommeil prévu dans l'agenda"
        else:
            h, raison = _a(jour, _hm(r.get("heure_sans_cours", "08:30"))), "vous n'avez rien de prévu tôt"
        veille = [e for e in evs if e.debut < debut and not _ROUTINE.search(e.titre)
                  and e.fin >= debut - timedelta(hours=1)]
        if veille and max(e.fin for e in veille) + timedelta(hours=8) > h:
            h, raison = max(e.fin for e in veille) + timedelta(hours=8), "vous vous êtes couché tard, je vous laisse huit heures de nuit"
    h = min(max(h, _a(jour, _hm(r.get("plus_tot", "06:00")))), _a(jour, _hm(r.get("plus_tard", "10:00"))))
    h = h.replace(minute=h.minute - h.minute % 5)   # arrondi aux 5 minutes
    return f"{h:%H:%M}", raison


def fixer(jour, heure: str | None, source: str, raison: str = "") -> None:
    """Enregistre l'heure de `jour` (None = pas de réveil) et cale la sortie de veille de Windows 2 minutes avant."""
    db.ex("INSERT OR REPLACE INTO reveil_jours(jour, heure, source, raison, maj) VALUES (?,?,?,?,?)",
          (jour.isoformat(), heure or "", source, raison, db.maintenant()))
    db.journaliser("reveil.heure", f"{jour.isoformat()} -> {heure or 'aucun'} ({source})")
    if heure:
        planifier_tache(heure)


def heure_du(jour) -> str | None:
    """Heure retenue pour `jour` : choix enregistré, sinon calcul (mode adaptatif) ou heure fixe. None = pas de réveil.
    Une proposition du soir restée sans réponse ne s'applique pas si `sans_reponse` vaut "rien" (choix de Romain)."""
    r = db.q("SELECT heure, source FROM reveil_jours WHERE jour=?", (jour.isoformat(),))
    if r:
        if r[0]["source"] == "proposition" and CFG["reveil"].get("sans_reponse", "rien") == "rien":
            return None
        return r[0]["heure"] or None
    if CFG["reveil"].get("mode", "adaptatif") == "adaptatif":
        try:
            return proposer(jour)[0]
        except Exception as e:  # noqa: BLE001 — agenda injoignable : heure fixe de secours
            db.journaliser("reveil.proposition.erreur", f"{type(e).__name__}: {e}", ok=False)
    return CFG["reveil"]["heure"]


def planifier_tache(heure: str) -> None:
    """Déplace le déclencheur de la tâche Windows « ORIS - reveil » (créée avec l'accord de Romain) à heure - 2 min."""
    from .outils import SIMULATION
    if SIMULATION.get():
        return
    import subprocess
    h = datetime(2000, 1, 1, *_hm(heure)) - timedelta(minutes=2)
    cmd = f"Set-ScheduledTask -TaskName 'ORIS - reveil' -Trigger (New-ScheduledTaskTrigger -Daily -At '{h:%H:%M}') | Out-Null"
    p = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True, timeout=30,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    db.journaliser("reveil.tache", f"sortie de veille à {h:%H:%M}", ok=p.returncode == 0)


def question_soir(maintenant: datetime | None = None) -> bool:
    """Chaque soir à `heure_question` : propose l'heure de demain, à l'oral et par notification, une fois par jour."""
    from . import brain, scheduler
    r = CFG["reveil"]
    now = maintenant or datetime.now(TZ)
    if not r["actif"] or now.strftime("%H:%M") < r.get("heure_question", "21:15"):
        return False
    demain = now.date() + timedelta(days=1)
    if db.q("SELECT 1 FROM journal WHERE action='reveil.question' AND detail=?", (demain.isoformat(),)):
        return False
    db.journaliser("reveil.question", demain.isoformat())
    if db.q("SELECT 1 FROM reveil_jours WHERE jour=? AND source IN ('confirme','manuel')", (demain.isoformat(),)):
        return False   # Romain a déjà choisi
    heure, raison = proposer(demain)
    fixer(demain, heure, "proposition", raison)
    try:
        brain.preparer_cache(demain)   # météo, agenda, tâches et mails de demain, au cas où le Wi-Fi manquerait au réveil
    except Exception as e:  # noqa: BLE001
        db.journaliser("briefing.cache.erreur", f"{type(e).__name__}: {e}", ok=False)
    _demander(demain, f"Demain, {raison}. Je vous propose un réveil à {brain._dire_heure(heure)}. Cela vous convient, monsieur ?")
    return True


def _demander(jour, texte: str) -> None:
    """Pose la question à voix haute, puis ouvre le micro pour UNE réponse (comme un appui sur Ctrl+Alt+O)."""
    from . import brain, mode, ptt, scheduler
    brain.attendre_reponse_reveil(jour)
    scheduler.publier("ORIS — réveil de demain", texte, parler=True)
    if not scheduler.heures_calmes() and not mode.discret():
        ptt.commencer()


def relance_soir(maintenant: datetime | None = None) -> bool:
    """À `heure_relance` (22 h) : si la proposition de 21 h 15 est restée sans réponse, ORIS redemande, une fois."""
    from . import brain
    r = CFG["reveil"]
    now = maintenant or datetime.now(TZ)
    if not r["actif"] or now.strftime("%H:%M") < r.get("heure_relance", "22:00"):
        return False
    demain = now.date() + timedelta(days=1)
    ligne = db.q("SELECT heure, raison FROM reveil_jours WHERE jour=? AND source='proposition'", (demain.isoformat(),))
    if not ligne or db.q("SELECT 1 FROM journal WHERE action='reveil.relance' AND detail=?", (demain.isoformat(),)):
        return False
    db.journaliser("reveil.relance", demain.isoformat())
    _demander(demain, "Vous ne m'avez toujours pas dit à quelle heure vous réveiller, monsieur. "
                      f"Demain, {ligne[0]['raison']}. Je vous propose {brain._dire_heure(ligne[0]['heure'])}. Que préférez-vous ?")
    return True


def verifier_automatique(maintenant: datetime | None = None) -> bool:
    """Appelé par le planificateur. Déclenche une fois par jour, dans les 10 minutes après l'heure retenue."""
    r = CFG["reveil"]
    if not r["actif"]:
        return False
    now = maintenant or datetime.now(TZ)
    heure = heure_du(now.date())
    if not heure:
        return False
    h, m = _hm(heure)
    ecart = (now - now.replace(hour=h, minute=m, second=0, microsecond=0)).total_seconds()
    jour = now.date().isoformat()
    if not 0 <= ecart < 600 or db.q("SELECT 1 FROM journal WHERE action='reveil.jour' AND detail=?", (jour,)):
        return False
    db.journaliser("reveil.jour", jour)
    try:
        lancer(test=False)
        return True
    except ErreurReveil as e:
        db.journaliser("reveil.erreur", str(e), ok=False)
        return False
