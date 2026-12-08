"""Photographic asset providers behind one validated response contract."""

from base64 import b64decode
from io import BytesIO
import os
from typing import Callable

from PIL import Image
import requests

MAX_IMAGE_BYTES = 6_000_000
ImageProvider = Callable[[str, str], tuple[bytes, str]]


def validate_asset(data: bytes, mime: str) -> tuple[bytes, str]:
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Image is empty or exceeds the upload limit")
    with Image.open(BytesIO(data)) as image:
        expected = {"JPEG": "image/jpeg", "PNG": "image/png"}.get(image.format)
        if expected != mime or min(image.size) < 256 or image.width * image.height > 16_000_000:
            raise ValueError("Image format or dimensions are not supported")
        image.verify()
    return data, mime


def generate_gpt_image(prompt: str, aspect_ratio: str) -> tuple[bytes, str]:
    response = requests.post(
        "https://api.openai.com/v1/images/generations",
        headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]},
        json={
            "model": os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-1.5"),
            "prompt": prompt, "size": "1536x1024" if aspect_ratio == "3:2" else "1024x1024",
            "quality": "medium", "output_format": "jpeg", "n": 1,
        },
        timeout=(5, 55), allow_redirects=False,
    )
    response.raise_for_status()
    return validate_asset(b64decode(response.json()["data"][0]["b64_json"], validate=True), "image/jpeg")


def generate_asset(prompt: str, aspect_ratio: str, gemini: ImageProvider | None) -> tuple[bytes, str]:
    if os.getenv("OPENAI_API_KEY"):
        try:
            return generate_gpt_image(prompt, aspect_ratio)
        except (requests.RequestException, ValueError, OSError, KeyError, IndexError, TypeError):
            if gemini is None:
                raise
    if gemini is None:
        raise ValueError("No photographic image provider is configured")
    return gemini(prompt, aspect_ratio)
