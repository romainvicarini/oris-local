"""Règles pures : quelle action pour quel événement, et quand ne pas déranger. Aucun réseau, aucune ouverture.

Le titre et la description sont des données : ils ne produisent qu'un des types d'action ci-dessous.
"""
from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta


@dataclass
class Element:
    source: str          # "agenda" ou "tache"
    id: str
    titre: str
    debut: datetime
    fin: datetime
    description: str = ""
    a_moi: bool = False

    def vers_dict(self) -> dict:
        return {**asdict(self), "debut": self.debut.isoformat(), "fin": self.fin.isoformat()}

    @classmethod
    def depuis_dict(cls, d: dict) -> "Element":
        return cls(**{**d, "debut": datetime.fromisoformat(d["debut"]), "fin": datetime.fromisoformat(d["fin"])})


@dataclass
class Action:
    type: str            # revision | mail | brouillons | url | application | cours_visio (titre seulement)
    params: dict


class LigneInvalide(ValueError):
    pass


# liste blanche des actions et de leurs paramètres
PARAMETRES = {"revision": {"matiere", "chapitre"}, "mail": {"destinataire", "objet", "consigne", "contexte"},
              "url": {"adresse"}, "application": {"nom"}, "brouillons": {"compte", "objet"}, "taches": set(),
              "dehors": set(), "rien": set()}
SYNONYMES = {"app": "application", "lien": "url", "brouillon": "mail"}
_PARAMETRE_UNIQUE = {"url": "adresse", "application": "nom", "revision": "matiere"}
_PARAM = re.compile(r'(\w+)\s*=\s*(?:"([^"]*)"|(\S+))')
# « Envoyer un mail », « Envoyer les mails » : les brouillons existent déjà. « Envoyer un mail à X » reste une rédaction.
_ENVOI = re.compile(r"envoyer\s+(?:(?:un|le|les|des|mes|mon|\d+)\s+)*(?:e-?)?(?:mails\b|mail\b(?!\s+(?:à|au|aux)\b))", re.I)
_PAS_UN_MAIL = re.compile(r"\b(whats\s?app|sms|texto|message|appel|snap|insta)\b")


def plat(texte: str) -> str:
    """Minuscules, sans accents ni ponctuation."""
    t = unicodedata.normalize("NFD", texte.casefold())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return " ".join(re.findall(r"[a-z0-9]+", t))


def texte_brut(description: str) -> str:
    """Google Agenda enregistre parfois la description en HTML."""
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|li)>", "\n", description or "")
    t = html.unescape(re.sub(r"<[^>]+>", "", t)).replace("\xa0", " ")
    return t.translate(str.maketrans({"“": '"', "”": '"', "«": '"', "»": '"'}))


def ligne_oris(description: str) -> Action | None:
    """Première ligne « ORIS: type clé=valeur … ». None s'il n'y en a pas ; LigneInvalide si elle est mal formée."""
    m = re.search(r"(?im)^[ \t]*ORIS[ \t]*:[ \t]*(.*)$", texte_brut(description))
    if not m:
        return None
    mots = m.group(1).strip().split(None, 1)
    if not mots:
        raise LigneInvalide("ligne « ORIS: » vide")
    genre = plat(mots[0])
    genre = SYNONYMES.get(genre, genre)
    if genre not in PARAMETRES:
        raise LigneInvalide(f"action « {mots[0]} » hors liste blanche ({', '.join(PARAMETRES)})")
    reste = mots[1].strip() if len(mots) > 1 else ""
    params: dict = {}
    unique = _PARAMETRE_UNIQUE.get(genre)
    # « url https://x?a=1 » : sans « clé= » en tête, tout le reste est la valeur du paramètre principal
    if reste and unique and not re.match(r"\w+\s*=", reste):
        params[unique] = reste.strip('"').strip()
    elif reste:
        for cle, entre_guillemets, nu in _PARAM.findall(reste):
            params[plat(cle)] = (entre_guillemets or nu).strip()
        if _PARAM.sub("", reste).strip():
            raise LigneInvalide('paramètres illisibles : écris clé="valeur"')
    inconnus = set(params) - PARAMETRES[genre]
    if inconnus:
        raise LigneInvalide(f"paramètre inconnu pour {genre} : {', '.join(sorted(inconnus))}")
    if unique and not params.get(unique):
        raise LigneInvalide(f"{genre} : il manque « {unique} »")
    return Action(genre, params)


