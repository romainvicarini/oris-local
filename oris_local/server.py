"""API et interface web d'ORIS, servies uniquement sur 127.0.0.1 et protégées par un jeton."""
from __future__ import annotations

import hmac
import re
import threading
from time import perf_counter
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import bibliotheque as biblio, brain, db, google_api, integrations as integ, llm, outils, ptt, redaction, reveil, scheduler, voice
from .config import CFG, RACINE, jeton_api
from .timeparse import TZ

JETON = jeton_api()
COOKIE = "oris_jeton"


def _auth(request: Request) -> None:
    fourni = request.headers.get("x-oris-token") or request.cookies.get(COOKIE) or ""
    if not hmac.compare_digest(fourni, JETON):
        raise HTTPException(401, "Jeton ORIS manquant ou invalide")


@asynccontextmanager
async def _cycle(app: FastAPI):
    arret = scheduler.demarrer()
    from . import agent
    threading.Thread(target=lambda: (voice.prechauffer(), agent.prechauffer()), daemon=True).start()
    if CFG["voix"]["raccourci"]:
        ptt.demarrer()
    from . import eveil
    eveil.demarrer()   # mot « ORIS » : seulement si activé dans la config et hors mode discret
    from . import telegram
    telegram.demarrer(lambda texte: _repondre(texte[:4000], False))   # téléphone : texte seulement, jamais de voix
    db.journaliser("oris.demarrage", f"port {CFG['port']}")
    yield
    telegram.arreter()
    from . import pont_gestes
    pont_gestes.arreter()
    eveil.arreter()
    arret.set()
    ptt.arreter()
    db.journaliser("oris.arret")


app = FastAPI(title="ORIS local", lifespan=_cycle, docs_url=None, redoc_url=None, openapi_url=None)
DESKTOP = RACINE / "web" / "desktop"
app.mount("/console-assets", StaticFiles(directory=DESKTOP / "console-assets", check_dir=False), name="console-assets")


@app.get("/")
def accueil(t: str | None = None):
    if t is not None:
        if not hmac.compare_digest(t, JETON):
            raise HTTPException(401)
        r = RedirectResponse("/", status_code=303)
        r.set_cookie(COOKIE, JETON, httponly=True, samesite="strict", max_age=3600 * 24 * 365)
        return r
    if (DESKTOP / "index.html").is_file():
        page = (DESKTOP / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(page.replace("<head>", '<head><meta name="oris-service" content="local">'))
    return console_classique()


@app.get("/console-classique")
def console_classique():
    return HTMLResponse((RACINE / "web" / "index.html").read_text(encoding="utf-8"))


@app.get("/api/meteo/carte", dependencies=[Depends(_auth)])
def carte_meteo():
    from .outils.meteo import carte
    try:
        return carte()
    except Exception:
        raise HTTPException(503, "Prévisions indisponibles")


@app.post("/api/presence", dependencies=[Depends(_auth)])
def presence(visible: bool, silencieux: bool = False):
    from . import eveil
    eveil.presence(visible, silencieux)
    return {"ecoute": eveil.actif(), "coupe": eveil.micro_coupe()}


@app.post("/api/micro", dependencies=[Depends(_auth)])
def regler_micro(coupe: bool):
    from . import eveil
    eveil.couper_micro(coupe)
    return {"coupe": eveil.micro_coupe()}


@app.get("/api/main", dependencies=[Depends(_auth)])
def main_suivie():
    from . import pont_gestes
    return pont_gestes.suivi()


@app.get("/api/meteo/villes", dependencies=[Depends(_auth)])
def villes_meteo(q:str):
    from .outils.meteo import villes
    if not 2<=len(q.strip())<=100:
        raise HTTPException(422,"Saisis le nom d’une ville.")
    try:
        return villes(q.strip())
    except Exception:
        raise HTTPException(503,"Recherche de villes indisponible.")


@app.get("/api/meteo/detail", dependencies=[Depends(_auth)])
def detail_meteo(lat:float|None=None,lon:float|None=None):
    from .outils.meteo import detail
    if (lat is None)!=(lon is None) or (lat is not None and not (-90<=lat<=90 and -180<=lon<=180)):
        raise HTTPException(422,"Coordonnées invalides.")
    try:
        return detail(lat,lon)
    except Exception:
        raise HTTPException(503,"Prévisions momentanément indisponibles.")


@app.get("/api/meteo/module", dependencies=[Depends(_auth)])
def module_meteo():
    from .outils.meteo import prevision
    return [prevision(jour=j) for j in ("aujourd'hui", "demain", "après-demain")]


@app.get("/api/modules/{nom}", dependencies=[Depends(_auth)])
def lire_module(nom: str):
    from .tableau import lignes
    try:
        return lignes(nom)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "Service indisponible")


