"""Pont Telegram : le téléphone de Romain parle à ORIS et reçoit ses notifications.

- Sortie seulement : ORIS interroge l'API Telegram (getUpdates), aucun port n'est ouvert, rien n'est exposé.
- Un seul interlocuteur : la conversation privée `TELEGRAM_CHAT_ID` (messages ET boutons). Tout le reste est ignoré.
- Une écriture externe n'est jamais exécutée par un texte : elle part avec son contenu exact et deux boutons.
- Silencieux tant que `demarrer()` n'a pas été appelé (jamais dans les tests) et pendant les simulations.
Jeton et identifiant : `.env` (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`).
"""
from __future__ import annotations

import json
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.request

from . import db, outils
from .config import CFG, DATA

API = "https://api.telegram.org/bot{jeton}/{methode}"
LONGUEUR_MAX = 4000          # la limite de Telegram est 4096 caractères par message
AGE_MAX_S = 300              # un message plus ancien (arrêt d'ORIS, file en attente) n'est plus exécuté
ATTENTE_SONDAGE_S = 50
FICHIER_OFFSET = DATA / "telegram_offset.txt"

_arret = threading.Event()
_sortie: queue.Queue = queue.Queue()
_actif = False               # vrai seulement entre demarrer() et arreter()
_fils: list[threading.Thread] = []
_repondre = None             # fonction(texte) -> dict (réponse d'ORIS), fournie par le serveur


class ErreurTelegram(RuntimeError):
    pass


def _jeton() -> str:
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def _chat() -> int | None:
    brut = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    return int(brut) if brut.lstrip("-").isdigit() else None


def _propre(texte: str) -> str:
    """Le jeton est dans l'adresse des requêtes : il ne doit jamais atterrir dans un journal ou une erreur."""
    j = _jeton()
    return texte.replace(j, "***") if j else texte


