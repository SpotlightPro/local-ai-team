import requests

from app.providers.base import ModelProvider


class OpenAICompatibleProvider(ModelProvider):
    """Provider for LM Studio and compatible APIs."""

    def __init__(
        self,
        base_url,
        model,
        api_key=None,
        timeout=300,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout

    def _headers(self):
        headers = {"Content-Type": "application/json"}

        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        return headers

    def generate(self, prompt, system_prompt="", attachments=None):
        """Generate a completion from an LM Studio compatible API.

        Parameters
        ----------
        prompt: str
            The user prompt text.
        system_prompt: str, optional
            Optional system message to prepend.
        attachments: list[dict] | None, optional
            A list of image attachment descriptors. Each descriptor is
            expected to be a dict containing at least a ``url`` key and
            optionally a ``mime_type`` key. The implementation will
            transform each attachment into the OpenAI ``image_url`` content
            format used by LM Studio.  If ``attachments`` is ``None`` or an
            empty list, the method behaves exactly like the original
            implementation.

        Returns
        -------
        str
            The completion content returned by the provider.
        """
        messages = []

        if system_prompt:
            messages.append({
                "role": "system",
                "content": system_prompt
            })

        # Base user message
        user_msg = {
            "role": "user",
            "content": []
        }

        # If there are attachments, we need to embed them using the
        # OpenAI image_url format.  The LM Studio API accepts an array of
        # content items where each item can be a string or an image URL.
        # We keep the original prompt text as a string element.
        if attachments:
            for att in attachments:
                url = att.get("url")
                if not url:
                    continue
                user_msg["content"].append({
                    "type": "image_url",
                    "image_url": {"url": url}
                })
            # Append the text prompt after the image items as a typed text
            user_msg["content"].append({
                "type": "text",
                "text": prompt
            })
            # semantics: images first, then text.
        else:
            # No attachments – keep the simple string content.
            user_msg["content"] = prompt

        messages.append(user_msg)
        # If attachments are provided, use the /responses endpoint to send image inputs.
        if attachments:
            response = requests.post(
                f"{self.base_url}/responses",
                headers=self._headers(),
            json={
                "model": self.model,
                "input": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": prompt},
                            *[
                                {
                                    "type": "input_image",
                                    "image_url": att.get("url")
                                }
                                for att in attachments
                                if att.get("url")
                            ],
                        ],
                    }
                ],
            },
                timeout=self.timeout,
            )
            response.raise_for_status()
            data = response.json()
            # Prefer top‑level output_text if available.
            if "output_text" in data:
                return data["output_text"]
            # Fall back to inspecting the "output" list for a text entry.
            for item in data.get("output", []):
                for content in item.get("content", []):
                    if isinstance(content, dict) and content.get("type") == "output_text":
                        return content.get("text")
            raise RuntimeError("No text in /responses reply")
        # No attachments or after handling attachments: fall back to chat/completions.
        response = requests.post(
            f"{self.base_url}/chat/completions",
            headers=self._headers(),
            json={
                "model": self.model,
                "messages": messages,
                "stream": False
            },
            timeout=self.timeout
        )

        response.raise_for_status()

        return response.json()["choices"][0]["message"]["content"]

    def health_check(self):
        response = requests.get(
            f"{self.base_url}/models",
            headers=self._headers(),
            timeout=10
        )

        response.raise_for_status()

        models = [
            item["id"]
            for item in response.json().get("data", [])
        ]

        return self.model in models