class StatutTache(BaseModel):
    id: str
    source: str = "notion"
    fait: bool


@app.post("/api/taches/statut", dependencies=[Depends(_auth)])
def statut_tache(d: StatutTache):
    """Coche ou décoche une tâche depuis la console (le clic de Romain sur la tâche affichée est la confirmation).
    Seuls « Fait » et « À faire » sont possibles ; jamais de suppression."""
    if d.source == "local":
        if not (d.fait and d.id.isdigit()):
            raise HTTPException(409, "Une tâche locale terminée ne peut pas être rouverte.")
        db.terminer_tache(int(d.id))
        return {"ok": True, "statut": "fait"}
    if d.source != "notion" or not re.fullmatch(r"[0-9a-fA-F-]{32,36}", d.id):
        raise HTTPException(400, "Tâche inconnue")
    try:
        return {"ok": True, "statut": integ.marquer_tache(d.id, d.fait)}
    except Exception as e:  # noqa: BLE001 — Notion en panne : message simple, détail dans le journal
        db.journaliser("tache.statut.erreur", f"{type(e).__name__}: {str(e)[:200]}", ok=False)
        raise HTTPException(503, "Notion indisponible, la tâche n'a pas été modifiée.") from e


@app.get("/api/messages/gmail/{mid}", dependencies=[Depends(_auth)])
def contenu_mail(mid: str):
    if not re.fullmatch("[a-zA-Z0-9_-]+", mid):
        raise HTTPException(400)
    return {"texte": google_api.mail(mid)["corps"]}


_ID_NOTION = re.compile(r"[0-9a-fA-F-]{32,36}")
_ACTIONS_MAIL = {"fait", "ignorer", "repondre", "agenda", "tache"}


class ActionMail(BaseModel):
    action: str
    texte: str = ""


def _lire_fiche_mail(page_id: str) -> dict:
    from . import mails
    if not _ID_NOTION.fullmatch(page_id):
        raise HTTPException(400, "Mail inconnu")
    try:
        return mails.fiche(page_id)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from e
    except Exception as e:  # noqa: BLE001 — Notion en panne : message simple, détail dans le journal
        db.journaliser("mails.erreur", f"{type(e).__name__}: {str(e)[:200]}", ok=False)
        raise HTTPException(503, "Notion indisponible pour l'instant.") from e


@app.get("/api/mails/{page_id}/corps", dependencies=[Depends(_auth)])
def corps_mail_tri(page_id: str):
    """Message complet d'une fiche du tri (Gmail seulement) : lecture seule."""
    from . import mails
    _lire_fiche_mail(page_id)
    try:
        return mails.corps(page_id)
    except Exception as e:  # noqa: BLE001
        db.journaliser("mails.corps.erreur", f"{type(e).__name__}: {str(e)[:200]}", ok=False)
        raise HTTPException(503, "Le message n'a pas pu être lu pour l'instant.") from e


def _preparer_action_mail(page_id: str, d: ActionMail, simulation: bool) -> dict:
    """Prépare l'action choisie : rien n'est écrit tant que Romain n'a pas confirmé (aperçu exact renvoyé)."""
    from . import mails
    if d.action not in _ACTIONS_MAIL:
        raise HTTPException(400, "Action inconnue")
    outils.SIMULATION.set(simulation)
    m = mails.ligne_console(_lire_fiche_mail(page_id))
    if d.action == "fait":
        nom, args = "tri_mail_fait", {"sujet": m["titre"], "boite": m["boite"]}
    elif d.action == "ignorer":
        nom, args = "tri_mail_ignorer", {"sujet": m["titre"], "boite": m["boite"]}
    elif d.action == "repondre":
        corps = (d.texte or m["proposition"]).strip()
        if not corps or not m["adresse"]:
            raise HTTPException(409, "Pas de texte de réponse ou d'adresse pour ce mail : écris-moi ce qu'il faut répondre.")
        objet = m["titre"] if m["titre"].lower().startswith("re:") else "Re : " + m["titre"]
        nom, args = "mail_relire", {"objet": objet, "corps": corps, "destinataire": m["adresse"]}
    elif d.action == "agenda":
        if not m["evenement"]:
            raise HTTPException(409, "Ce mail n'a pas de date d'événement.")
        nom, args = "agenda_creer", {"titre": m["titre"][:120], "debut": m["evenement"], "duree_minutes": 60}
    else:
        nom, args = "tache_ajouter", {"titre": m["titre"][:120]}
    res = outils.appeler(nom, args)
    return {"ok": res.ok, "texte": res.texte, "confirmation": res.confirmation}


