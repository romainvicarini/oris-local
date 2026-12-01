"""Stockage SQLite d'ORIS local.

Tables séparées par nature (exigence du brief) :
- memoires     : souvenirs validés, classés (instruction | preference | personnel | projet | habitude)
- rappels      : rappels datés, avec statut (en_attente | envoye | manque | annule)
- taches       : tâches locales (repli quand Notion n'est pas branché)
- historique   : échanges récents, purgés au-delà de 30 jours (historique technique)
- appels_cloud : journal des appels cloud et coût estimé
- journal      : actions effectuées (audit)
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timedelta, timezone

from .config import DATA

_LOCK = threading.RLock()
_CONN = sqlite3.connect(DATA / "oris.db", check_same_thread=False, isolation_level=None)
_CONN.row_factory = sqlite3.Row
_CONN.execute("PRAGMA journal_mode=WAL")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS raccourcis_voix(id INTEGER PRIMARY KEY, phrase TEXT NOT NULL UNIQUE, action TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS veilles_agenda(
 agenda TEXT NOT NULL, evenement TEXT NOT NULL, titre TEXT NOT NULL, debut TEXT NOT NULL, fin TEXT NOT NULL,
 lieu TEXT NOT NULL, PRIMARY KEY(agenda, evenement));
CREATE TABLE IF NOT EXISTS eleves_cours(nom TEXT PRIMARY KEY, numero TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS memoires (
  id INTEGER PRIMARY KEY, categorie TEXT NOT NULL, contenu TEXT NOT NULL,
  cree_le TEXT NOT NULL, source TEXT DEFAULT 'utilisateur');
CREATE TABLE IF NOT EXISTS rappels (
  id INTEGER PRIMARY KEY, texte TEXT NOT NULL, echeance TEXT NOT NULL,
  statut TEXT NOT NULL DEFAULT 'en_attente', cree_le TEXT NOT NULL, traite_le TEXT);
CREATE INDEX IF NOT EXISTS idx_rappels_statut ON rappels(statut, echeance);
CREATE TABLE IF NOT EXISTS taches (
  id INTEGER PRIMARY KEY, titre TEXT NOT NULL, echeance TEXT, statut TEXT NOT NULL DEFAULT 'a_faire',
  cree_le TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS historique (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, role TEXT NOT NULL, texte TEXT NOT NULL, moteur TEXT);
CREATE TABLE IF NOT EXISTS appels_cloud (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, moteur TEXT NOT NULL, modele TEXT,
  tokens_entree INTEGER DEFAULT 0, tokens_sortie INTEGER DEFAULT 0, cout_eur REAL DEFAULT 0, objet TEXT);
CREATE TABLE IF NOT EXISTS journal (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, action TEXT NOT NULL, detail TEXT, ok INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS reveil_jours (
  jour TEXT PRIMARY KEY, heure TEXT, source TEXT NOT NULL, raison TEXT, maj TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS declencheur (
  id INTEGER PRIMARY KEY, cle TEXT NOT NULL UNIQUE, empreinte TEXT NOT NULL, titre TEXT NOT NULL, debut TEXT NOT NULL,
  statut TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', donnees TEXT NOT NULL, maj TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS declencheur_etat (nom TEXT PRIMARY KEY, valeur TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS confirmations (
  id INTEGER PRIMARY KEY, cree_le TEXT NOT NULL, outil TEXT NOT NULL, arguments TEXT NOT NULL, apercu TEXT NOT NULL,
  statut TEXT NOT NULL DEFAULT 'en_attente', traite_le TEXT, resultat TEXT);
"""
_CONN.executescript(_SCHEMA)


def maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def q(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    with _LOCK:
        return _CONN.execute(sql, params).fetchall()


def ex(sql: str, params: tuple = ()) -> int:
    with _LOCK:
        cur = _CONN.execute(sql, params)
        return cur.lastrowid


def journaliser(action: str, detail: str = "", ok: bool = True) -> None:
    ex("INSERT INTO journal(ts, action, detail, ok) VALUES (?,?,?,?)", (maintenant(), action, detail[:2000], int(ok)))


# --- rappels ---------------------------------------------------------------
def ajouter_rappel(texte: str, echeance_utc: datetime) -> int:
    rid = ex("INSERT INTO rappels(texte, echeance, cree_le) VALUES (?,?,?)",
             (texte, echeance_utc.astimezone(timezone.utc).isoformat(timespec="seconds"), maintenant()))
    journaliser("rappel.cree", f"#{rid} {texte} @ {echeance_utc.isoformat()}")
    return rid


def rappels_en_attente() -> list[sqlite3.Row]:
    return q("SELECT * FROM rappels WHERE statut='en_attente' ORDER BY echeance")


def rappels_echus(avant: datetime) -> list[sqlite3.Row]:
    return q("SELECT * FROM rappels WHERE statut='en_attente' AND echeance <= ? ORDER BY echeance",
             (avant.astimezone(timezone.utc).isoformat(timespec="seconds"),))


def marquer_rappel(rid: int, statut: str) -> None:
    ex("UPDATE rappels SET statut=?, traite_le=? WHERE id=?", (statut, maintenant(), rid))
    journaliser(f"rappel.{statut}", f"#{rid}")


# --- mémoire ---------------------------------------------------------------
CATEGORIES = ("instruction", "preference", "personnel", "projet", "habitude")


def memoriser(contenu: str, categorie: str = "personnel") -> int:
    categorie = categorie if categorie in CATEGORIES else "personnel"
    mid = ex("INSERT INTO memoires(categorie, contenu, cree_le) VALUES (?,?,?)", (categorie, contenu, maintenant()))
    journaliser("memoire.ajout", f"#{mid} [{categorie}] {contenu}")
    return mid


def memoires(categorie: str | None = None) -> list[sqlite3.Row]:
    if categorie:
        return q("SELECT * FROM memoires WHERE categorie=? ORDER BY id", (categorie,))
    return q("SELECT * FROM memoires ORDER BY categorie, id")


def oublier(mid: int) -> bool:
    if not q("SELECT id FROM memoires WHERE id=?", (mid,)):
        return False
    ex("DELETE FROM memoires WHERE id=?", (mid,))
    journaliser("memoire.suppression", f"#{mid}")
    return True


def modifier_memoire(mid: int, contenu: str, categorie: str | None = None) -> bool:
    if not q("SELECT id FROM memoires WHERE id=?", (mid,)):
        return False
    ex("UPDATE memoires SET contenu=?, categorie=COALESCE(?,categorie) WHERE id=?", (contenu, categorie, mid))
    journaliser("memoire.modification", f"#{mid} {contenu}")
    return True


# --- tâches locales --------------------------------------------------------
def ajouter_tache(titre: str, echeance: str | None = None) -> int:
    tid = ex("INSERT INTO taches(titre, echeance, cree_le) VALUES (?,?,?)", (titre, echeance, maintenant()))
    journaliser("tache.locale.ajout", f"#{tid} {titre}")
    return tid


def taches_ouvertes() -> list[sqlite3.Row]:
    return q("SELECT * FROM taches WHERE statut!='fait' ORDER BY echeance IS NULL, echeance, id")


def terminer_tache(tid: int) -> None:
    ex("UPDATE taches SET statut='fait' WHERE id=?", (tid,))
    journaliser("tache.locale.fait", f"#{tid}")


# --- historique & cloud ----------------------------------------------------
def historiser(role: str, texte: str, moteur: str | None = None) -> None:
    ex("INSERT INTO historique(ts, role, texte, moteur) VALUES (?,?,?,?)", (maintenant(), role, texte[:4000], moteur))


def historique_recent(n: int = 8) -> list[sqlite3.Row]:
    return list(reversed(q("SELECT * FROM historique ORDER BY id DESC LIMIT ?", (n,))))


def purger_historique(jours: int = 30) -> None:
    limite = (datetime.now(timezone.utc) - timedelta(days=jours)).isoformat()
    ex("DELETE FROM historique WHERE ts < ?", (limite,))


def noter_appel_cloud(moteur: str, modele: str, tin: int, tout: int, cout: float, objet: str) -> None:
    ex("INSERT INTO appels_cloud(ts, moteur, modele, tokens_entree, tokens_sortie, cout_eur, objet) VALUES (?,?,?,?,?,?,?)",
       (maintenant(), moteur, modele, tin, tout, cout, objet[:200]))


def depense_du_mois() -> float:
    debut = datetime.now(timezone.utc).strftime("%Y-%m-01")
    r = q("SELECT COALESCE(SUM(cout_eur),0) AS s FROM appels_cloud WHERE ts >= ?", (debut,))
    return float(r[0]["s"])


def appels_du_mois() -> list[sqlite3.Row]:
    debut = datetime.now(timezone.utc).strftime("%Y-%m-01")
    return q("SELECT moteur, COUNT(*) AS n, COALESCE(SUM(cout_eur),0) AS cout FROM appels_cloud WHERE ts >= ? "
             "GROUP BY moteur ORDER BY cout DESC", (debut,))


# --- confirmations (écritures externes en attente de validation) -------------
def creer_confirmation(outil: str, arguments: dict, apercu: str) -> int:
    import json
    # Une seule action en attente à la fois : la nouvelle remplace l'ancienne.
    ex("UPDATE confirmations SET statut='remplacee', traite_le=? WHERE statut='en_attente'", (maintenant(),))
    return ex("INSERT INTO confirmations(cree_le, outil, arguments, apercu) VALUES (?,?,?,?)",
              (maintenant(), outil, json.dumps(arguments, ensure_ascii=False), apercu))


def prendre_confirmation(cid: int, limite: str) -> bool:
    with _LOCK:
        cur = _CONN.execute("UPDATE confirmations SET statut='confirmee', traite_le=? "
                            "WHERE id=? AND statut='en_attente' AND cree_le >= ?", (maintenant(), cid, limite))
        return cur.rowcount == 1


def clore_confirmation(cid: int, statut: str, resultat: str) -> None:
    ex("UPDATE confirmations SET statut=?, traite_le=?, resultat=? WHERE id=?", (statut, maintenant(), resultat[:2000], cid))
