"""Inert, bounded text and re-encoded raster previews."""

import base64
import codecs
import io
import warnings
from typing import BinaryIO

from PIL import Image, UnidentifiedImageError

MAX_PIXELS = 4_000_000


def detect_media(prefix: bytes, hint: str | None) -> str:
    for signature, media in (
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"\xff\xd8\xff", "image/jpeg"),
        (b"GIF87a", "image/gif"),
        (b"GIF89a", "image/gif"),
        (b"%PDF-", "application/pdf"),
    ):
        if prefix.startswith(signature):
            return media
    if prefix[:4] == b"RIFF" and prefix[8:12] == b"WEBP":
        return "image/webp"
    lower = prefix.lstrip().lower()
    if lower.startswith((b"<svg", b"<?xml")):
        return "image/svg+xml"
    if lower.startswith((b"<!doctype html", b"<html", b"<script")):
        return "text/html"
    if hint and hint.split(";", 1)[0].lower() in (
        "text/html",
        "application/javascript",
        "text/javascript",
        "image/svg+xml",
        "application/xml",
    ):
        return hint.split(";", 1)[0].lower()
    try:
        codecs.getincrementaldecoder("utf-8")().decode(prefix, final=False)
        if b"\x00" not in prefix:
            return "text/plain"
    except UnicodeDecodeError:
        pass
    return "application/octet-stream"


def preview(stream: BinaryIO, media_type: str, size: int, cap: int, kind: str | None = None):
    result = {
        "kind": "metadata",
        "state": "unsupported",
        "media_type": media_type,
        "truncated": False,
        "encoding": None,
        "limits": {"bytes": cap, "pixels": MAX_PIXELS},
    }
    if media_type == "text/plain" and kind in (None, "text"):
        data = stream.read(cap + 1)
        truncated = len(data) > cap
        try:
            text = codecs.getincrementaldecoder("utf-8")().decode(data[:cap], final=not truncated)
        except UnicodeDecodeError:
            return result | {"state": "invalid_encoding", "encoding": "utf-8"}
        return result | {
            "kind": "text",
            "state": "ready",
            "truncated": truncated,
            "encoding": "utf-8",
            "text": text,
        }
    if media_type not in ("image/png", "image/jpeg", "image/gif", "image/webp"):
        return result
    if kind not in (None, "raster"):
        return result
    if size > cap:
        return result | {"state": "oversized"}
    data = stream.read(cap + 1)
    if len(data) > cap:
        return result | {"state": "oversized"}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as image:
                width, height = image.size
                if width * height > MAX_PIXELS:
                    return result | {"state": "oversized"}
                image.verify()
            with Image.open(io.BytesIO(data)) as image:
                converted = image.convert("RGBA")
                output = io.BytesIO()
                converted.save(output, format="PNG")
                content = output.getvalue()
        if len(content) > cap:
            return result | {"state": "oversized"}
        return result | {
            "kind": "raster",
            "state": "ready",
            "media_type": "image/png",
            "width": width,
            "height": height,
            "data_base64": base64.b64encode(content).decode("ascii"),
        }
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        return result | {"state": "invalid_content"}