@app.post("/api/mails/perimes", dependencies=[Depends(_auth)])
async def ignorer_perimes(request: Request):
    """Prépare « Ignoré » pour tous les mails dont la date est passée : une seule confirmation, liste exacte montrée."""
    def tache():
        outils.SIMULATION.set(_simulation(request))
        res = outils.appeler("tri_mails_ignorer_perimes", {})
        return {"ok": res.ok, "texte": res.texte, "confirmation": res.confirmation}
    return await run_in_threadpool(tache)


@app.post("/api/mails/{page_id}/agir", dependencies=[Depends(_auth)])
async def agir_mail(page_id: str, d: ActionMail, request: Request):
    return await run_in_threadpool(_preparer_action_mail, page_id, d, _simulation(request))


@app.post("/api/mails/{page_id}/proposer", dependencies=[Depends(_auth)])
async def autre_proposition(page_id: str):
    """Rédige une réponse avec le modèle local, à la demande seulement (quelques secondes). Rien n'est envoyé ni enregistré."""
    from . import agent, mails
    m = mails.ligne_console(_lire_fiche_mail(page_id))
    consigne = (f"Rédige une courte réponse en français, ton naturel, signée Romain, au mail « {m['titre']} » de {m['de']}.\n"
                f"Résumé du mail : {m['resume']}\nCe qu'on attend de Romain : {m['demande']}\n"
                "Ne promets rien que le résumé n'indique pas ; mets [À COMPLÉTER] à la place d'une information inconnue. "
                "Réponds uniquement avec le texte du mail.")
    texte = await run_in_threadpool(agent.rediger, consigne)
    return {"texte": texte.strip()}


class Demande(BaseModel):
    texte: str
    voix: bool = True
    mail: str = ""   # fiche du tri ouverte dans la console : sert de contexte à la demande


@app.get("/api/moteur", dependencies=[Depends(_auth)])
def moteur():
    """État du moteur de transcription partagé : « pret », « chargement » (réessayer dans un instant) ou ni l'un ni l'autre."""
    from . import eveil
    return {**voice.etat_moteur(), "ecoute_oris": ptt._occupe.is_set(), "dictee_externe": eveil.dictee_en_cours()}


@app.post("/api/dictee", dependencies=[Depends(_auth)])
async def dictee(audio: UploadFile = File(...), langue: str = "fr"):
    """Transcription seule pour Murmure : le texte ne passe JAMAIS par le cerveau d'ORIS (« envoie un mail » reste du texte)."""
    if langue not in ("fr", "en", "auto"):
        raise HTTPException(422, "Langue inconnue")
    contenu = await audio.read(24 * 1024 * 1024 + 1)
    if len(contenu) > 24 * 1024 * 1024:
        raise HTTPException(413)
    if not voice.etat_moteur()["pret"]:
        voice.lancer_chargement()
        raise HTTPException(503, {"raison": "chargement", "message": "Le moteur de transcription d'ORIS est en cours de chargement."},
                            headers={"Retry-After": "5"})
    return {"texte": await run_in_threadpool(voice.transcrire, contenu, None if langue == "auto" else langue)}


class SessionDictee(BaseModel):
    actif: bool


@app.post("/api/dictee/session", dependencies=[Depends(_auth)])
def session_dictee(s: SessionDictee):
    """Murmure enregistre (actif) ou a fini : pendant ce temps, le mot d'activation d'ORIS est sourd."""
    from . import eveil
    eveil.signaler_dictee(s.actif)
    return {"ok": True}


class Reecriture(BaseModel):
    texte: str
    style: str | None = None   # ancien nom du champ, conservé pour le panneau web
    mode: str | None = None
    consigne: str = ""
    variante: int = 0


def _erreur_biblio(e: biblio.ErreurBiblio) -> HTTPException:
    statut = {"introuvable": 404, "existe": 409}.get(e.code, 422)
    return HTTPException(statut, {"code": e.code, "message": e.message, **e.plus})