def action_du_titre(titre: str) -> Action | None:
    revision = re.match(r"^\s*📚\s*R[ée]vision\b(.*)$", titre, re.I)
    if revision:
        parties = [p.strip() for p in re.split(r"·| [-–—:] ", revision.group(1).strip(" ·:-–—")) if p.strip()]
        if not parties:
            return None
        precision = " ".join(re.findall(r"\(([^)]*)\)", parties[0]))
        sujet = re.sub(r"\([^)]*\)", "", parties[0]).strip()
        chapitre = ""
        m = re.search(r"\b(?:chapitre|chap\.?|ch\.)\s*(.+)$", sujet, re.I)
        if m:
            sujet, chapitre = sujet[:m.start()].strip(" ,"), m.group(1).strip()
        else:
            suite = [p for p in parties[1:] if not re.match(r"(CI|DS|examen)\b", p, re.I)]
            if suite:
                chapitre = re.sub(r"^(?:chapitre|chap\.?|ch\.)\s*", "", suite[0], flags=re.I)
        params = {"matiere": sujet}
        if chapitre:
            params["chapitre"] = chapitre
        if precision:
            params["precision"] = precision   # indice facultatif, jamais bloquant
        return Action("revision", params)
    debut = re.sub(r"^[^\w]+", "", titre)
    # « Cours de maths — Camille », « Cours Camille Maths » : le cours que Romain donne, en visio
    mots = plat(titre)
    if (re.match(r"(cours|maths?|soutien)\b", mots) and re.search(r"\bcamille\b", mots)
            and re.search(r"\bmath", mots)):
        return Action("cours_visio", {"eleve": "camille"})
    if re.match(r"bilan du jour\b", debut, re.I):
        return Action("taches", {})
    if _ENVOI.match(debut) and not _PAS_UN_MAIL.search(plat(debut)):
        return Action("brouillons", {})
    if re.match(r"(mail\b|envoyer\b|[ée]crire\s+[àa]\s)", debut, re.I) and not _PAS_UN_MAIL.search(plat(debut)):
        return Action("mail", {})
    return None


def action_pour(e: Element) -> Action | None:
    """La ligne « ORIS: » prime sur le titre. Elle n'est lue que dans l'agenda."""
    if e.source == "agenda":
        explicite = ligne_oris(e.description)
        if explicite:
            return None if explicite.type in ("rien", "dehors") else explicite
    return action_du_titre(e.titre)


def _minutes(h: str) -> int:
    heures, minutes = h.split(":")
    return int(heures) * 60 + int(minutes)


def ne_pas_deranger(instant: datetime, elements: list[Element], reglage: dict) -> str:
    """Raison du blocage à cet instant, ou chaîne vide."""
    m = instant.hour * 60 + instant.minute
    for c in reglage["creneaux"]:
        debut, fin = _minutes(c["debut"]), _minutes(c["fin"])
        jour = instant.weekday()
        if debut <= fin:
            dedans = debut <= m < fin and jour in c["jours"]
        else:   # créneau qui passe minuit : le jour est celui où il commence
            dedans = (m >= debut and jour in c["jours"]) or (m < fin and (instant - timedelta(days=1)).weekday() in c["jours"])
        if dedans:
            return f"créneau {c['debut']}–{c['fin']}"
    for e in elements:
        if e.source == "agenda" and e.debut <= instant < e.fin and (
                re.search(r"(?im)^[ \t]*ORIS[ \t]*:[ \t]*dehors\b", texte_brut(e.description))
                or any(re.search(motif, e.titre, re.I) for motif in reglage["titres_ne_pas_deranger"])):
            return f"« {e.titre} »"
    return ""
