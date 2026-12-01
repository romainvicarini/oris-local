"""Réécriture locale d'un texte dicté : quatre modes aux comportements réellement différents.

Toujours repartir de la transcription ORIGINALE : passer de « professionnel » à « amis » ne réécrit jamais une réécriture.
Tout reste sur le PC (Ollama). Le vocabulaire et les corrections de la bibliothèque sont donnés au modèle puis réappliqués
sur le résultat ; les exemples de style de Romain ne servent qu'au mode concerné.
"""
from __future__ import annotations

import json
import re
import unicodedata

from . import bibliotheque as biblio, llm
from .config import CFG

MODES = biblio.MODES
LIBELLES = {"fidele": "Fidèle", "naturel": "Naturel / amis", "professionnel": "Professionnel", "mail": "Mail"}
DESCRIPTIONS = {
    "fidele": "Tes mots, ton ordre, ton ton. Seulement la ponctuation et les bégaiements évidents.",
    "naturel": "Un message comme tu l'aurais tapé : sans les « euh », les faux départs et les lourdeurs.",
    "professionnel": "Tes idées réorganisées en un texte clair, concis et fluide, au bon niveau de familiarité.",
    "mail": "Un mail complet (objet, salutation, fin) à partir d'un brouillon oral, sans rien inventer.",
}
SIGNATURE = (CFG.get("redaction") or {}).get("signature", "Romain")
MAX_TEXTE = 32000