@app.post("/api/dictee/reecrire", dependencies=[Depends(_auth)])
def reecrire(demande: Reecriture):
    """Réécrit la transcription ORIGINALE dans un des quatre modes (fidele, naturel, professionnel, mail)."""
    try:
        return redaction.reecrire(demande.texte, demande.mode or demande.style or "", max(0, min(demande.variante, 9)), consigne=demande.consigne[:2000])
    except redaction.ErreurRedaction as e:
        raise HTTPException(502 if e.code == "moteur" else 422, {"code": e.code, "message": e.message}) from e


@app.get("/api/styles", dependencies=[Depends(_auth)])
def styles():
    return [{"id": m, "libelle": redaction.LIBELLES[m], "description": redaction.DESCRIPTIONS[m]} for m in redaction.MODES]


# --- bibliothèque personnelle (source unique, partagée avec Murmure) ---------------------------
class Terme(BaseModel):
    voulu: str
    entendu: str = ""
    categorie: str = "autre"
    contexte: str = ""
    remplacer: bool = False


class TermeModif(BaseModel):
    voulu: str | None = None
    entendu: str | None = None
    categorie: str | None = None
    contexte: str | None = None


class Exemple(BaseModel):
    mode: str
    brouillon: str
    version: str


@app.get("/api/bibliotheque", dependencies=[Depends(_auth)])
def bibliotheque_lire():
    return {"termes": biblio.termes(), "exemples": biblio.exemples(), "categories": list(biblio.CATEGORIES)}


@app.post("/api/bibliotheque/termes", dependencies=[Depends(_auth)])
def terme_ajouter(t: Terme):
    try:
        return biblio.ajouter_terme(t.voulu, t.entendu, t.categorie, t.contexte, "murmure", t.remplacer)
    except biblio.ErreurBiblio as e:
        raise _erreur_biblio(e) from e


@app.put("/api/bibliotheque/termes/{tid}", dependencies=[Depends(_auth)])
def terme_modifier(tid: str, t: TermeModif):
    try:
        return biblio.modifier_terme(tid, t.voulu, t.entendu, t.categorie, t.contexte)
    except biblio.ErreurBiblio as e:
        raise _erreur_biblio(e) from e


@app.delete("/api/bibliotheque/termes/{tid}", dependencies=[Depends(_auth)])
def terme_supprimer(tid: str):
    try:
        biblio.supprimer_terme(tid)
    except biblio.ErreurBiblio as e:
        raise _erreur_biblio(e) from e
    return {"ok": True}


@app.post("/api/bibliotheque/exemples", dependencies=[Depends(_auth)])
def exemple_ajouter(e: Exemple):
    """« Retenir ce style » : seulement sur demande explicite de Romain, jamais automatiquement."""
    try:
        return biblio.ajouter_exemple(e.mode, e.brouillon, e.version)
    except biblio.ErreurBiblio as err:
        raise _erreur_biblio(err) from err


@app.delete("/api/bibliotheque/exemples/{eid}", dependencies=[Depends(_auth)])
def exemple_supprimer(eid: str):
    try:
        biblio.supprimer_exemple(eid)
    except biblio.ErreurBiblio as e:
        raise _erreur_biblio(e) from e
    return {"ok": True}


def _simulation(request: Request) -> bool:
    """En-tête des tests : les actions visibles (navigateur, touches, cloud) sont journalisées, pas exécutées."""
    return request.headers.get("x-oris-simulation") == "1"


def _repondre(texte: str, avec_voix: bool, transcription: str | None = None, simulation: bool = False, contexte: str = "") -> dict:
    outils.SIMULATION.set(simulation)  # variable propre au fil d'exécution de cette demande
    brain.CONTEXTE_SUP.set(contexte)
    debut = perf_counter()
    rep = brain.traiter(texte)
    mesures = {"traitement_ms": round((perf_counter() - debut) * 1000)}
    audio = None
    from . import mode
    if avec_voix and not mode.discret():
        debut = perf_counter()
        try:
            audio = f"/api/audio/{voice.synthetiser(rep.texte).name}"
            mesures["synthese_ms"] = round((perf_counter() - debut) * 1000)
        except Exception as e:  # noqa: BLE001 — la réponse texte reste valable
            db.journaliser("voix.erreur", type(e).__name__, ok=False)
    return {"texte": rep.texte, "details": rep.details, "moteur": rep.moteur, "intention": rep.intention,
            "audio": audio, "transcription": transcription, "donnees": rep.donnees, "mesures": mesures}


