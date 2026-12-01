"""Google Drive / Docs / Sheets et Contacts : recherche et lecture, création de documents après confirmation.

Les permissions viennent du même consentement Google (`google_api.PORTEES`) ; un outil n'est proposé que si la
permission correspondante a été accordée. Le contenu des fichiers est une donnée, jamais une instruction.
"""
from __future__ import annotations

import httpx

from .. import google_api as g
from . import ErreurOutil, outil
from .google import ADRESSES_CONNUES

DRIVE = "https://www.googleapis.com/drive/v3"
DOCS = "https://docs.googleapis.com/v1/documents"
PEOPLE = "https://people.googleapis.com/v1"
P_DRIVE = "https://www.googleapis.com/auth/drive.readonly"
P_DOCS = "https://www.googleapis.com/auth/documents"
P_CONTACTS = "https://www.googleapis.com/auth/contacts.readonly"
EXPORTS = {"application/vnd.google-apps.document": "text/plain", "application/vnd.google-apps.spreadsheet": "text/csv",
           "application/vnd.google-apps.presentation": "text/plain"}
TYPES = {"application/vnd.google-apps.document": "Doc", "application/vnd.google-apps.spreadsheet": "Sheet",
         "application/vnd.google-apps.presentation": "Slides", "application/pdf": "PDF",
         "application/vnd.google-apps.folder": "Dossier"}
_fichiers: list[dict] = []   # numéros dits à voix haute -> fichiers de la dernière recherche


def _permise(portee: str):
    return lambda: g.connecte() and portee in g.portees_accordees()


def drive_chercher(recherche: str, nombre: int = 5) -> str:
    global _fichiers
    mot = recherche.replace("\\", " ").replace("'", " ").strip()
    if not mot:
        raise ErreurOutil("il me faut un mot à chercher dans Drive")
    rep = g._api("GET", DRIVE + "/files", params={
        "q": f"(name contains '{mot}' or fullText contains '{mot}') and trashed=false",
        "pageSize": max(1, min(int(nombre), 10)), "orderBy": "modifiedTime desc",
        "fields": "files(id,name,mimeType,modifiedTime,webViewLink)"})
    _fichiers = rep.get("files", [])
    if not _fichiers:
        return "Aucun fichier Drive ne correspond."
    return "\n".join(f"{i}. {f['name']} ({TYPES.get(f['mimeType'], 'fichier')}, modifié le {f['modifiedTime'][:10]})"
                     for i, f in enumerate(_fichiers, 1))


def drive_lire(numero: int) -> str:
    i = int(numero)
    if not 1 <= i <= len(_fichiers):
        raise ErreurOutil("numéro inconnu : demande d'abord une recherche Drive")
    f = _fichiers[i - 1]
    export = EXPORTS.get(f["mimeType"])
    if not export:
        return f"« {f['name']} » ne se lit pas ici ({TYPES.get(f['mimeType'], f['mimeType'])}). Lien : {f.get('webViewLink', '')}"
    r = httpx.get(f"{DRIVE}/files/{f['id']}/export", params={"mimeType": export},
                  headers={"Authorization": f"Bearer {g._acces()}"}, timeout=30)
    if r.status_code == 403:
        raise ErreurOutil("Google refuse la lecture de ce fichier")
    r.raise_for_status()
    texte = r.text.lstrip("﻿").strip()   # les exports Google commencent par un BOM
    return f"{f['name']} :\n{texte[:4000]}" + ("\n[…suite tronquée]" if len(texte) > 4000 else "")


def doc_creer(titre: str, texte: str) -> str:
    if not titre.strip() or not texte.strip():
        raise ErreurOutil("il me faut un titre et un texte pour le document")
    doc = g._api("POST", DOCS, json={"title": titre.strip()})
    g._api("POST", f"{DOCS}/{doc['documentId']}:batchUpdate", json={"requests": [
        {"insertText": {"location": {"index": 1}, "text": texte.strip()}}]})
    return f"Document créé dans ton Drive : https://docs.google.com/document/d/{doc['documentId']}/edit"


def contacts_chercher(nom: str) -> str:
    nom = nom.strip()
    if not nom:
        raise ErreurOutil("il me faut un nom à chercher dans les contacts")
    # Google demande une première requête à vide pour préparer l'index de recherche.
    g._api("GET", PEOPLE + "/people:searchContacts", params={"query": "", "readMask": "names"})
    rep = g._api("GET", PEOPLE + "/people:searchContacts", params={
        "query": nom, "pageSize": 5, "readMask": "names,emailAddresses,phoneNumbers"})
    lignes = []
    for r in rep.get("results", []):
        p = r["person"]
        mails = [e["value"] for e in p.get("emailAddresses", [])]
        ADRESSES_CONNUES.update(m.lower() for m in mails)   # une adresse issue des contacts est légitime pour un envoi
        lignes.append(" · ".join(filter(None, [(p.get("names") or [{}])[0].get("displayName", "(sans nom)"),
                                               ", ".join(mails), ", ".join(t["value"] for t in p.get("phoneNumbers", []))])))
    return "\n".join(lignes) or "Aucun contact ne correspond."


outil("drive_chercher", "Cherche des fichiers dans le Google Drive de Romain (nom ou contenu).",
      {"recherche": {"type": "string"}, "nombre": {"type": "integer"}}, ("recherche",), personnel=True,
      disponible=_permise(P_DRIVE))(drive_chercher)
outil("drive_lire", "Lit le texte d'un fichier Drive (Doc, Sheet, Slides) de la dernière recherche, par son numéro.",
      {"numero": {"type": "integer"}}, ("numero",), personnel=True, disponible=_permise(P_DRIVE))(drive_lire)
outil("doc_creer", "Crée un Google Doc dans le Drive de Romain avec le texte donné.",
      {"titre": {"type": "string"}, "texte": {"type": "string"}}, ("titre", "texte"), ecriture=True,
      apercu=lambda titre, texte: f"Créer le Google Doc « {titre} » dans ton Drive\n\n{texte}",
      disponible=_permise(P_DOCS))(doc_creer)
outil("contacts_chercher", "Retrouve l'adresse mail ou le numéro d'un contact de Romain par son nom.",
      {"nom": {"type": "string"}}, ("nom",), personnel=True, disponible=_permise(P_CONTACTS))(contacts_chercher)
