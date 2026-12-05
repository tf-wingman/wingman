import base64
import io

from file_store.file_storage.preview import detect_media, preview
from PIL import Image


def test_text_is_bounded_and_unicode_boundary_is_preserved():
    data = "abcéXYZ".encode()
    result = preview(io.BytesIO(data), "text/plain", len(data), 4)
    assert result["text"] == "abc"
    assert result["truncated"]
    invalid = preview(io.BytesIO(b"abc\xff"), "text/plain", 4, 10)
    assert invalid["state"] == "invalid_encoding"


def test_active_content_stays_metadata_only():
    for value in (b"<script>alert(1)</script>", b"<svg onload='run()'>"):
        media = detect_media(value, None)
        assert media != "text/plain"
        assert preview(io.BytesIO(value), media, len(value), 1024)["kind"] == "metadata"


def test_raster_is_validated_and_reencoded_without_metadata():
    source = io.BytesIO()
    Image.new("RGB", (4, 3), "red").save(source, format="PNG")
    data = source.getvalue()
    result = preview(io.BytesIO(data), "image/png", len(data), 1024)
    assert result["state"] == "ready"
    with Image.open(io.BytesIO(base64.b64decode(result["data_base64"]))) as image:
        assert image.size == (4, 3)
        assert image.format == "PNG"
    assert preview(io.BytesIO(data), "image/png", len(data), 10)["state"] == "oversized"
    assert preview(io.BytesIO(b"bad"), "image/png", 3, 100)["state"] == "invalid_content"


def test_raster_dimensions_are_checked_before_decoding(monkeypatch):
    source = io.BytesIO()
    Image.new("RGB", (100, 100)).save(source, format="PNG")
    import file_store.file_storage.preview as module

    monkeypatch.setattr(module, "MAX_PIXELS", 10)
    data = source.getvalue()
    assert preview(io.BytesIO(data), "image/png", len(data), 10000)["state"] == "oversized"