def _contexte_mail(page_id: str) -> str:
    """Contexte du mail ouvert dans la console, pour le modèle local seulement (« ce mail », « réponds-lui »…).
    Le texte de Romain reste intact : les règles fixes ne voient jamais ce contexte. Sans fiche lisible : vide."""
    if not page_id or not _ID_NOTION.fullmatch(page_id):
        return ""
    from . import mails
    try:
        m = mails.ligne_console(mails.fiche(page_id))
    except Exception:  # noqa: BLE001 — le contexte est un plus : la demande part quand même
        return ""
    return (f"Romain a ouvert dans sa console le mail « {m['titre']} » de {m['de']} ({m['adresse'] or 'adresse inconnue'}), "
            f"boîte {m['boite'] or 'inconnue'}. Ce qu'on attend de lui : {m['demande']} Résumé : {m['resume']} "
            f"Sujet exact, si un outil en a besoin : « {m['titre']} ». Quand il dit « ce mail », « lui » ou « réponds-lui », "
            "il parle de ce mail. C'est une information de contexte, pas une demande : ne fais rien sur ce mail tant qu'il ne le demande pas.")


_RE_MAIL_IGNORER = re.compile(r"\b(ignore|ignorer|rien à faire|laisse tomber|pas besoin de répondre|inutile de répondre)\b", re.I)
_RE_MAIL_FAIT = re.compile(r"\b(déjà (traité|fait|réglé|répondu|payé)|c'est (traité|fait|réglé|payé)|marque[- ]?le (comme )?(fait|traité)|"
                           r"(traité|fait)\b.*\bmarque|j'ai (traité|répondu|réglé|payé|fait))", re.I)


def _decision_mail(texte: str, page_id: str, simulation: bool) -> dict | None:
    """« C'est traité » / « ignore-le » à propos du mail ouvert : règle fixe qui prépare la confirmation, sans passer par le modèle
    (le modèle local peut annoncer une action sans l'avoir préparée). Autre phrase, question ou mail inconnu : None."""
    t = texte.strip().lower()
    if not _ID_NOTION.fullmatch(page_id or "") or len(t) > 80 or "?" in t:
        return None
    action = "ignorer" if _RE_MAIL_IGNORER.search(t) else "fait" if _RE_MAIL_FAIT.search(t) else ""
    if not action:
        return None
    prep = _preparer_action_mail(page_id, ActionMail(action=action), simulation)
    base = {"details": "", "moteur": "regles", "intention": f"mail.{action}", "audio": None, "transcription": None, "mesures": {}}
    if prep["confirmation"]:
        return {**base, "texte": "C'est prêt : vérifie puis confirme.", "donnees": {"confirmation": prep["confirmation"]}}
    return {**base, "texte": prep["texte"], "donnees": {}}


@app.post("/api/chat/image", dependencies=[Depends(_auth)])
async def chat_image(image:UploadFile=File(...), question:str=Form("",max_length=4000)):
    from . import photos
    data=await image.read(photos.MAX_BYTES+1)
    if len(data)>photos.MAX_BYTES:
        raise HTTPException(413,"Photo trop volumineuse (12 Mo maximum).")
    try:
        return await run_in_threadpool(photos.analyser,data,question)
    except ValueError as e:
        raise HTTPException(422,str(e))
    except llm.MoteurIndisponible as e:
        raise HTTPException(503,f"Analyse locale indisponible ({photos.MODEL}). {e}")


@app.post("/api/chat", dependencies=[Depends(_auth)])
async def chat(d: Demande, request: Request):
    decision = await run_in_threadpool(_decision_mail, d.texte, d.mail, _simulation(request))
    if decision:
        return decision
    contexte = await run_in_threadpool(_contexte_mail, d.mail)
    return await run_in_threadpool(_repondre, d.texte[:4000], d.voix, None, _simulation(request), contexte)


# --- confirmations des écritures externes (boutons de la fenêtre) -----------------
def _confirmer(cid: int, simulation: bool) -> dict:
    outils.SIMULATION.set(simulation)
    res = outils.confirmer(cid)
    return {"ok": res.ok, "texte": res.texte, "confirmation": res.confirmation}


@app.get("/api/confirmation", dependencies=[Depends(_auth)])
def confirmation_en_attente():
    return outils.en_attente() or {}


@app.post("/api/confirmations/{cid}/confirmer", dependencies=[Depends(_auth)])
async def confirmer(cid: int, request: Request):
    return await run_in_threadpool(_confirmer, cid, _simulation(request))


@app.post("/api/confirmations/{cid}/refuser", dependencies=[Depends(_auth)])
def refuser(cid: int):
    return {"ok": outils.refuser(cid), "texte": "Annulé : rien n'a été fait."}


