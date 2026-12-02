import base64

import pytest

from app.providers.openai_compatible import _to_data_uri


def test_local_image_converts_to_data_uri(tmp_path):
    image = tmp_path / "test.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")

    result = _to_data_uri(str(image))

    assert result.startswith("data:image/png;base64,")
    encoded = result.split(",", 1)[1]
    assert base64.b64decode(encoded) == image.read_bytes()


def test_existing_data_uri_is_preserved():
    uri = "data:image/png;base64,dGVzdA=="

    assert _to_data_uri(uri) == uri


def test_missing_file_is_returned_unchanged():
    path = "/nonexistent/test-image.png"

    assert _to_data_uri(path) == path


def test_oversized_local_image_is_rejected(tmp_path):
    image = tmp_path / "large.png"
    image.write_bytes(b"x" * (10 * 1024 * 1024 + 1))

    with pytest.raises(ValueError, match="10 MB"):
        _to_data_uri(str(image))


def test_invalid_url_scheme_is_not_downloaded():
    url = "ftp://example.com/image.png"

    assert _to_data_uri(url) == url