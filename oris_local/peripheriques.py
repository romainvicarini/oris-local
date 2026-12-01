"""Périphériques physiques utilisés par la caméra DirectShow et le moteur audio."""
import re
import subprocess
import sounddevice as sd

from .config import CFG

AUTO = "Par défaut (Windows)"


def cameras():
    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace", timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return re.findall(r'^.*?"([^"\n]+)"\s+\(video\)', result.stderr, re.MULTILINE)


def camera_index():
    preferred = CFG["camera"].get("nom", AUTO)
    legacy = CFG["camera"]["index"]
    if preferred == AUTO:
        return legacy
    names = cameras()
    return names.index(preferred) if preferred in names else (0 if names else legacy)


def audio_devices(key):
    channel = "max_input_channels" if key=="microphone" else "max_output_channels"
    hosts = sd.query_hostapis()
    devices = [d for d in sd.query_devices() if d[channel] and hosts[d["hostapi"]]["name"]=="Windows DirectSound"]
    return {d["name"]:d["index"] for d in devices if not d["name"].lower().endswith(("audio principal","audio principale"))}


def audio_index(key):
    name = CFG["voix"].get(key, AUTO)
    if name == AUTO:
        return None
    return audio_devices(key).get(name)


def inventory():
    return {"camera":cameras(),"microphone":list(audio_devices("microphone")),
            "sortie":list(audio_devices("sortie"))}


def selection():
    return {k:CFG[section].get(field,AUTO) for k,section,field in
            (("camera","camera","nom"),("microphone","voix","microphone"),("sortie","voix","sortie"))}