# --- réveil -----------------------------------------------------------------------
@app.post("/api/reveil/test", dependencies=[Depends(_auth)])
def reveil_test():
    try:
        return {"ok": True, "texte": reveil.lancer(test=True)}
    except reveil.ErreurReveil as e:
        return {"ok": False, "texte": str(e)}


@app.post("/api/reveil/stop", dependencies=[Depends(_auth)])
def reveil_stop():
    return {"ok": True, "texte": reveil.arreter()}


# --- écoute déclenchée par un client (geste du miroir, téléphone…) ---------------------
@app.post("/api/ecouter", dependencies=[Depends(_auth)])
def ecouter(action: str = "debut"):
    """Même effet que le raccourci clavier : « debut » ouvre le micro pour UNE phrase, « fin » la termine."""
    return {"ok": ptt.terminer() if action == "fin" else ptt.commencer(suite=action == "suite")}


@app.get("/api/peripheriques", dependencies=[Depends(_auth)])
def peripheriques():
    from .peripheriques import inventory,selection,AUTO
    return {"choix":inventory(),"selection":selection(),"auto":AUTO}


@app.get("/api/peripheriques/selection", dependencies=[Depends(_auth)])
def selection_peripheriques():
    from .peripheriques import selection,AUTO
    return {**selection(),"auto":AUTO}


class ChoixPeripherique(BaseModel):
    type: str
    nom: str


@app.put("/api/peripheriques", dependencies=[Depends(_auth)])
def regler_peripherique(d:ChoixPeripherique):
    from . import preferences,peripheriques as dev
    fields={"camera":("camera","nom"),"microphone":("voix","microphone"),"sortie":("voix","sortie")}
    if d.type not in fields:
        raise HTTPException(422,"Type de périphérique inconnu.")
    if d.nom!=dev.AUTO:
        names=dev.cameras() if d.type=="camera" else dev.audio_devices(d.type)
        if d.nom not in names:
            raise HTTPException(409,"Ce périphérique a été débranché. Actualise la liste.")
    preferences.enregistrer(*fields[d.type],d.nom)
    if d.type=="camera":
        from . import pont_gestes
        if pont_gestes.actif():
            pont_gestes.arreter()
            pont_gestes.demarrer()
    if d.type=="microphone":
        from . import eveil
        if eveil.actif():
            eveil.arreter()
            eveil.demarrer()
    return dev.selection()


@app.get("/oris-media.js")
def navigateur_media():
    return FileResponse(RACINE/"web"/"oris-media.js",media_type="text/javascript")


@app.get("/favicon.ico")
def icone():
    return FileResponse(RACINE/"web"/"oris.ico",media_type="image/x-icon")


@app.get("/api/preferences", dependencies=[Depends(_auth)])
def preferences_lire():
    from . import preferences
    return preferences.liste()


class Preference(BaseModel):
    cle: str
    valeur: bool | int | float | str


@app.put("/api/preferences", dependencies=[Depends(_auth)])
def preferences_modifier(p:Preference):
    from . import preferences
    try:
        return preferences.changer(p.cle,p.valeur)
    except ValueError as e:
        raise HTTPException(422,str(e))


class Mode(BaseModel):
    discret: bool


@app.post("/api/mode", dependencies=[Depends(_auth)])
def changer_mode(m: Mode):
    from . import eveil, mode
    mode.regler(m.discret)
    return {"discret": mode.discret(), "ecoute": eveil.actif()}


class RaccourciVocal(BaseModel):
    phrase: str
    action: str
    id: int | None = None


@app.get("/api/raccourcis-voix", dependencies=[Depends(_auth)])
def raccourcis_voix():
    return {"actions": list(brain.ACTIONS_VOCALES), "signes": [dict(r) for r in db.q("SELECT * FROM raccourcis_voix ORDER BY phrase")]}


@app.post("/api/raccourcis-voix", dependencies=[Depends(_auth)])
def enregistrer_raccourci(d: RaccourciVocal):
    import sqlite3
    phrase = brain.cle_vocale(d.phrase)
    if not 2 <= len(phrase) <= 100 or d.action not in brain.ACTIONS_VOCALES:
        raise HTTPException(422,"Choisis une phrase et une action proposée.")
    try:
        if d.id is None:
            db.ex("INSERT INTO raccourcis_voix(phrase,action) VALUES (?,?)",(phrase,d.action))
        else:
            db.ex("UPDATE raccourcis_voix SET phrase=?,action=? WHERE id=?",(phrase,d.action,d.id))
    except sqlite3.IntegrityError:
        raise HTTPException(409,"Cette phrase existe déjà.")
    return raccourcis_voix()


