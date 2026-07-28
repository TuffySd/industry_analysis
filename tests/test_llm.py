import os
import unittest
from unittest.mock import patch

from industry_skill_distiller.config import LLMConfig
from industry_skill_distiller.llm.base import LLMRequest
from industry_skill_distiller.llm.openai_compatible import (
    OpenAICompatibleChatClient,
)


class CapturingClient(OpenAICompatibleChatClient):
    def __init__(self, config):
        super().__init__(config)
        self.payload = None

    def _post(self, payload):
        self.payload = payload
        return (
            {
                "id": "test-request",
                "model": self.model,
                "choices": [
                    {
                        "message": {"content": '{"value":"ok"}'},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {},
            },
            0,
            0.01,
        )


class OpenAICompatibleClientTests(unittest.TestCase):
    def config(self):
        return LLMConfig(
            provider="openai_compatible",
            base_url_env="TEST_LLM_BASE_URL",
            api_key_env="TEST_LLM_API_KEY",
            model_env="TEST_LLM_MODEL",
            allowed_base_url_hosts=("llm.example.internal",),
            timeout_seconds=10,
            max_retries=0,
            temperature=0.0,
            max_output_tokens=100,
        )

    def test_structured_schema_stays_in_leading_system_message(self):
        env = {
            "TEST_LLM_BASE_URL": "https://llm.example.internal/v1",
            "TEST_LLM_API_KEY": "test-only-key",
            "TEST_LLM_MODEL": "test-model",
        }
        with patch.dict(os.environ, env, clear=False):
            client = CapturingClient(self.config())
            response = client.generate_structured(
                LLMRequest(
                    operation="test",
                    messages=[
                        {"role": "system", "content": "Follow instructions."},
                        {"role": "user", "content": "Return a value."},
                    ],
                    response_schema={
                        "type": "object",
                        "required": ["value"],
                        "properties": {"value": {"type": "string"}},
                        "additionalProperties": False,
                    },
                )
            )

        self.assertEqual(response.parsed, {"value": "ok"})
        self.assertEqual(
            [item["role"] for item in client.payload["messages"]],
            ["system", "user"],
        )
        self.assertIn("JSON Schema", client.payload["messages"][0]["content"])


if __name__ == "__main__":
    unittest.main()