def _appel(methode: str, params: dict | None = None, delai: float = 15) -> object:
    requete = urllib.request.Request(API.format(jeton=_jeton(), methode=methode),
                                     data=json.dumps(params or {}).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(requete, timeout=delai) as r:
            rep = json.load(r)
    except urllib.error.HTTPError as e:
        raise ErreurTelegram(f"{methode} : HTTP {e.code}") from None
    except Exception as e:  # noqa: BLE001 — le texte des erreurs réseau peut contenir l'adresse, donc le jeton
        raise ErreurTelegram(f"{methode} : {type(e).__name__}") from None
    if not rep.get("ok"):
        raise ErreurTelegram(f"{methode} : {_propre(str(rep.get('description', 'refusé')))}")
    return rep["result"]


# --- sécurité : qui a le droit de parler à ORIS ---------------------------------------
def autorise(update: dict) -> bool:
    """Vrai seulement pour la conversation privée de Romain, pour un message comme pour un bouton."""
    chat = _chat()
    if chat is None:
        return False
    if "callback_query" in update:
        cb = update["callback_query"]
        message = cb.get("message") or {}
        return cb.get("from", {}).get("id") == chat and message.get("chat", {}).get("id") == chat
    m = update.get("message")
    if not m:
        return False
    return m.get("chat", {}).get("type") == "private" and m["chat"].get("id") == chat and m.get("from", {}).get("id") == chat


# --- envoi -----------------------------------------------------------------------------
def _morceaux(texte: str) -> list[str]:
    texte = texte.strip() or "(réponse vide)"
    out = []
    while len(texte) > LONGUEUR_MAX:
        coupe = texte.rfind("\n", 0, LONGUEUR_MAX)
        coupe = coupe if coupe > LONGUEUR_MAX // 2 else LONGUEUR_MAX
        out.append(texte[:coupe].rstrip())
        texte = texte[coupe:].lstrip()
    return out + [texte]


def _envoyer_texte(texte: str, boutons: list[list[dict]] | None = None, silencieux: bool = False) -> None:
    morceaux = _morceaux(texte)
    for i, morceau in enumerate(morceaux):
        params = {"chat_id": _chat(), "text": morceau, "disable_notification": silencieux}   # texte brut : pas de parse_mode
        if boutons and i == len(morceaux) - 1:
            params["reply_markup"] = {"inline_keyboard": boutons}
        _appel("sendMessage", params)


def _boutons(cid: int) -> list[list[dict]]:
    return [[{"text": "Confirmer", "callback_data": f"c:{cid}"}, {"text": "Annuler", "callback_data": f"r:{cid}"}]]


def _demander_confirmation(conf: dict) -> None:
    _envoyer_texte(f"À confirmer :\n{conf['apercu']}", _boutons(conf["id"]))


def envoyer(titre: str, texte: str) -> bool:
    """Notification vers le téléphone (appelée par scheduler.publier). Met en file, ne bloque jamais l'appelant."""
    if not _actif or outils.SIMULATION.get():
        return False
    from . import scheduler
    _sortie.put((f"{titre}\n{texte}", scheduler.heures_calmes()))
    return True


def _boucle_sortie() -> None:
    while not _arret.is_set():
        try:
            texte, silencieux = _sortie.get(timeout=1)
        except queue.Empty:
            continue
        try:
            _envoyer_texte(texte, silencieux=silencieux)
        except ErreurTelegram as e:
            db.journaliser("telegram.envoi.erreur", _propre(str(e)), ok=False)


# --- réception -------------------------------------------------------------------------
def _traiter_bouton(cb: dict) -> None:
    m = re.fullmatch(r"([cr]):(\d+)", cb.get("data", ""))
    try:
        _appel("answerCallbackQuery", {"callback_query_id": cb["id"]})
    except ErreurTelegram:
        pass
    if not m:
        return
    cid = int(m.group(2))
    outils.SIMULATION.set(False)
    if m.group(1) == "c":
        res = outils.confirmer(cid)
        db.journaliser("telegram.confirmation", f"#{cid} confirmée" if res.ok else f"#{cid} refusée par ORIS", ok=res.ok)
        texte = res.texte
    else:
        texte = "Annulé : rien n'a été fait." if outils.refuser(cid) else "Cette action n'est plus en attente."
        db.journaliser("telegram.confirmation", f"#{cid} annulée")
    message = cb.get("message") or {}
    try:   # retire les boutons du message d'origine : un seul usage
        _appel("editMessageReplyMarkup", {"chat_id": _chat(), "message_id": message.get("message_id"), "reply_markup": {"inline_keyboard": []}})
    except ErreurTelegram:
        pass
    _envoyer_texte(texte)


def _traiter_message(m: dict) -> None:
    texte = (m.get("text") or "").strip()
    if not texte:
        _envoyer_texte("Je ne lis que le texte pour l'instant.")
        return
    if time.time() - m.get("date", 0) > AGE_MAX_S:
        db.journaliser("telegram.message.ancien", "ignoré")
        return
    if texte.lower() in ("/start", "/aide", "/help"):
        _envoyer_texte("ORIS est là. Écris comme tu me parles. Les actions qui écrivent ailleurs (mail, agenda, Notion) "
                       "te demandent toujours une confirmation avec un bouton.")
        return
    from . import brain
    attente = outils.en_attente()
    if attente and re.fullmatch(brain._OUI.pattern, texte.lower().strip(" .!")):
        # Un « oui » tapé n'exécute rien : il pourrait viser une action préparée ailleurs que sur ce téléphone.
        _envoyer_texte("Utilise le bouton pour confirmer.")
        _demander_confirmation(attente)
        return
    try:
        _appel("sendChatAction", {"chat_id": _chat(), "action": "typing"})
    except ErreurTelegram:
        pass
    avant = (attente or {}).get("id")
    outils.SIMULATION.set(False)
    rep = _repondre(texte)
    _envoyer_texte(rep["texte"])
    conf = (rep.get("donnees") or {}).get("confirmation") or outils.en_attente()
    if conf and conf.get("id") != avant:   # seulement une confirmation créée par CETTE demande
        _demander_confirmation(conf if "apercu" in conf else outils.en_attente())
    db.journaliser("telegram.message", f"{len(texte)} caractères")


def traiter(update: dict) -> None:
    """Un message ou un bouton. Interlocuteur inconnu : ignoré sans réponse (rien ne révèle l'existence du bot)."""
    if not autorise(update):
        db.journaliser("telegram.inconnu", "message ignoré", ok=False)
        return
    try:
        if "callback_query" in update:
            _traiter_bouton(update["callback_query"])
        else:
            _traiter_message(update["message"])
    except ErreurTelegram as e:
        db.journaliser("telegram.erreur", _propre(str(e)), ok=False)
    except Exception as e:  # noqa: BLE001 — une demande ratée ne doit pas arrêter l'écoute
        db.journaliser("telegram.erreur", f"{type(e).__name__}: {_propre(str(e))[:200]}", ok=False)
        try:
            _envoyer_texte("Je n'ai pas pu traiter cette demande.")
        except ErreurTelegram:
            pass


def _lire_offset() -> int:
    try:
        return int(FICHIER_OFFSET.read_text().strip())
    except (OSError, ValueError):
        return 0


def _boucle_entree() -> None:
    offset, pause = _lire_offset(), 2
    while not _arret.is_set():
        try:
            mises_a_jour = _appel("getUpdates", {"offset": offset, "timeout": ATTENTE_SONDAGE_S,
                                                 "allowed_updates": ["message", "callback_query"]}, delai=ATTENTE_SONDAGE_S + 15)
            pause = 2
        except ErreurTelegram as e:
            db.journaliser("telegram.sondage.erreur", _propre(str(e)) + (" (un autre programme lit déjà ce bot ?)" if "409" in str(e) else ""), ok=False)
            _arret.wait(pause)
            pause = min(pause * 2, 120)
            continue
        for u in mises_a_jour:
            offset = u["update_id"] + 1
            FICHIER_OFFSET.write_text(str(offset))   # avant le traitement : une demande plantée ne boucle pas
            traiter(u)


def demarrer(repondre) -> bool:
    """Lance l'écoute et l'envoi. `repondre(texte) -> dict` est la fonction d'ORIS (sans voix). Faux si non configuré."""
    global _actif, _repondre
    if not CFG.get("telegram", {}).get("actif", True) or not _jeton() or _chat() is None or _actif:
        return False
    _repondre = repondre
    _arret.clear()
    _actif = True
    _fils[:] = [threading.Thread(target=f, daemon=True, name=n) for f, n in ((_boucle_entree, "telegram-entree"), (_boucle_sortie, "telegram-sortie"))]
    for f in _fils:
        f.start()
    db.journaliser("telegram.demarre", "écoute du seul chat autorisé")
    return True


def arreter() -> None:
    global _actif
    _actif = False
    _arret.set()
