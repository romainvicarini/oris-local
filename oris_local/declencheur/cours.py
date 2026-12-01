"""Retrouver la fiche Notion d'une matière ou d'un chapitre. Lecture seule, jamais de création.

Deux sources : l'API Notion (si NOTION_COURS_TOKEN et `bases_cours` sont renseignés), sinon l'index local
`manifeste.json` tenu par le skill maj-cours. Un doute (aucun résultat ou plusieurs) = introuvable.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import httpx

from .. import db, integrations
from ..config import CFG
from .regles import plat


class Introuvable(Exception):
    pass


_GENERIQUES = {"cours", "td", "tp", "exercices", "formules", "schemas", "resume", "passe", "revision", "final",
               "chronometres", "leger", "par", "coeur", "2e"}
_ID = re.compile(r"[0-9a-f]{32}")


def _identifiant(page: str) -> str:
    i = (page or "").replace("-", "").lower()
    return i if _ID.fullmatch(i) else ""


def _index_local() -> dict:
    """{matière: {"page": id ou "", "chapitres": {titre: id}}}"""
    chemin = Path(os.path.expanduser(CFG["declencheur"]["index_cours"]))
    try:
        donnees = json.loads(chemin.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        donnees = {}
    index: dict = {}
    for dossier, chapitres in (donnees.get("chapters") or {}).items():
        matiere = re.sub(r"^\d+\s*-\s*", "", dossier.split("/")[-1])
        index[matiere] = {"page": "", "chapitres": {t: _identifiant(v.get("page", "")) for t, v in chapitres.items()
                                                    if not t.startswith("CLARTE")}}
    for matiere, page in CFG["declencheur"]["pages_matieres"].items():
        cle = next((m for m in index if plat(m) == plat(matiere)), matiere)
        index.setdefault(cle, {"page": "", "chapitres": {}})["page"] = _identifiant(page)
    return index


def _lignes(base: str, jeton: str) -> list[dict]:
    lignes, curseur = [], None
    while True:
        corps = {"page_size": 100, **({"start_cursor": curseur} if curseur else {})}
        r = httpx.post(f"https://api.notion.com/v1/databases/{base}/query", json=corps, timeout=20,
                       headers={"Authorization": f"Bearer {jeton}", "Notion-Version": integrations.NOTION_VERSION})
        r.raise_for_status()
        d = r.json()
        lignes += d["results"]
        curseur = d.get("next_cursor")
        if not d.get("has_more"):
            return lignes


def _index_api() -> dict | None:
    jeton, bases = os.getenv("NOTION_COURS_TOKEN"), CFG["declencheur"]["bases_cours"]
    if not (jeton and bases["matieres"] and bases["chapitres"]):
        return None

    def titre(page):
        return next((integrations._valeur(p) for p in page["properties"].values() if p["type"] == "title"), "")

    matieres = {p["id"]: titre(p) for p in _lignes(bases["matieres"], jeton)}
    index = {nom: {"page": _identifiant(i), "chapitres": {}} for i, nom in matieres.items()}
    for page in _lignes(bases["chapitres"], jeton):
        props = page["properties"]
        numero = (props.get("N°") or {}).get("number")
        nom = titre(page)
        if numero is not None and not re.match(r"\d", nom):
            nom = f"{int(numero):02d} - {nom}"
        for lien in (props.get("Matière") or {}).get("relation", []):
            if lien["id"] in matieres:
                index[matieres[lien["id"]]]["chapitres"][nom] = _identifiant(page["id"])
    return index


def index_cours() -> dict:
    try:
        api = _index_api()
        if api is not None:
            return api
    except httpx.HTTPError as e:
        db.journaliser("declencheur.notion", type(e).__name__, ok=False)
    return _index_local()


def _matiere(demande: str, index: dict) -> str:
    q = plat(demande)
    alias = {plat(k): plat(v) for k, v in CFG["declencheur"]["alias_matieres"].items()}
    noms = {plat(m): m for m in index}
    if q in noms:
        return noms[q]
    # « devops léger » : on accepte un alias suivi de mots en plus
    for court in sorted(alias, key=len, reverse=True):
        if q == court or q.startswith(court + " "):
            if alias[court] in noms:
                return noms[alias[court]]
            break
    candidats = [m for cle, m in noms.items() if q and (cle.startswith(q + " ") or q.startswith(cle + " "))]
    if len(candidats) == 1:
        return candidats[0]
    raise Introuvable(f"matière « {demande} » introuvable dans tes cours")


def _chapitre(demande: str, chapitres: dict) -> str:
    q = plat(demande)
    if q.isdigit():
        trouves = [t for t in chapitres if (m := re.match(r"\s*(\d+)", t)) and int(m.group(1)) == int(q)]
    else:
        trouves = [t for t in chapitres if plat(re.sub(r"^\s*\d+\s*-\s*", "", t)) == q]
        trouves = trouves or [t for t in chapitres if q and f" {q} " in f" {plat(t)} "]
    return trouves[0] if len(trouves) == 1 else ""


def _lu(matiere: str) -> dict:
    r = db.q("SELECT valeur FROM declencheur_etat WHERE nom=?", (f"progression:{plat(matiere)}",))
    return json.loads(r[0]["valeur"]) if r else {}


def noter_progression(matiere: str, ou: str) -> str:
    """Retient où Romain en est : un lien Notion copié (page ou bloc) ou un chapitre connu."""
    index = index_cours()
    nom = _matiere(matiere, index)
    if "notion." in ou or ou.startswith("notion:"):
        chemin, _, ancre = ou.partition("#")
        ids = [i.replace("-", "") for i in re.findall(
            r"[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}", chemin.split("?")[0].lower())]
        if not ids:
            raise Introuvable("je ne lis pas d'identifiant de page dans ce lien")
        page, libelle = ids[-1], "là où tu t'es arrêté"
        if _identifiant(ancre):
            page += "#" + _identifiant(ancre)
    else:
        libelle = _chapitre(ou, index[nom]["chapitres"])
        page = index[nom]["chapitres"].get(libelle, "")
        if not page:
            raise Introuvable(f"chapitre « {ou} » inconnu pour {nom} : colle plutôt le lien de la page Notion")
    db.ex("INSERT OR REPLACE INTO declencheur_etat(nom, valeur) VALUES (?,?)",
          (f"progression:{plat(nom)}", json.dumps({"page": page, "libelle": libelle}, ensure_ascii=False)))
    return f"{nom} : {libelle}"


def trouver(matiere: str, chapitre: str = "", precision: str = "") -> tuple[str, str]:
    """(identifiant de page avec « #bloc » éventuel, libellé). Lève Introuvable plutôt que d'ouvrir une page approchante."""
    index = index_cours()
    nom = _matiere(matiere, index)
    fiche = index[nom]
    if chapitre:
        titre = _chapitre(chapitre, fiche["chapitres"])
        if titre and fiche["chapitres"][titre]:
            return fiche["chapitres"][titre], f"{nom} — {titre}"
        raise Introuvable(f"chapitre « {chapitre} » introuvable pour {nom}")
    if precision and set(plat(precision).split()) - _GENERIQUES:
        titre = _chapitre(precision, fiche["chapitres"])
        if titre and fiche["chapitres"][titre]:
            return fiche["chapitres"][titre], f"{nom} — {titre}"
    reprise = _lu(nom)
    if reprise:
        return reprise["page"], f"{nom} — {reprise['libelle']}"
    if fiche["page"]:
        return fiche["page"], nom
    intro = next((t for t in fiche["chapitres"] if re.match(r"\s*00?\s*-", t)), "")
    if intro and fiche["chapitres"][intro]:
        return fiche["chapitres"][intro], f"{nom} — {intro}"
    raise Introuvable(f"je ne connais pas la page de la matière {nom} (précise un chapitre ou ajoute-la à pages_matieres)")
