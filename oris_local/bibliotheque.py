"""Bibliothèque personnelle de Romain : source UNIQUE du vocabulaire, des corrections d'orthographe et des exemples de style.

Un seul fichier, `data/bibliotheque.json`, lu par la transcription d'ORIS (donc aussi par Murmure, qui transcrit via ORIS)
et modifié depuis ORIS ou Murmure (qui passe par l'API d'ORIS). Chaque lecture compare la date du fichier : une entrée
ajoutée d'un côté sert à la dictée suivante de l'autre, sans redémarrage.

Trois choses distinctes, jamais mélangées :
- les `termes` : vocabulaire et corrections (« Horis » -> « ORIS »), appliqués à toute transcription ;
- les `exemples` : un brouillon et la version que Romain préfère, rangés PAR MODE (amis ≠ mails), ajoutés seulement
  quand il le demande explicitement ;
- l'entraînement acoustique : n'existe pas ici (aucun audio n'est conservé).
"""
from __future__ import annotations

import json
import os
import re
import threading
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path

from .config import CFG, DATA

FICHIER = DATA / "bibliotheque.json"
MODES = ("fidele", "naturel", "professionnel", "mail")
CATEGORIES = ("nom", "acronyme", "cours", "projet", "collegue", "outil", "client", "entreprise", "autre")
_VERROU = threading.RLock()
_cache: dict = {"cle": None, "donnees": None}

# Mots français très courants : corriger l'un d'eux partout risquerait de casser une autre phrase.
MOTS_COURANTS = frozenset("""
a à au aux avec ce ces c'est ça cela celui celle cet cette chez comme dans de des du donc dont elle elles en est et eux
il ils je la le les leur leurs lui ma mais me même mes moi mon ne ni nos notre nous on ou où par pas plus pour qu que
qui sa sans se ses si son sur ta te tes toi ton tu un une vos votre vous y bon bien mal oui non fait faire dit dire
voir vu va vais vas vont veux veut peux peut sais sait pense mets met mis prend pris donne donné trouve passe reste
rends rend ouvre ferme lance arrête parle appelle écoute regarde cherche attend demande réponds répond suis sont
était sera avoir être eu été jour mois an année semaine soir matin midi heure temps fois cas chose choses gens monde
vie main mot mots nom page porte ligne lien livre cours classe note notes test projet travail école salle groupe
rien tout tous toute toutes tel quel quelle autre autres aussi alors ainsi après avant depuis pendant encore déjà
jamais toujours souvent parfois peu très trop assez beaucoup moins ici là demain hier aujourd'hui maintenant
""".split())
_COURANTS_NORM: frozenset[str] | None = None

_MOTS_VIDES = frozenset("""
le la les un une des de du en au aux et ou mais pour par sur dans avec sans que qui quoi dont où il elle on je tu
nous vous ils elles mon ma mes ton ta tes son sa ses notre votre leur leurs ce cet cette ces
""".split())


class ErreurBiblio(Exception):
    """`code` : valeur stable lisible par un client (« contexte_requis », « existe », « introuvable », « invalide »)."""

    def __init__(self, code: str, message: str, **plus):
        super().__init__(message)
        self.code, self.message, self.plus = code, message, plus


def _norm(t: str) -> str:
    """Minuscules sans accents : sert uniquement à comparer."""
    return unicodedata.normalize("NFD", t.casefold()).encode("ascii", "ignore").decode()


def _maintenant() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _vide() -> dict:
    return {"version": 1, "termes": [], "exemples": []}


def _migrer() -> dict:
    """Première ouverture : reprend le vocabulaire de config.json et les corrections de l'ancien lexique.json.
    Rien n'est inventé ; les anciens fichiers ne sont ni modifiés ni supprimés (ils ne sont simplement plus lus)."""
    d = _vide()
    vus: set[str] = set()
    ancien = Path(__file__).with_name("lexique.json")
    if ancien.exists():
        try:
            for entendu, voulu in json.loads(ancien.read_text(encoding="utf-8")).items():
                d["termes"].append(_terme(voulu, entendu, "autre", "", "migration"))
                vus.add(_norm(voulu))
        except (OSError, ValueError):
            pass
    for mot in CFG["voix"].get("vocabulaire", []):
        if _norm(mot) not in vus:
            d["termes"].append(_terme(mot, "", "autre", "", "migration"))
            vus.add(_norm(mot))
    return d


def _terme(voulu: str, entendu: str, categorie: str, contexte, source: str) -> dict:
    return {"id": uuid.uuid4().hex[:8], "entendu": entendu, "voulu": voulu, "categorie": categorie,
            "contexte": _mots_contexte(contexte), "source": source, "cree": _maintenant()}


