"""Analyse déterministe des expressions de temps en français (sans LLM).

extraire(texte) -> (datetime aware | None, texte sans l'expression de temps)
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .config import CFG

TZ = ZoneInfo(CFG["fuseau"])

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]
NOMBRES = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8,
           "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "quinze": 15, "vingt": 20, "trente": 30,
           "quarante": 40, "quarante-cinq": 45, "cinquante": 50}
MOMENTS = {"matin": (8, 0), "midi": (12, 0), "après-midi": (14, 0), "apres-midi": (14, 0),
           "soir": (19, 0), "minuit": (0, 0)}

_N = r"(\d+|" + "|".join(sorted(NOMBRES, key=len, reverse=True)) + r")"


def _num(s: str) -> int:
    return int(s) if s.isdigit() else NOMBRES[s]


def _retire(texte: str, spans: list[tuple[int, int]]) -> str:
    for a, b in sorted(spans, reverse=True):
        texte = texte[:a] + " " + texte[b:]
    return re.sub(r"\s+", " ", texte).strip(" ,.")


def extraire(texte: str, maintenant: datetime | None = None) -> tuple[datetime | None, str]:
    now = maintenant or datetime.now(TZ)
    # La reconnaissance vocale écrit parfois « 7 h.15 » ou « 7h:15 » : on ramène à « 7 h 15 ».
    texte = re.sub(r"(\d{1,2})\s*h\s*[.:,]\s*(\d{2})\b", r"\1 h \2", texte)
    t = " " + texte.strip() + " "
    low = t.lower()

    # 1) Relatif : "dans 10 minutes", "dans 2 heures", "dans une heure et demie", "dans 3 jours"
    m = re.search(rf"\bdans\s+{_N}\s*(minutes?|min|heures?|h|jours?|semaines?)(\s+et\s+demie)?\b", low)
    if m:
        n, unite = _num(m.group(1)), m.group(2)
        if unite.startswith("min"):
            d = now + timedelta(minutes=n)
        elif unite.startswith("h"):
            d = now + timedelta(hours=n, minutes=30 if m.group(3) else 0)
        elif unite.startswith("jour"):
            d = (now + timedelta(days=n)).replace(hour=9, minute=0)
        else:
            d = (now + timedelta(weeks=n)).replace(hour=9, minute=0)
        return d.replace(second=0, microsecond=0), _retire(t, [m.span()])

    jour: datetime | None = None
    heure: tuple[int, int] | None = None
    spans: list[tuple[int, int]] = []

    # 2) Jour
    m = re.search(r"\b(aujourd'hui|aujourd’hui|ce soir|cet après-midi|ce matin|après-demain|apres-demain|demain)\b", low)
    if m:
        mot = m.group(1)
        delta = 2 if mot.startswith("apr") else 1 if mot == "demain" else 0
        jour = now + timedelta(days=delta)
        spans.append(m.span())
        if mot == "ce soir":
            heure = MOMENTS["soir"]
        elif mot == "ce matin":
            heure = MOMENTS["matin"]
        elif mot == "cet après-midi":
            heure = MOMENTS["après-midi"]
    # Une date explicite (« jeudi 3 décembre », « 2026-12-03 ») prime sur le seul nom du jour.
    if jour is None:
        m = re.search(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)", low)
        if m:
            try:
                jour = now.replace(year=int(m.group(1)), month=int(m.group(2)), day=int(m.group(3)))
                spans.append(m.span())
            except ValueError:
                jour = None
    if jour is None:
        m = re.search(r"\b(?:(?:" + "|".join(JOURS) + r")\s+)?(?:le\s+)?(\d{1,2}|1er)\s+(" + "|".join(MOIS)
                      + r")(?:\s+(\d{4}))?\b", low)
        if m:
            j = 1 if m.group(1) == "1er" else int(m.group(1))
            mois = MOIS.index(m.group(2)) + 1
            an = int(m.group(3)) if m.group(3) else now.year
            try:
                jour = now.replace(year=an, month=mois, day=j)
                if not m.group(3) and jour.date() < now.date():
                    jour = jour.replace(year=an + 1)
                spans.append(m.span())
            except ValueError:  # 31 février, 29 février d'une année non bissextile : on ignore la date
                jour = None
    if jour is None:
        m = re.search(r"\b(?:le\s+|ce\s+)?(" + "|".join(JOURS) + r")(\s+prochain)?\b", low)
        if m:
            cible = JOURS.index(m.group(1))
            delta = (cible - now.weekday()) % 7 or 7
            jour = now + timedelta(days=delta)
            spans.append(m.span())

    # 3) Heure : "14h", "14 h", "14h30", "14 heures 30", "à 9:15", "midi", "le matin"
    m = re.search(r"\b(?:à\s+|a\s+|vers\s+)?(\d{1,2})\s*(?:h|heures?|:)\s*(\d{2})?(?!\w)", low)
    if m and int(m.group(1)) < 24:
        heure = (int(m.group(1)), int(m.group(2) or 0))
        spans.append(m.span())
    elif heure is None:
        m = re.search(r"\b(?:à\s+|a\s+|dans\s+l'|le\s+|l'|en\s+)?(après-midi|apres-midi|midi|minuit|matin|soir)\b", low)
        if m:
            heure = MOMENTS[m.group(1)]
            spans.append(m.span())

    if jour is None and heure is None:
        return None, texte.strip()
    if jour is None:
        d = now.replace(hour=heure[0], minute=heure[1], second=0, microsecond=0)
        if d <= now:
            d += timedelta(days=1)
    else:
        h = heure or (9, 0)
        d = jour.replace(hour=h[0], minute=h[1], second=0, microsecond=0)
    return d, _retire(t, spans)


def dire_date(d: datetime, avec_heure: bool = True) -> str:
    """Formulation naturelle pour la voix : 'demain à 14 h', 'vendredi 20 novembre à 9 h 30'."""
    now = datetime.now(TZ)
    d = d.astimezone(TZ)
    ecart = (d.date() - now.date()).days
    if ecart == 0:
        j = "aujourd'hui"
    elif ecart == 1:
        j = "demain"
    elif ecart == 2:
        j = "après-demain"
    elif 0 < ecart < 7:
        j = JOURS[d.weekday()]
    else:
        j = f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}"
    if not avec_heure:
        return j
    h = f"{d.hour} h" + (f" {d.minute:02d}" if d.minute else "")
    return f"{j} à {h}"
