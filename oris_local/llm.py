"""Moteurs de langage, du moins cher au plus cher. Le local est toujours le repli.

- local        : Ollama sur 127.0.0.1, coût marginal nul (avec ou sans outils).
- claude_code  : CLI `claude -p`, inclus dans l'abonnement ; lancé SANS aucun outil ni connecteur.
- anthropic / openai : API payantes, dans un plafond mensuel GLOBAL (`llm.budget_mensuel_eur`, 0 = coupé),
                 alerte à 80 %, coupure à 100 %. Chaque appel est journalisé avec son coût estimé.
- gratuit      : API gratuite compatible OpenAI, questions générales uniquement (jamais de donnée personnelle).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone

import httpx

from . import db
from .config import CFG, DATA
from .outils import SIMULATION

# Tarifs en USD par million de tokens (entrée, sortie), relevés le 2026-11-16. Surchargeables : `llm.tarifs`.
USD_EUR = 0.92
TARIFS = {
    "claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-4-5": (1.0, 5.0),
    "gpt-5-mini": (0.25, 2.0),
}
TARIF_INCONNU = (5.0, 25.0)   # modèle absent de la table : on compte large pour ne jamais sous-estimer
MAX_SORTIE = 2000


class MoteurIndisponible(RuntimeError):
    pass


class BudgetAtteint(MoteurIndisponible):
    pass


# --- local ---------------------------------------------------------------------
def discuter(messages: list[dict], tools: list[dict] | None = None, modele: str | None = None,
             max_tokens: int = 500, temperature: float = 0.3, reflexion=None, format: str | dict | None = None) -> dict:
    """Appel brut à Ollama ; renvoie la réponse complète (message, compteurs, durées).
    `reflexion` : None = réglage `llm.reflexion` (False pour Qwen3 Instruct ; "low" pour gpt-oss)."""
    if reflexion is None:
        reflexion = CFG["llm"].get("reflexion", False)
    corps = {
        "model": modele or CFG["llm"]["local_model"], "messages": messages, "stream": False, "think": reflexion,
        "keep_alive": "2h",
        # num_ctx identique partout : le changer d'un appel à l'autre force Ollama à recharger le modèle.
        "options": {"num_predict": max_tokens, "temperature": temperature, "top_p": 0.9, "num_ctx": CFG["llm"]["num_ctx"]},
    }
    if tools:
        corps["tools"] = tools
    if format:
        corps["format"] = format   # « json » ou un schéma JSON : Ollama contraint la sortie
    try:
        r = httpx.post(f"{CFG['llm']['ollama_url']}/api/chat", json=corps, timeout=300)
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise MoteurIndisponible(f"Ollama indisponible : {type(e).__name__}") from e
    return r.json()


def local(messages: list[dict], max_tokens: int = 400, temperature: float = 0.5, json_mode: bool = False) -> str:
    return nettoyer(discuter(messages, max_tokens=max_tokens, temperature=temperature,
                             reflexion=CFG["llm"].get("reflexion", False))["message"]["content"])


_DERIVE = re.compile(r"[぀-ヿ㐀-鿿가-힯＀-￯]")


def nettoyer(texte: str) -> str:
    """Les petits modèles dérivent parfois vers une autre langue en fin de réponse : on coupe à la dérive."""
    texte = re.sub(r"<think>.*?</think>", "", texte, flags=re.S)
    m = _DERIVE.search(texte)
    if m:
        texte = texte[: m.start()]
        fin = max(texte.rfind("."), texte.rfind("!"), texte.rfind("?"))
        texte = texte[: fin + 1] if fin > 0 else texte
    return texte.strip()


def local_ok() -> bool:
    try:
        r = httpx.get(f"{CFG['llm']['ollama_url']}/api/tags", timeout=3)
        noms = [m["name"] for m in r.json().get("models", [])]
        return CFG["llm"]["local_model"] in noms
    except httpx.HTTPError:
        return False


def prechauffer() -> None:
    """Charge le modèle en mémoire pour que la première réponse soit rapide."""
    try:
        httpx.post(f"{CFG['llm']['ollama_url']}/api/generate", timeout=300, json={
            "model": CFG["llm"]["local_model"], "prompt": "", "keep_alive": "2h",
            "options": {"num_ctx": CFG["llm"]["num_ctx"]}})
    except httpx.HTTPError:
        pass


# --- budget des API payantes ------------------------------------------------------
def budget() -> float:
    return float(CFG["llm"]["budget_mensuel_eur"])


def budget_restant() -> float:
    return max(0.0, budget() - db.depense_du_mois())


def _tarif(modele: str) -> tuple[float, float]:
    t = CFG["llm"].get("tarifs", {}).get(modele) or TARIFS.get(modele) or TARIF_INCONNU
    return float(t[0]), float(t[1])


def cout_eur(modele: str, tokens_entree: int, tokens_sortie: int) -> float:
    pin, pout = _tarif(modele)
    return (tokens_entree * pin + tokens_sortie * pout) / 1e6 * USD_EUR


def _verifier_budget(modele: str, prompt: str) -> None:
    """Refuse AVANT l'appel si le pire cas (réponse la plus longue possible) ferait dépasser le plafond."""
    pire = cout_eur(modele, len(prompt) // 2 + 500, MAX_SORTIE)
    if budget() <= 0 or db.depense_du_mois() + pire > budget():
        mois = datetime.now(timezone.utc).strftime("%Y-%m")
        if not db.q("SELECT 1 FROM journal WHERE action='budget.coupure' AND detail=?", (mois,)):
            db.journaliser("budget.coupure", mois)
            _prevenir("ORIS — budget cloud atteint",
                      f"Le plafond de {budget():.2f} € est atteint pour ce mois : je continue avec le modèle local.")
        raise BudgetAtteint("budget mensuel atteint")


def _prevenir(titre: str, texte: str) -> None:
    from . import scheduler
    scheduler.publier(titre, texte)


def _noter(moteur: str, modele: str, tin: int, tout: int, objet: str) -> float:
    cout = cout_eur(modele, tin, tout)
    avant = db.depense_du_mois()
    db.noter_appel_cloud(moteur, modele, tin, tout, cout, objet)
    seuil = budget() * float(CFG["llm"]["alerte_budget"])
    if budget() > 0 and avant < seuil <= avant + cout:
        db.journaliser("budget.alerte", f"{avant + cout:.4f} / {budget():.2f}")
        _prevenir("ORIS — budget cloud à 80 %", f"Tu as dépensé {avant + cout:.2f} € sur {budget():.2f} € ce mois-ci.")
    return cout


def payant_disponible() -> str | None:
    """API payante utilisable maintenant (clé présente ET budget restant), sinon None."""
    if budget_restant() <= 0:
        return None
    ordre = ["anthropic", "openai"] if CFG["llm"]["payant"] != "openai" else ["openai", "anthropic"]
    cles = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
    return next((m for m in ordre if os.getenv(cles[m])), None)


def anthropic(prompt: str, systeme: str, objet: str) -> str:
    modele = CFG["llm"]["anthropic_model"]
    _verifier_budget(modele, prompt + systeme)
    if SIMULATION.get():
        _noter("anthropic", modele, 0, 0, objet)
        return "(simulation) réponse Anthropic"
    import anthropic as sdk
    try:
        rep = sdk.Anthropic(timeout=90.0).messages.create(
            model=modele, max_tokens=MAX_SORTIE, system=systeme, output_config={"effort": "low"},
            messages=[{"role": "user", "content": prompt}])
    except sdk.APIError as e:
        raise MoteurIndisponible(f"Anthropic : {type(e).__name__}") from e
    _noter("anthropic", modele, rep.usage.input_tokens, rep.usage.output_tokens, objet)
    if rep.stop_reason == "refusal":
        raise MoteurIndisponible("Anthropic a décliné la demande")
    return "".join(b.text for b in rep.content if b.type == "text").strip()


def openai(prompt: str, systeme: str, objet: str) -> str:
    modele = CFG["llm"]["openai_model"]
    _verifier_budget(modele, prompt + systeme)
    if SIMULATION.get():
        _noter("openai", modele, 0, 0, objet)
        return "(simulation) réponse OpenAI"
    try:
        r = httpx.post("https://api.openai.com/v1/chat/completions", timeout=90,
                       headers={"Authorization": f"Bearer {os.getenv('OPENAI_API_KEY')}"},
                       json={"model": modele, "max_completion_tokens": MAX_SORTIE,
                             "messages": [{"role": "system", "content": systeme}, {"role": "user", "content": prompt}]})
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise MoteurIndisponible(f"OpenAI : {type(e).__name__}") from e
    d = r.json()
    _noter("openai", modele, d["usage"]["prompt_tokens"], d["usage"]["completion_tokens"], objet)
    return (d["choices"][0]["message"]["content"] or "").strip()


def payant(prompt: str, systeme: str, objet: str, fournisseur: str | None = None) -> tuple[str, str]:
    f = fournisseur or payant_disponible()
    if f not in ("anthropic", "openai") or not os.getenv({"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}[f]):
        raise MoteurIndisponible("aucune API payante configurée")
    return (anthropic if f == "anthropic" else openai)(prompt, systeme, objet), f


# --- Claude Code sans écran (abonnement, 0 €) ---------------------------------------
def claude_code_disponible() -> bool:
    return CFG["llm"]["cloud"] == "claude_code" and bool(shutil.which("claude"))


def claude_code(prompt: str, systeme: str, objet: str) -> str:
    if SIMULATION.get():
        db.noter_appel_cloud("claude_code", "abonnement", 0, 0, 0.0, objet)
        return "(simulation) réponse Claude Code"
    vide = DATA / "claude_vide"   # dossier vide : aucun CLAUDE.md ni fichier de projet à lire
    vide.mkdir(exist_ok=True)
    # `--tools ""` retire tous les outils intégrés, `--strict-mcp-config` sans configuration retire tous les
    # connecteurs (Gmail, Agenda, Notion…) : Claude ne peut que répondre par du texte.
    cmd = [shutil.which("claude"), "-p", prompt, "--output-format", "json", "--append-system-prompt", systeme,
           "--tools", "", "--strict-mcp-config"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=180, cwd=vide,
                           stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        data = json.loads(p.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError, OSError) as e:
        raise MoteurIndisponible(f"Claude Code a échoué ({type(e).__name__})") from e
    if p.returncode != 0 or data.get("is_error"):
        raise MoteurIndisponible("Claude Code a échoué")
    u = data.get("usage", {})
    db.noter_appel_cloud("claude_code", "abonnement", u.get("input_tokens", 0), u.get("output_tokens", 0), 0.0, objet)
    return (data.get("result") or "").strip()


# --- API gratuite : questions générales seulement -------------------------------------
_PERSO = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|\b(?:\+33|0)[1-9](?:[ .]?\d{2}){4}\b|"
                    r"\b(mon|ma|mes|moi|je|j'ai|m'a|notre|nos)\b", re.I)


def est_personnel(texte: str) -> bool:
    """Vrai si le texte peut contenir une donnée personnelle : adresse, téléphone, première personne, nom mémorisé."""
    if _PERSO.search(texte):
        return True
    bas = texte.lower()
    for m in db.memoires():
        if any(len(mot) > 3 and mot[:1].isupper() and mot.lower() in bas for mot in re.findall(r"\w+", m["contenu"])[1:]):
            return True
    return False


def gratuit_disponible() -> bool:
    g = CFG["llm"]["gratuit"]
    return bool(g["url"] and g["modele"] and os.getenv("ORIS_GRATUIT_API_KEY"))


def gratuit(question: str) -> str:
    """Envoie la question SEULE (ni mémoire, ni historique, ni résultat d'outil)."""
    if not gratuit_disponible():
        raise MoteurIndisponible("aucune API gratuite configurée")
    if est_personnel(question):
        raise MoteurIndisponible("donnée personnelle : pas d'envoi à un service gratuit")
    g = CFG["llm"]["gratuit"]
    if SIMULATION.get():
        return "(simulation) réponse gratuite"
    try:
        r = httpx.post(g["url"].rstrip("/") + "/chat/completions", timeout=60,
                       headers={"Authorization": f"Bearer {os.getenv('ORIS_GRATUIT_API_KEY')}"},
                       json={"model": g["modele"], "max_tokens": 600, "messages": [
                           {"role": "system", "content": "Réponds en français, en 2 à 4 phrases, sans markdown."},
                           {"role": "user", "content": question}]})
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise MoteurIndisponible(f"API gratuite : {type(e).__name__}") from e
    db.noter_appel_cloud("gratuit", g["modele"], 0, 0, 0.0, question[:80])
    return (r.json()["choices"][0]["message"]["content"] or "").strip()


# --- compatibilité avec l'existant ------------------------------------------------------
def cloud_autorise() -> str | None:
    """Moteur cloud automatique utilisable, du moins cher au plus cher, ou None."""
    return "claude_code" if claude_code_disponible() else payant_disponible()


def cloud(prompt: str, systeme: str, objet: str) -> str:
    if claude_code_disponible():
        return claude_code(prompt, systeme, objet)
    return payant(prompt, systeme, objet)[0]