def _mots_contexte(texte) -> list[str]:
    brut = texte if isinstance(texte, list) else re.findall(r"[\wÀ-ÿ'-]+", str(texte))
    return [m for m in dict.fromkeys(x.strip().casefold() for x in brut)
            if len(m) >= 3 and _norm(m) not in _MOTS_VIDES]


def _ecrire(d: dict) -> None:
    tmp = FICHIER.with_name(f"{FICHIER.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, FICHIER)   # remplacement atomique : un lecteur voit l'ancien ou le nouveau fichier, jamais la moitié
    _cache["cle"] = None


def charger() -> dict:
    with _VERROU:
        try:
            st = FICHIER.stat()
            cle = (st.st_mtime_ns, st.st_size)
        except OSError:
            d = _migrer()
            _ecrire(d)
            return d
        if _cache["cle"] != cle:
            try:
                d = json.loads(FICHIER.read_text(encoding="utf-8"))
                d.setdefault("termes", [])
                d.setdefault("exemples", [])
            except (OSError, ValueError):
                # Fichier abîmé : on le met de côté au lieu de l'écraser.
                FICHIER.replace(FICHIER.with_suffix(f".abime-{datetime.now():%Y%m%d%H%M%S}.json"))
                d = _vide()
                _ecrire(d)
            st = FICHIER.stat()
            _cache.update(cle=(st.st_mtime_ns, st.st_size), donnees=d)
        return _cache["donnees"]


def _modifier(fn):
    with _VERROU:
        d = json.loads(json.dumps(charger()))   # copie : le cache n'est jamais modifié sur place
        res = fn(d)
        _ecrire(d)
        return res


# --- termes -------------------------------------------------------------------------
def termes() -> list[dict]:
    return list(charger()["termes"])


def est_mot_courant(mot: str) -> bool:
    global _COURANTS_NORM
    if _COURANTS_NORM is None:
        _COURANTS_NORM = frozenset(_norm(x) for x in MOTS_COURANTS)
    m = mot.strip()
    return bool(m) and " " not in m and (_norm(m) in _COURANTS_NORM or len(m) <= 3)


def _valider(voulu: str, entendu: str, categorie: str) -> tuple[str, str, str]:
    voulu, entendu = " ".join(voulu.split()), " ".join(entendu.split())
    if not voulu or len(voulu) > 80 or len(entendu) > 80:
        raise ErreurBiblio("invalide", "Le mot voulu est vide ou trop long (80 caractères au plus).")
    if entendu and entendu == voulu:
        raise ErreurBiblio("invalide", "La forme entendue et l'orthographe voulue sont identiques.")
    return voulu, entendu, categorie if categorie in CATEGORIES else "autre"


def ajouter_terme(voulu: str, entendu: str = "", categorie: str = "autre", contexte="", source: str = "manuel",
                  remplacer: bool = False) -> dict:
    """Ajoute un mot (vocabulaire seul) ou une correction (entendu -> voulu).
    Un vrai mot courant exige un contexte, sinon il serait remplacé partout, y compris dans d'autres phrases."""
    voulu, entendu, categorie = _valider(voulu, entendu, categorie)
    ctx = _mots_contexte(contexte)
    if entendu and est_mot_courant(entendu) and not ctx:
        raise ErreurBiblio("contexte_requis",
                           f"« {entendu} » est un mot courant : précise dans quel contexte le corriger "
                           "(un ou deux mots qui l'accompagnent), sinon il serait remplacé partout.", entendu=entendu)

    def faire(d):
        for t in d["termes"]:
            meme = (_norm(t["entendu"]) == _norm(entendu)) if entendu else (not t["entendu"] and _norm(t["voulu"]) == _norm(voulu))
            if meme:
                if not remplacer:
                    raise ErreurBiblio("existe", f"Déjà présent : « {t['entendu'] or t['voulu']} » → « {t['voulu']} ».", id=t["id"])
                t.update(voulu=voulu, categorie=categorie, contexte=ctx, source=source)
                return t
        t = _terme(voulu, entendu, categorie, ctx, source)
        d["termes"].append(t)
        return t
    return _modifier(faire)


def modifier_terme(tid: str, voulu: str | None = None, entendu: str | None = None, categorie: str | None = None,
                   contexte=None) -> dict:
    def faire(d):
        t = next((x for x in d["termes"] if x["id"] == tid), None)
        if t is None:
            raise ErreurBiblio("introuvable", "Entrée introuvable.")
        v, e, c = _valider(t["voulu"] if voulu is None else voulu, t["entendu"] if entendu is None else entendu,
                           t["categorie"] if categorie is None else categorie)
        ctx = t["contexte"] if contexte is None else _mots_contexte(contexte)
        if e and est_mot_courant(e) and not ctx:
            raise ErreurBiblio("contexte_requis", f"« {e} » est un mot courant : précise le contexte.", entendu=e)
        t.update(voulu=v, entendu=e, categorie=c, contexte=ctx)
        return t
    return _modifier(faire)


def supprimer_terme(tid: str) -> None:
    def faire(d):
        avant = len(d["termes"])
        d["termes"] = [t for t in d["termes"] if t["id"] != tid]
        if len(d["termes"]) == avant:
            raise ErreurBiblio("introuvable", "Entrée introuvable.")
    _modifier(faire)


def vocabulaire() -> list[str]:
    """Mots donnés à Whisper pour qu'il les reconnaisse : les orthographes voulues, sans doublon."""
    return list(dict.fromkeys(t["voulu"] for t in charger()["termes"]))


def _regex(entendu: str) -> re.Pattern:
    mots = [re.escape(m) for m in entendu.split()]
    return re.compile(r"(?<![\w])" + r"[\s-]+".join(mots) + r"(?![\w])", re.IGNORECASE)


def _contexte_present(ctx: list[str], phrase: str) -> bool:
    mots = re.findall(r"[\w-]+", _norm(phrase))   # l'apostrophe sépare les mots : « l'école » contient « école »
    for c in ctx:
        racine = _norm(c)[:max(3, len(_norm(c)) - 2)]   # « assistant » retrouve « assistants », « école » retrouve « écoles »
        if any(m.startswith(racine) for m in mots):
            return True
    return False


def appliquer(texte: str) -> str:
    """Applique les corrections à un texte. Une entrée à contexte ne s'applique que dans une phrase où l'un des mots
    de contexte apparaît."""
    corrections = sorted((t for t in charger()["termes"] if t["entendu"]), key=lambda t: -len(t["entendu"]))
    if not corrections or not texte:
        return texte
    sortie = []
    for phrase in re.split(r"(?<=[.!?…\n])", texte):
        for t in corrections:
            # Le contexte ne bloque que les vrais mots (« ces »…) ; pour un nom propre comme « Horis » il reste une indication.
            if t["contexte"] and est_mot_courant(t["entendu"]) and not _contexte_present(t["contexte"], phrase):
                continue
            phrase = _regex(t["entendu"]).sub(lambda _m, v=t["voulu"]: v, phrase)
        sortie.append(phrase)
    return "".join(sortie)


# --- exemples de style (par mode) -------------------------------------------------
def exemples(mode: str | None = None) -> list[dict]:
    return [e for e in charger()["exemples"] if mode is None or e["mode"] == mode]


def ajouter_exemple(mode: str, brouillon: str, version: str) -> dict:
    """Enregistre VOLONTAIREMENT une retouche : ce qu'ORIS avait proposé et ce que Romain préfère, pour ce mode seulement."""
    brouillon, version = brouillon.strip(), version.strip()
    if mode not in MODES:
        raise ErreurBiblio("invalide", "Mode inconnu.")
    if not brouillon or not version or len(brouillon) > 6000 or len(version) > 6000:
        raise ErreurBiblio("invalide", "Brouillon ou version vide ou trop long.")
    if brouillon == version:
        raise ErreurBiblio("invalide", "Aucune retouche : la version est identique à la proposition.")

    def faire(d):
        e = {"id": uuid.uuid4().hex[:8], "mode": mode, "brouillon": brouillon, "version": version, "cree": _maintenant()}
        d["exemples"].append(e)
        d["exemples"] = d["exemples"][-200:]
        return e
    return _modifier(faire)


def supprimer_exemple(eid: str) -> None:
    def faire(d):
        avant = len(d["exemples"])
        d["exemples"] = [e for e in d["exemples"] if e["id"] != eid]
        if len(d["exemples"]) == avant:
            raise ErreurBiblio("introuvable", "Exemple introuvable.")
    _modifier(faire)


def exemples_pour(mode: str, texte: str = "", n: int = 3) -> list[dict]:
    """Les exemples de CE mode les plus proches du texte à réécrire (mots communs), à égalité les plus récents."""
    mots = set(re.findall(r"\w{4,}", _norm(texte)))
    def score(e):
        return (len(mots & set(re.findall(r"\w{4,}", _norm(e["brouillon"])))), e["cree"])
    return sorted(exemples(mode), key=score, reverse=True)[:n]
