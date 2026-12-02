"""Unit tests for the `/api/chat` endpoint.

The chat endpoint selects the ``ollama`` provider from the registry and
forwards the user prompt and optional system prompt to its ``generate``
method.  The endpoint also supports an optional list of attachments
that are passed through to the provider when supplied.

This test suite exercises the following scenarios:

* **Text‑only chat** – verifies that a simple request returns the
  provider's response and that ``generate`` is called without an
  ``attachments`` argument.
* **Chat with image attachments** – verifies that the attachment
  payload is forwarded to the provider.
* **Missing provider** – ensures a *503 Service Unavailable* is
  returned when the provider registry does not contain the required
  ``ollama`` provider.
* **Provider generation failure** – ensures a *500 Internal Server Error*
  is returned when the provider's ``generate`` method raises.

The tests use FastAPI dependency overrides to inject a mock
authenticated user and a mock provider registry, keeping the tests
completely isolated from the production database and external
services.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.api import app, authenticated_user
from app.api import _providers_dependency

MOCK_USER = {"user_id": "test-user", "username": "tester"}

def _create_client(mock_providers: dict) -> TestClient:
    """Return a :class:`TestClient` with overridden dependencies.

    ``authenticated_user`` is overridden to return a deterministic user
    dictionary, and ``get_providers`` is overridden to return the
    supplied ``mock_providers`` mapping.
    """
    app.dependency_overrides[authenticated_user] = lambda: MOCK_USER
    app.dependency_overrides[_providers_dependency] = lambda: mock_providers
    return TestClient(app)


@pytest.fixture(autouse=True)
def reset_overrides():
    """Clear any dependency overrides after each test.

    FastAPI stores overrides in a dictionary; resetting that dictionary
    ensures subsequent tests see the original application state.
    """

    yield
    app.dependency_overrides = {}


def test_text_only_chat_success():
    """Verify that a plain text request returns the provider response.
    """

    mock_provider = MagicMock()
    mock_provider.generate.return_value = "Hello, world!"
    # The test now verifies that the LM Studio provider is selected when
    # attachments are present.  The mock provider is registered under the
    # ``lm_studio`` key to match the new implementation.
    client = _create_client({"ollama": mock_provider})

    payload = {"message": "Hello"}
    response = client.post("/api/chat", json=payload)
    assert response.status_code == 200
    assert response.json() == {"assistant_response": "Hello, world!"}
    mock_provider.generate.assert_called_once_with(
        prompt="Hello", system_prompt=""
    )


def test_chat_with_attachments():
    """Verify that the provider receives the attachments list.
    """

    mock_provider = MagicMock()
    mock_provider.generate.return_value = "Image processed"
    client = _create_client({"lm_studio": mock_provider})

    payload = {
        "message": "Show me the picture",
        "attachments": [{"url": "http://example.com/img.png"}],
    }
    response = client.post("/api/chat", json=payload)
    assert response.status_code == 200
    assert response.json() == {"assistant_response": "Image processed"}
    mock_provider.generate.assert_called_once_with(
        prompt="Show me the picture",
        system_prompt="",
        attachments=[{"url": "http://example.com/img.png"}],
    )


def test_missing_provider_returns_503():
    """When the provider registry does not contain ``ollama``, a 503
    response is returned.
    """

    client = _create_client({})  # No providers available

    payload = {"message": "Hello"}
    response = client.post("/api/chat", json=payload)
    assert response.status_code == 503
    assert "Service Unavailable" in response.text


def test_provider_generation_failure_returns_500():
    """If the provider's ``generate`` method raises, the endpoint
    should respond with a 500 error.
    """

    mock_provider = MagicMock()
    mock_provider.generate.side_effect = Exception("generation error")
    client = _create_client({"ollama": mock_provider})
    payload = {"message": "Hello"}
    response = client.post("/api/chat", json=payload)
    assert response.status_code == 500
    assert "Chat generation failed" in response.text