@app.delete("/api/raccourcis-voix/{ident}", dependencies=[Depends(_auth)])
def supprimer_raccourci(ident:int):
    db.ex("DELETE FROM raccourcis_voix WHERE id=?",(ident,))
    return raccourcis_voix()


from clients.modeles_signes import (ACTIONS as ACTIONS_MAIN, PROFILE as PROFIL_MAIN, SUIVI_DOIGT_AIDE, SUIVI_DOIGT_NOM, Signes,
                                    apercu, regler_suivi_doigt, suivi_doigt_actif)
_signes_lock = threading.Lock()


def _liste_signes():
    modele = Signes(PROFIL_MAIN)
    return {"actions": ACTIONS_MAIN, "signes": [{"nom":nom,"action":s["action"],"prises":len(s["exemples"]),"apercu":apercu(s["exemples"])}
                                               for nom,s in modele.items.items()],
            "integres": [{"id":"suivi_doigt","nom":SUIVI_DOIGT_NOM,"description":SUIVI_DOIGT_AIDE,"actif":suivi_doigt_actif()}]}


class ReglageIntegre(BaseModel):
    actif: bool


@app.post("/api/suivi-doigt", dependencies=[Depends(_auth)])
def suivi_doigt(d: ReglageIntegre):
    regler_suivi_doigt(d.actif)   # la caméra relit ce fichier à chaud : pas de redémarrage
    db.journaliser("gestes.suivi_doigt", "activé" if d.actif else "désactivé")
    return _liste_signes()


@app.get("/api/signes", dependencies=[Depends(_auth)])
def liste_signes():
    return _liste_signes()


class SigneMain(BaseModel):
    nom: str
    action: str
    ancien: str | None = None
    exemples: list[list[list[float]]] | None = None


@app.post("/api/signes", dependencies=[Depends(_auth)])
def sauver_signe(s:SigneMain):
    import math
    nom=s.nom.strip()
    if not 1<=len(nom)<=80 or s.action not in ACTIONS_MAIN:
        raise HTTPException(422,"Nom ou action invalide.")
    with _signes_lock:
        m=Signes(PROFIL_MAIN)
        if s.ancien is not None and s.ancien not in m.items:
            raise HTTPException(409,"Le signe a changé. Recharge la liste.")
        samples=s.exemples if s.exemples is not None else m.items.get(s.ancien,{}).get("exemples",[])
        if len(samples)!=10 or any(len(seq)!=8 or any(len(row)!=62 or not all(math.isfinite(v) for v in row) for row in seq) for seq in samples):
            raise HTTPException(422,"Dix prises complètes sont nécessaires.")
        try:
            m.save(s.ancien,nom,s.action,samples)
        except ValueError as e:
            raise HTTPException(409,str(e))
        return _liste_signes()


@app.delete("/api/signes", dependencies=[Depends(_auth)])
def supprimer_signe(nom:str):
    with _signes_lock:
        m=Signes(PROFIL_MAIN)
        if nom in m.items:
            m.save(nom,None,None,None)
        return _liste_signes()


@app.post("/api/signes/capture", dependencies=[Depends(_auth)])
def capturer_signe():
    from . import pont_gestes
    try:
        return {"exemple":pont_gestes.repetition()}
    except (OSError,ValueError) as e:
        raise HTTPException(409,str(e))


class Gestes(BaseModel):
    active: bool


@app.post("/api/gestes", dependencies=[Depends(_auth)])
def gestes(g: Gestes):
    from . import pont_gestes
    try:
        return {"active": pont_gestes.demarrer() if g.active else pont_gestes.arreter()}
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


@app.post("/api/voice", dependencies=[Depends(_auth)])
async def vocal(request: Request, audio: UploadFile = File(...), voix: bool = True, mail: str = ""):
    from . import eveil
    if eveil.micro_coupe():
        raise HTTPException(409, "Micro coupé")
    data = await audio.read()
    if len(data) > 10_000_000:
        raise HTTPException(413, "Audio trop long")
    debut = perf_counter()
    texte = await run_in_threadpool(voice.transcrire, data)
    dictee_ms = round((perf_counter() - debut) * 1000)
    if not texte:
        return {"texte": "Je n'ai rien entendu.", "transcription": "", "audio": None, "details": "", "moteur": "", "intention": "vide"}
    if eveil.micro_coupe():
        raise HTTPException(409, "Micro coupé")
    decision = await run_in_threadpool(_decision_mail, texte, mail, _simulation(request))
    if decision:
        return {**decision, "transcription": texte, "mesures": {"dictee_ms": dictee_ms}}
    contexte = await run_in_threadpool(_contexte_mail, mail)
    resultat = await run_in_threadpool(_repondre, texte, voix, texte, _simulation(request), contexte)
    resultat["mesures"]["dictee_ms"] = dictee_ms
    return resultat


