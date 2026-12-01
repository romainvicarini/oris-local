"""Point d'entrée.

python -m oris_local            -> serveur + interface (http://127.0.0.1:8790)
python -m oris_local dis "..."  -> une demande en texte, réponse dans le terminal (sans serveur)
"""
from __future__ import annotations

import sys


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] in ("dis", "chat"):
        from .brain import traiter
        rep = traiter(" ".join(sys.argv[2:]))
        print(rep.texte)
        if rep.details:
            print(rep.details)
        return
    import httpx
    import uvicorn

    from .config import CFG, DATA
    try:  # une seule instance : jamais deux planificateurs en parallèle
        httpx.get(f"http://127.0.0.1:{CFG['port']}/", timeout=2)
        print("ORIS tourne déjà.")
        return
    except httpx.HTTPError:
        pass
    if sys.stdout is None or sys.stderr is None:  # lancé par pythonw (sans console) : journal fichier
        sys.stdout = sys.stderr = open(DATA / "logs" / "oris.log", "a", encoding="utf-8", buffering=1)
    uvicorn.run("oris_local.server:app", host="127.0.0.1", port=CFG["port"], log_level="warning")


if __name__ == "__main__":
    main()
