"""Accès au noyau partagé configuré par le pont caméra ORIS."""
import os
from pathlib import Path
import sys

mirror = Path(os.getenv("ORIS_MIROIR") or Path(__file__).resolve().parents[3] / "smart_mirror_v1" / "smart_mirror")
if str(mirror) not in sys.path:
    sys.path.insert(0,str(mirror))
from camera.hand_posture import angle_doigt, deux_doigts, doigts_colles, milieu_doigts
