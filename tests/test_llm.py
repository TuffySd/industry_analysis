import os
import ssl
import unittest
from dataclasses import replace
from unittest.mock import patch

from industry_skill_distiller.config import LLMConfig
from industry_skill_distiller.llm.base import LLMRequest
from industry_skill_distiller.llm.openai_compatible import (
    OpenAICompatibleChatClient,
    _normalize_enum_arrays,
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


class SequenceClient(OpenAICompatibleChatClient):
    def __init__(self, config, contents):
        super().__init__(config)
        self.contents = list(contents)

    def _post(self, payload):
        content = self.contents.pop(0)
        return (
            {
                "id": "test-request",
                "model": self.model,
                "choices": [
                    {
                        "message": {"content": content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {},
            },
            0,
            0.01,
        )


class OpenAICompatibleClientTests(unittest.TestCase):
    def test_enum_array_normalization_drops_only_unsupported_extras(self):
        value = {"allowed": ["line", "bar", "table"]}
        schema = {
            "type": "object",
            "properties": {
                "allowed": {
                    "type": "array",
                    "minItems": 2,
                    "items": {"type": "string", "enum": ["line", "bar"]},
                }
            },
        }

        corrections = _normalize_enum_arrays(value, schema)

        self.assertEqual(value["allowed"], ["line", "bar"])
        self.assertEqual(len(corrections), 1)
        self.assertEqual(corrections[0]["dropped_values"], ["table"])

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

    def test_enum_array_normalization_also_applies_after_model_repair(self):
        env = {
            "TEST_LLM_BASE_URL": "https://llm.example.internal/v1",
            "TEST_LLM_API_KEY": "test-only-key",
            "TEST_LLM_MODEL": "test-model",
        }
        schema = {
            "type": "object",
            "required": ["name", "allowed"],
            "properties": {
                "name": {"type": "string", "minLength": 1},
                "allowed": {
                    "type": "array",
                    "minItems": 2,
                    "items": {"type": "string", "enum": ["line", "bar"]},
                },
            },
            "additionalProperties": False,
        }
        with patch.dict(os.environ, env, clear=False):
            client = SequenceClient(
                self.config(),
                [
                    '{"allowed":["line","bar"]}',
                    '{"name":"repaired","allowed":["line","bar","table"]}',
                ],
            )
            response = client.generate_structured(
                LLMRequest(
                    operation="test_repair",
                    messages=[{"role": "user", "content": "Return a value."}],
                    response_schema=schema,
                )
            )

        self.assertEqual(response.parsed["allowed"], ["line", "bar"])
        self.assertTrue(response.usage["repair_attempted"])
        self.assertTrue(
            response.usage["local_schema_normalization"][
                "applied_after_model_repair"
            ]
        )

    def test_preformatted_authorization_is_not_double_prefixed(self):
        env = {
            "TEST_LLM_BASE_URL": "https://llm.example.internal/v1",
            "TEST_LLM_API_KEY": "Bearer already-formatted-token",
            "TEST_LLM_MODEL": "test-model",
        }
        captured = {}

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"choices":[{"message":{"content":"OK"}}]}'

        def fake_urlopen(request, timeout):
            captured["authorization"] = request.get_header("Authorization")
            return FakeResponse()

        with patch.dict(os.environ, env, clear=False), patch(
            "urllib.request.urlopen", side_effect=fake_urlopen
        ):
            client = OpenAICompatibleChatClient(self.config())
            client._post({"model": "test", "messages": []})

        self.assertEqual(
            captured["authorization"], "Bearer already-formatted-token"
        )

    def test_ssl_transport_error_is_retried(self):
        env = {
            "TEST_LLM_BASE_URL": "https://llm.example.internal/v1",
            "TEST_LLM_API_KEY": "test-only-key",
            "TEST_LLM_MODEL": "test-model",
        }

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"choices":[{"message":{"content":"OK"}}]}'

        with patch.dict(os.environ, env, clear=False), patch(
            "urllib.request.urlopen",
            side_effect=[ssl.SSLError("bad record mac"), FakeResponse()],
        ) as urlopen, patch("time.sleep"):
            client = OpenAICompatibleChatClient(
                replace(self.config(), max_retries=1)
            )
            _, retries, _ = client._post(
                {"model": "test", "messages": []}
            )

        self.assertEqual(retries, 1)
        self.assertEqual(urlopen.call_count, 2)


if __name__ == "__main__":
    unittest.main()
