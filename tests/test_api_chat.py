import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api import app
from app.api import app, _providers_dependency, authenticated_user


class ChatEndpointTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        # Simple user dict used for authenticated requests
        self.user = {"user_id": "test-user", "username": "tester"}
        self.headers = {"Authorization": "Bearer test-token"}
    def tearDown(self):
        app.dependency_overrides = {}

    def request(self, method, path, target, result):
        """Helper that patches ``target`` to return ``result`` and returns
        the response.
        """
        with patch("app.api.get_session", return_value=self.user), patch(
            target, return_value=result
        ) as mocked:
            response = getattr(self.client, method)(path, headers=self.headers)
            return response, mocked

    def test_chat_success(self):
        """POST /api/chat should return a 200 response with the assistant
        reply when the provider is configured and the user is authenticated.
        """
        # Mock provider to return a deterministic response
        mock_provider = unittest.mock.Mock()
        mock_provider.generate.return_value = "Hello, world!"
        # Patch get_providers to return a dict containing the mock provider
        # Use FastAPI dependency overrides instead of patching the function
        # directly.  This mirrors the approach used in ``tests/test_chat_endpoint``
        # and ensures the overridden provider map is respected.
        app.dependency_overrides[_providers_dependency] = lambda: {"ollama": mock_provider}
        app.dependency_overrides[authenticated_user] = lambda: self.user
        response = self.client.post(
            "/api/chat",
            json={"message": "Hi"},
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"assistant_response": "Hello, world!"})
        # Ensure the provider was called with the expected prompt
        # The provider should be called without an explicit ``attachments``
        # keyword when none are provided.
        mock_provider.generate.assert_called_once_with(
            prompt="Hi", system_prompt=""
        )

    def test_chat_unauthorized(self):
        """A request without a valid Authorization header should be
        rejected with a 401 status code.
        """
        response = self.client.post(
            "/api/chat", json={"message": "Hi"}, headers={}
        )
        self.assertEqual(response.status_code, 401)

    def test_chat_provider_missing(self):
        """If the provider registry does not contain the required provider
        the endpoint should respond with 503.
        """
        with patch("app.api.get_providers", return_value={}), patch(
            "app.api.get_session", return_value=self.user
        ):
            response = self.client.post(
                "/api/chat", json={"message": "Hi"}, headers=self.headers
            )
        self.assertEqual(response.status_code, 503)
