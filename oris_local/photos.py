"""Analyse locale des photos jointes à la conversation."""
import base64
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

from . import llm

MAX_BYTES = 12 * 1024 * 1024
MODEL = "qwen3-vl:2b"


def analyser(data, question):
    try:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG", "WEBP", "GIF", "BMP"]) as source:
            if source.width * source.height > 40_000_000:
                raise ValueError("Image trop grande (40 mégapixels maximum).")
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Image illisible. Utilise une photo JPEG, PNG, WebP, GIF ou BMP.") from exc
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    messages = [
        {"role":"system","content":"Réponds en français à la question sur cette image. Indique si un détail est illisible."},
        {"role":"user","content":question.strip() or "Décris cette image en français.",
         "images":[base64.b64encode(buffer.getvalue()).decode("ascii")]},
    ]
    response = llm.discuter(messages, modele=MODEL, max_tokens=1000, temperature=.2)
    answer = response["message"]["content"].strip()
    if not answer:
        raise llm.MoteurIndisponible("Le modèle visuel n’a produit aucune réponse.")
    return {"texte":answer,"moteur":MODEL,"intention":"image.analyse"}
