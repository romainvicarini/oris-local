"""Exécute un script de test ORIS dans un processus neuf, avec données jetables."""
import os
import runpy
import sys
import tempfile
from pathlib import Path


def isoler():
    import dotenv

    sys.dont_write_bytecode = True
    for name in list(os.environ):
        if any(part in name.upper() for part in (
            "TOKEN", "KEY", "SECRET", "PASS", "CREDENTIAL", "ORIS_", "GOOGLE_", "TELEGRAM_", "NOTION_"
        )):
            del os.environ[name]
    dotenv.load_dotenv = lambda *args, **kwargs: False
    os.environ["ORIS_LOCAL_TOKEN"] = "fixture"
    tmp = Path(tempfile.mkdtemp(prefix="oris-w3-")).resolve()
    tempfile.tempdir = str(tmp)
    os.environ["ORIS_DATA"] = str(tmp)

    def garde(event, args):
        if (event == "socket.connect" and args[1][0] in ("127.0.0.1", "::1")
                and sys._getframe(1).f_code.co_name == "_fallback_socketpair"):
            return  # Paire privée d'asyncio sous Windows pour TestClient.
        if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "subprocess.Popen",
                     "os.system", "os.startfile", "os.kill"}:
            raise PermissionError("Opération interdite pendant les tests")
        if event == "open" and isinstance(args[0], (str, bytes)):
            path = Path(os.fsdecode(args[0])).absolute()
            name = path.name.lower()
            if name in {".env", "google_credentials.json"} or ("token" in name and name.endswith(".json")):
                raise PermissionError("Fichier protégé")
            if args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC) and not path.is_relative_to(tmp):
                raise PermissionError("Écriture hors du dossier temporaire")

    sys.addaudithook(garde)


if __name__ == "__main__":
    if sys.argv[1:] not in (["unitaires"], ["declencheur"]):
        sys.exit("Choisir unitaires ou declencheur")
    isoler()
    runpy.run_path(str(Path(__file__).with_name(sys.argv[1] + ".py")), run_name="__main__")
