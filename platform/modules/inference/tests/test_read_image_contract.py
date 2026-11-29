import hashlib

import pytest
from pydantic import ValidationError

from modules.inference.adapters.base import ImageCall, ImageReply
from modules.inference.contract import (
    IMAGE_MIME_TYPES,
    MAX_IMAGE_BYTES,
    READ_IMAGE_LEVEL,
    CallUsage,
    ImageReading,
    ReadImageRequest,
)

PNG = b"\x89PNG\r\n\x1a\n"
JPEG = b"\xff\xd8\xff\xe0"
MARKER = b"SECRET-MARKER-7f3a9c"


def _req(**kw):
    base = {"task": "ocr.read_page", "image": PNG + b"body", "mime_type": "image/png", "languages": ("fra",)}
    return ReadImageRequest(**{**base, **kw})


def test_constants():
    assert READ_IMAGE_LEVEL == "public"
    assert MAX_IMAGE_BYTES == 8 * 1024 * 1024
    assert IMAGE_MIME_TYPES == ("image/png", "image/jpeg")


def test_empty_image_refused():
    with pytest.raises(ValidationError):
        _req(image=b"")


def test_size_limit_is_exact():
    _req(image=PNG + b"\0" * (MAX_IMAGE_BYTES - len(PNG)))
    with pytest.raises(ValidationError):
        _req(image=PNG + b"\0" * (MAX_IMAGE_BYTES - len(PNG) + 1))


def test_magic_bytes_must_match_mime_type():
    _req(image=JPEG + b"x", mime_type="image/jpeg")
    with pytest.raises(ValidationError):
        _req(image=PNG + b"x", mime_type="image/jpeg")
    with pytest.raises(ValidationError):
        _req(image=JPEG + b"x", mime_type="image/png")
    with pytest.raises(ValidationError):
        _req(image=b"not an image", mime_type="image/png")


def test_other_mime_type_refused():
    with pytest.raises(ValidationError):
        _req(mime_type="image/gif")


@pytest.mark.parametrize("languages", [(), ("fra", "ara", "eng", "deu", "spa"), ("fra", "fra"), ("ar",),
                                       ("FRA",), ("fra1",)])
def test_bad_languages_refused(languages):
    with pytest.raises(ValidationError):
        _req(languages=languages)


def test_good_languages_accepted():
    assert _req(languages=("fra", "ara", "eng", "deu")).languages == ("fra", "ara", "eng", "deu")


def test_undeclared_level_is_confidential_and_declared_is_kept():
    assert _req().data_level() == "confidential"
    assert _req(level="public").data_level() == "public"
    assert _req(level="internal").data_level() == "internal"


def test_limits_on_tokens_and_deadline():
    assert _req().max_tokens == 4096 and _req().deadline_s is None
    for kw in ({"max_tokens": 0}, {"max_tokens": 8193}, {"deadline_s": 0}, {"deadline_s": 601}):
        with pytest.raises(ValidationError):
            _req(**kw)
    _req(max_tokens=8192, deadline_s=600)


def test_names_no_model():
    assert "model" not in ReadImageRequest.model_fields and "provider" not in ReadImageRequest.model_fields


def test_image_sha256_is_computed_from_the_bytes():
    image = PNG + b"abc"
    assert _req(image=image).image_sha256() == hashlib.sha256(image).hexdigest()
    assert "image_sha256" not in ReadImageRequest.model_fields


def test_repr_and_validation_errors_hide_the_image():
    image = PNG + MARKER
    request = _req(image=image)
    shown = [repr(request), str(request)]
    call = ImageCall(model_name="m", image=image, image_sha256=request.image_sha256(), mime_type="image/png",
                     instruction="i", max_tokens=1, priority="background")
    shown += [repr(call), str(call), repr(ImageReply(text=MARKER.decode()))]
    with pytest.raises(ValidationError) as mismatch:
        _req(image=image, mime_type="image/jpeg")
    with pytest.raises(ValidationError) as too_big:
        _req(image=PNG + MARKER + b"\0" * MAX_IMAGE_BYTES)
    with pytest.raises(ValidationError) as bad_lang:
        _req(image=image, languages=())
    for exc in (mismatch, too_big, bad_lang):
        shown += [str(exc.value), repr(exc.value), str(exc.value.errors()), exc.value.json()]
    for text in shown:
        assert MARKER.decode() not in text
        assert MARKER.hex() not in text
    assert repr(call).count("sha256") == 1


def test_image_reading_hides_the_text():
    usage = CallUsage(provider="fake", model="m", latency_ms=0, trace_id="t")
    reading = ImageReading(task="ocr.read_page", text=MARKER.decode(), usage=usage)
    assert MARKER.decode() not in repr(reading) and MARKER.decode() not in str(reading)
    assert reading.text == MARKER.decode()


def test_adapter_call_and_reply_errors_hide_the_image():
    image = PNG + MARKER
    good = {"model_name": "m", "image": image, "image_sha256": "d", "mime_type": "image/png",
            "instruction": "i", "priority": "background"}
    with pytest.raises(ValidationError) as call_exc:
        ImageCall(**good, max_tokens="many")
    with pytest.raises(ValidationError) as missing_exc:
        ImageCall(**good)
    with pytest.raises(ValidationError) as reply_exc:
        ImageReply(text=MARKER.decode(), input_tokens=-1)
    for exc in (call_exc, missing_exc, reply_exc):
        for text in (str(exc.value), repr(exc.value), str(exc.value.errors()), exc.value.json()):
            assert MARKER.decode() not in text and "SECRET" not in text
            assert MARKER.hex() not in text