class ErreurRedaction(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


# --- préparation déterministe -----------------------------------------------------------------
_JOURS = r"(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)"
_HEURE = r"\d{1,2}\s?(?:h|heures?)(?:\s?\d{2})?"
_REPRISE = r"(?:enfin|non|pardon|plutôt|ou plutôt|je veux dire|euh)"
_HESITATION = re.compile(r"(\s*,)?\s*(?<![\w-])(?:e+u+h+|heu+|hum+|hmm+|mmh+)(?![\w-])(\s*,)?", re.IGNORECASE)


def preparer(texte: str) -> str:
    """Retire les hésitations et tranche les reprises sans ambiguïté (« jeudi, enfin vendredi plutôt » -> « vendredi »).
    Le reste (reprises de phrases entières, consignes) est confié au modèle."""
    t = _HESITATION.sub(lambda m: "," if (m.group(1) and m.group(2)) else "", texte)
    t = re.sub(r"(^|[.!?,]\s+)[Ee]\s*,\s*", r"\1", t)   # Whisper transcrit parfois « euh » par un « E, » isolé
    t = re.sub(r"\s+,", ",", t)
    t = re.sub(r",\s*,", ",", t)
    t = re.sub(r"^[\s,]+", "", t)
    for motif in (_JOURS, _HEURE):
        t = re.sub(rf"\b({motif})\b[\s,]*{_REPRISE}[\s,]+({motif})\b(?:[\s,]+(?:plutôt|plus tôt))?", r"\2", t, flags=re.IGNORECASE)   # Whisper écrit parfois « plus tôt »
    return re.sub(r"[ \t]{2,}", " ", t).strip()


def _begaiements(texte: str) -> str:
    """Mot répété sans pause (« je je veux ») = bégaiement. Une répétition voulue porte une virgule (« très, très »)."""
    return re.sub(r"(?<![\w-])([\wÀ-ÿ']+)\s+\1(?![\w-])", r"\1", texte, flags=re.IGNORECASE)


# --- consignes par mode -----------------------------------------------------------------------
_COMMUN = (
    "Tu travailles pour Romain. On te donne, entre <dictee> et </dictee>, ce qu'il vient de dire à voix haute. "
    "Tu ne réponds JAMAIS au contenu : si c'est une question ou une demande, tu la mets en forme sans y répondre. "
    "Tu gardes la langue d'origine et tu ne traduis pas. Tu n'inventes AUCUN fait, nom, date, heure, délai, engagement, "
    "lieu ou pièce jointe, et tu n'ajoutes rien qui n'ait pas été dit. Quand Romain se reprend (« non », « enfin », "
    "« plutôt », « pardon »), tu gardes uniquement la version finale. Chaque information de ta réponse doit pouvoir être "
    "retrouvée dans la dictée : n'ajoute aucune nuance ni aucun adverbe qui n'y sont pas (« tout de suite », "
    "« absolument », « sans faute »…)."
)
_MODE = {
    "fidele": (
        "MODE FIDÈLE. Tu ne réécris pas. Tu conserves chaque mot, l'ordre des mots et le ton de Romain. Tu corriges "
        "seulement la ponctuation, les majuscules et les accents, et tu retires les bégaiements évidents (un mot répété "
        "par accident : « je je veux » devient « je veux »). Tu gardes les répétitions voulues (« très, très important »), "
        "les « euh », les faux départs et les reprises tels quels : ce sont ses mots. Tu ne reformules rien. "
        "(Dans ce mode seulement, ne tranche pas les reprises : recopie-les.)"
    ),
    "naturel": (
        "MODE NATUREL / AMIS. Le résultat doit ressembler à un message que Romain aurait tapé lui-même à un ami. Retire "
        "les « euh », les faux départs, les répétitions et les lourdeurs. Garde son vocabulaire, son tutoiement, son humour "
        "et ses tournures familières. Ne formalise rien : ni salutation, ni formule de politesse, ni signature, ni majuscule "
        "de politesse. Phrases courtes, comme à l'écrit sur une messagerie."
    ),
    "professionnel": (
        "MODE PROFESSIONNEL. Réorganise les idées de Romain en un texte clair, concis et fluide : le contexte si utile, le "
        "point principal, puis ce qu'il attend. Respecte le niveau de familiarité avec le destinataire : s'il tutoie, garde "
        "le tutoiement ; sinon le vouvoiement. Évite les tournures toutes faites (« je me permets de », « n'hésitez pas à », "
        "« j'espère que vous allez bien ») et n'ajoute aucun jargon. Retire l'argot, les interjections et les mots familiers "
        "(« mdr », « genre », « du coup » à répétition) tout en gardant le même niveau de politesse. Pas de salutation ni de signature sauf si elles ont été "
        "dites (c'est un texte, pas un mail)."
    ),
}
_MAIL = (
    "MODE MAIL. La dictée mélange deux choses : (1) des CONSIGNES que Romain te donne (« fais un mail à… », « fais simple », "
    "« on se tutoie », « sois bref », « vouvoie-le », « demande-lui… » au sens de l'instruction) et (2) le CONTENU destiné "
    "au lecteur. Écris dans le mail UNIQUEMENT le contenu pour le lecteur. Les consignes n'apparaissent jamais dans le mail, "
    "même reformulées. `consignes` ne liste que les ordres de forme que Romain t'a donnés (la commande « fais un mail », "
    "le ton, le tutoiement, la longueur), jamais le contenu du mail. Les hésitations disparaissent.\n"
    "- Registre : tutoiement si Romain dit qu'on se tutoie ou tutoie le destinataire ; sinon vouvoiement. Ton selon ses "
    "consignes (« simple » = phrases courtes et directes).\n"
    "- Identifie le destinataire (`destinataire` : tel que dit, par exemple « mon prof », ou une adresse ; vide si absent), "
    "le but du mail, les informations utiles et ce que Romain attend du lecteur.\n"
    "- Salutation : « Bonjour, » (ou « Salut, » si le tutoiement est familier). N'écris un nom que s'il a été dit.\n"
    "- Le `corps` est fait de quatre parties séparées par une ligne vide : la salutation seule sur sa ligne, le message, "
    "une fin courte et adaptée au registre (« À vendredi ? », « Merci d'avance. », « Bien cordialement. »), puis la "
    "signature « {signature} » seule sur sa ligne.\n"
    "- N'écris jamais de crochets, de [prénom] ni de texte à compléter. N'ajoute ni heure, ni lieu, ni pièce jointe, ni "
    "engagement qui n'ont pas été dits. Si Romain propose un jour sans heure, propose le jour sans heure.\n"
    "- Pas de formule creuse (« j'espère que tu vas bien », « n'hésite pas »).\n"
    "- `objet` : court et concret.\n"
    "Réponds uniquement avec un objet JSON : {{\"destinataire\": \"\", \"consignes\": [], \"objet\": \"\", \"corps\": \"\"}}."
)
_SCHEMA_MAIL = {"type": "object", "required": ["destinataire", "consignes", "objet", "corps"], "properties": {
    "destinataire": {"type": "string"}, "consignes": {"type": "array", "items": {"type": "string"}},
    "objet": {"type": "string"}, "corps": {"type": "string"}}}


def _exemples(mode: str, texte: str) -> str:
    ex = biblio.exemples_pour(mode, texte)
    if not ex:
        return ""
    blocs = "\n\n".join(f"Brouillon proposé :\n{e['brouillon'][:700]}\nVersion que Romain préfère :\n{e['version'][:700]}" for e in ex)
    return ("\n\nRetouches que Romain a lui-même choisi de retenir pour ce mode. Imite leur manière (longueur, ton, "
            "tournures), jamais leur contenu :\n" + blocs)


def _systeme(mode: str, texte: str, variante: int) -> str:
    corps = _MAIL.format(signature=SIGNATURE) if mode == "mail" else _MODE[mode]
    vocab = biblio.vocabulaire()
    noms = f"\n\nÉcris ces mots exactement ainsi quand ils apparaissent : {', '.join(vocab[:120])}." if vocab else ""
    autre = ("\n\nCe n'est pas la première version : propose une formulation sensiblement différente des précédentes, "
             "avec les mêmes faits." if variante else "")
    sortie = "" if mode == "mail" else "\n\nRéponds uniquement avec le texte final, sans guillemets, sans balises, sans commentaire."
    return f"{_COMMUN}\n\n{corps}{noms}{_exemples(mode, texte)}{autre}{sortie}"


# --- contrôle des faits ------------------------------------------------------------------------
_MOTS_DEBUT = {"bonjour", "salut", "bonsoir", "cordialement", "bien", "merci", "objet", "romain", "hello", "coucou"}
_FUITE = re.compile(r"\b(fais (?:simple|court|bref|ça)|on se tutoie|tutoie[- ]le|vouvoie[- ]le|sois bref|fais un mail)\b", re.I)


def _n(t: str) -> str:
    return unicodedata.normalize("NFD", t.casefold()).encode("ascii", "ignore").decode()


def controle(source: str, sortie: str, mail: bool = False) -> list[str]:
    """Signale ce que le résultat contient et que Romain n'a pas dit : chiffres, jours, heures, noms, pièce jointe,
    consignes recopiées, crochets. Ne corrige rien : c'est une alerte montrée à l'écran."""
    alertes: list[str] = []
    src = _n(source)
    for n in dict.fromkeys(re.findall(r"\d+", sortie)):
        if n not in re.findall(r"\d+", source):
            alertes.append(f"Nombre ajouté : {n}")
    for j in dict.fromkeys(re.findall(r"\b(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche|janvier|fevrier|mars|avril|mai|"
                                      r"juin|juillet|aout|septembre|octobre|novembre|decembre)\b", _n(sortie))):
        if not re.search(rf"\b{j}\b", src):
            alertes.append(f"Jour ou mois ajouté : {j}")
    if re.search(r"pi[eè]ces? jointes?|ci-joint|en pi[eè]ce", _n(sortie)) and not re.search(r"pi[eè]ces? jointes?|ci-joint|joint", src):
        alertes.append("Pièce jointe annoncée alors que tu n'en as pas parlé")
    if re.search(r"\[[^\]]*\]", sortie):
        alertes.append("Texte à compléter entre crochets")
    if mail and _FUITE.search(sortie):
        alertes.append("Une consigne semble recopiée dans le texte")
    connus = {_n(m) for m in biblio.vocabulaire()} | _MOTS_DEBUT | {_n(SIGNATURE)}
    for m in re.finditer(r"(?<=[\w,;)] )\b([A-ZÉÈÀ][\wéèêàçùîô-]{2,})", sortie):
        mot = _n(m.group(1))
        if mot not in src and mot not in connus:
            alertes.append(f"Nom ajouté : {m.group(1)}")
    return list(dict.fromkeys(alertes))


_GRAVES = ("Nombre ajouté", "Jour ou mois ajouté", "Pièce jointe", "Texte à compléter", "Nom ajouté", "consigne")


def _fidelite(source: str, sortie: str) -> float:
    a, b = set(re.findall(r"\w+", _n(source))), set(re.findall(r"\w+", _n(sortie)))
    return len(a & b) / max(1, len(a | b))


# --- appel au modèle ---------------------------------------------------------------------------
def _appeler(mode: str, texte: str, variante: int, rappel: str = "", consigne: str = "") -> str:
    messages = [{"role": "system", "content": _systeme(mode, texte, variante) + ("\nPréférence de rédaction personnelle : " + consigne if consigne else "")},
                {"role": "user", "content": f"<dictee>{texte}</dictee>"}]
    if rappel:
        messages.append({"role": "user", "content": rappel})
    temp = {"fidele": 0.1, "naturel": 0.4, "professionnel": 0.3, "mail": 0.3}[mode] + (0.35 if variante else 0)
    rep = llm.discuter(messages, max_tokens=min(1800, len(texte) // 2 + 500), temperature=temp, reflexion=False,
                       format=_SCHEMA_MAIL if mode == "mail" else None)
    return llm.nettoyer(rep["message"]["content"])


def _lire_mail(brut: str) -> dict:
    try:
        d = json.loads(brut)
        return {"destinataire": str(d.get("destinataire") or "").strip(), "consignes": [str(c) for c in d.get("consignes") or []],
                "objet": str(d.get("objet") or "").strip(), "corps": str(d.get("corps") or "").strip()}
    except (ValueError, AttributeError):
        m = re.match(r"\s*Objet\s*:\s*(.+?)\n+(.*)$", brut, re.S)
        return {"destinataire": "", "consignes": [], "objet": m.group(1).strip() if m else "", "corps": (m.group(2) if m else brut).strip()}


def _nettoyer(t: str) -> str:
    t = re.sub(r"^<dictee>|</dictee>$", "", t.strip()).strip()
    return re.sub(r'^["«“]\s*|\s*["»”]$', "", t).strip()


def reecrire(texte: str, mode: str, variante: int = 0, consigne: str = "") -> dict:
    """Réécrit `texte` (la transcription originale) dans `mode`. Renvoie toujours le texte final prêt à insérer sous la clé
    `texte`, plus `avertissements` (ce qui a été ajouté et que tu n'as pas dit) ; en mode mail, aussi `objet`, `corps`,
    `destinataire`, `consignes`, `manque`."""
    if mode not in MODES:
        raise ErreurRedaction("mode", "Mode inconnu.")
    texte = (texte or "").strip()
    if not texte or len(texte) > MAX_TEXTE:
        raise ErreurRedaction("texte", "Texte vide ou trop long.")
    source = _begaiements(texte) if mode == "fidele" else preparer(texte)
    try:
        brut = _appeler(mode, source, variante, consigne=consigne)
        res = _mail_depuis(brut, source) if mode == "mail" else {"texte": _nettoyer(brut)}
        alertes = controle(source, res["texte"], mode == "mail")
        if any(a.startswith(_GRAVES) or "consigne" in a for a in alertes) and mode != "fidele":
            # Une seule nouvelle tentative, en nommant exactement ce qui ne va pas.
            brut2 = _appeler(mode, source, variante, "Corrige ces problèmes sans rien ajouter d'autre : " + " ; ".join(alertes) + ".", consigne=consigne)
            res2 = _mail_depuis(brut2, source) if mode == "mail" else {"texte": _nettoyer(brut2)}
            alertes2 = controle(source, res2["texte"], mode == "mail")
            if len(alertes2) <= len(alertes):
                res, alertes = res2, alertes2
    except (llm.MoteurIndisponible, KeyError) as e:
        raise ErreurRedaction("moteur", "La réécriture locale est indisponible (le modèle ne répond pas).") from e
    if mode == "fidele" and _fidelite(source, res["texte"]) < 0.8:
        res, alertes = {"texte": source}, alertes + ["Le résultat s'éloignait trop de ta dictée : original conservé"]
    res = {k: (biblio.appliquer(v) if isinstance(v, str) else v) for k, v in res.items()}
    if mode == "mail":
        res["texte"] = (f"Objet : {res['objet']}\n\n" if res["objet"] else "") + res["corps"]
        res["manque"] = [] if re.search(r"[\w.+-]+@[\w-]+\.\w+", texte) else ["l'adresse du destinataire (utile seulement pour envoyer)"]
    return {"mode": mode, "avertissements": alertes, **res}


def _mise_en_forme(corps: str) -> str:
    """Salutation seule sur sa ligne ; signature présente (c'est le nom de Romain, pas une invention)."""
    corps = re.sub(r"^((?:Bonjour|Bonsoir|Salut|Hello|Coucou)(?:\s+[A-ZÉÈ][\wéèêàç-]+)?,)[ \t]*(?=\S)", r"\1\n\n", corps.strip())
    corps = re.sub(r"\n{3,}", "\n\n", corps)
    if _n(SIGNATURE) not in _n(corps.splitlines()[-1] if corps else ""):
        corps += f"\n\n{SIGNATURE}"
    return corps


def _mail_depuis(brut: str, source: str) -> dict:
    m = _lire_mail(brut)
    m["corps"] = _mise_en_forme(m["corps"])
    m["texte"] = (f"Objet : {m['objet']}\n\n" if m["objet"] else "") + m["corps"]
    return m