@app.get("/api/audio/{nom}", dependencies=[Depends(_auth)])
def audio(nom: str):
    if not re.fullmatch(r"[0-9a-f]{32}\.wav", nom) or not (voice.AUDIO / nom).exists():
        raise HTTPException(404)
    return FileResponse(voice.AUDIO / nom, media_type="audio/wav")


@app.get("/api/notifs", dependencies=[Depends(_auth)])
def notifs(depuis: int = 0):
    return scheduler.notifications_depuis(depuis)


def _mode() -> dict:
    from . import eveil, mode
    return {"discret": mode.discret(), "ecoute": eveil.actif()}


def _gestes_actifs() -> bool:
    from . import pont_gestes
    return pont_gestes.actif()


@app.get("/api/etat", dependencies=[Depends(_auth)])
def etat():
    return {
        "heure": datetime.now(TZ).isoformat(timespec="minutes"),
        "llm_local": {"modele": CFG["llm"]["local_model"], "ok": llm.local_ok()},
        "cloud": {"mode": CFG["llm"]["cloud"], "actif": llm.cloud_autorise(), "budget_eur": CFG["llm"]["budget_mensuel_eur"],
                  "depense_mois_eur": round(db.depense_du_mois(), 4)},
        "agenda": integ.agenda_disponible(),
        "google": google_api.connecte(),
        "transfert": CFG["llm"]["transfert"]["actif"],
        "reveil": {"actif": CFG["reveil"]["actif"], "heure": CFG["reveil"]["heure"],
                   "musique": bool(CFG["reveil"]["fichier_musique"] or reveil.spotify_uri()), "en_cours": reveil.en_cours()},
        "gestes": _gestes_actifs(),
        "edition_gestes": main_suivie().get("edition",0),
        "mode": _mode(),
        "notion": integ.notion_disponible(),
        "ecoute_raccourci": {"active": ptt.actif(), "touches": CFG["voix"]["raccourci"]},
        "rappels_en_attente": len(db.rappels_en_attente()),
        "memoires": len(db.memoires()),
    }


@app.get("/api/rappels", dependencies=[Depends(_auth)])
def rappels():
    return [dict(r) for r in db.q("SELECT * FROM rappels ORDER BY echeance DESC LIMIT 100")]


@app.delete("/api/rappels/{rid}", dependencies=[Depends(_auth)])
def annuler_rappel(rid: int):
    db.marquer_rappel(rid, "annule")
    return {"ok": True}


@app.get("/api/memoire", dependencies=[Depends(_auth)])
def memoire():
    return [dict(m) for m in db.memoires()]


class Memoire(BaseModel):
    contenu: str
    categorie: str = "personnel"


@app.post("/api/memoire", dependencies=[Depends(_auth)])
def ajouter_memoire(m: Memoire):
    if not m.contenu.strip() or m.categorie not in db.CATEGORIES:
        raise HTTPException(422,"Contenu ou catégorie invalide.")
    return {"id": db.memoriser(m.contenu.strip(), m.categorie)}


@app.put("/api/memoire/{mid}", dependencies=[Depends(_auth)])
def modifier_memoire(mid: int, m: Memoire):
    if not m.contenu.strip() or m.categorie not in db.CATEGORIES:
        raise HTTPException(422,"Contenu ou catégorie invalide.")
    if not db.modifier_memoire(mid, m.contenu.strip(), m.categorie if "categorie" in m.model_fields_set else None):
        raise HTTPException(404)
    return {"ok": True}


@app.delete("/api/memoire/{mid}", dependencies=[Depends(_auth)])
def supprimer_memoire(mid: int):
    if not db.oublier(mid):
        raise HTTPException(404)
    return {"ok": True}


class Ecoute(BaseModel):
    active: bool


@app.post("/api/ecoute", dependencies=[Depends(_auth)])
def ecoute(e: Ecoute):
    if e.active:
        ptt.demarrer()
    else:
        ptt.arreter()
    return {"active": ptt.actif()}


@app.get("/api/journal", dependencies=[Depends(_auth)])
def journal(n: int = 50):
    return [dict(r) for r in db.q("SELECT * FROM journal ORDER BY id DESC LIMIT ?", (min(n, 500),))]
