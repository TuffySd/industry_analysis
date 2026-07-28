import json
import random
import re
import socket
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

from ..config import LLMConfig
from ..errors import LLMError, SchemaValidationError
from ..schema import validate
from .base import LLMRequest, LLMResponse


def _extract_json_object(text: str) -> Dict[str, Any]:
    candidate = text.strip()
    if candidate.startswith("```"):
        lines = candidate.splitlines()
        if len(lines) >= 3:
            candidate = "\n".join(lines[1:-1])
            if candidate.lstrip().startswith("json"):
                candidate = candidate.lstrip()[4:].lstrip()
    try:
        value = json.loads(candidate)
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        start = candidate.find("{")
        if start < 0:
            raise SchemaValidationError("LLM response does not contain a JSON object")
        try:
            value, _ = decoder.raw_decode(candidate[start:])
        except json.JSONDecodeError as exc:
            raise SchemaValidationError(
                f"LLM response contains invalid JSON: {exc}"
            ) from exc
    if not isinstance(value, dict):
        raise SchemaValidationError("LLM structured response must be a JSON object")
    return value


class OpenAICompatibleChatClient:
    """Dependency-free adapter for OpenAI-compatible chat completions."""

    def __init__(self, config: LLMConfig):
        self.config = config
        resolved = config.resolve_secret_values()
        self.base_url = resolved["base_url"].rstrip("/")
        self.api_key = resolved["api_key"]
        self.model = resolved["model"]

    @property
    def endpoint(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return self.base_url + "/chat/completions"

    def health_check(self) -> Dict[str, Any]:
        request = LLMRequest(
            operation="health_check",
            messages=[
                {
                    "role": "system",
                    "content": "Return only the word OK. Do not add punctuation.",
                },
                {"role": "user", "content": "health check"},
            ],
            temperature=0.0,
            max_output_tokens=8,
        )
        response = self.generate_text(request)
        if not response.text.strip():
            raise LLMError("LLM health check returned empty content")
        return {
            "status": "ok",
            "provider": "openai_compatible",
            "model": response.model,
            "request_id": response.request_id,
            "latency_seconds": response.latency_seconds,
        }

    def _post(self, payload: Dict[str, Any]) -> Tuple[Dict[str, Any], int, float]:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        last_error: Optional[Exception] = None
        start = time.monotonic()
        for attempt in range(self.config.max_retries + 1):
            request = urllib.request.Request(
                self.endpoint, data=encoded, headers=headers, method="POST"
            )
            try:
                with urllib.request.urlopen(
                    request, timeout=self.config.timeout_seconds
                ) as response:
                    body = response.read().decode("utf-8")
                    value = json.loads(body)
                    if not isinstance(value, dict):
                        raise LLMError("LLM service returned a non-object response")
                    return value, attempt, time.monotonic() - start
            except urllib.error.HTTPError as exc:
                last_error = exc
                retryable = exc.code == 429 or 500 <= exc.code < 600
                if not retryable or attempt >= self.config.max_retries:
                    detail = self._http_error_detail(exc)
                    raise LLMError(
                        f"LLM HTTP error {exc.code}; request was not completed"
                        + (f": {detail}" if detail else "")
                    ) from exc
            except (
                urllib.error.URLError,
                TimeoutError,
                socket.timeout,
                ConnectionError,
                json.JSONDecodeError,
            ) as exc:
                last_error = exc
                if attempt >= self.config.max_retries:
                    raise LLMError(
                        f"LLM transport or response error: {type(exc).__name__}"
                    ) from exc
            delay = min(8.0, 0.5 * (2**attempt)) + random.uniform(0.0, 0.2)
            time.sleep(delay)
        raise LLMError(f"LLM request failed: {type(last_error).__name__}")

    def _http_error_detail(self, exc: urllib.error.HTTPError) -> str:
        try:
            raw = exc.read(65536).decode("utf-8", errors="replace")
        except Exception:
            return ""
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            value = None
        if isinstance(value, dict):
            error = value.get("error")
            if isinstance(error, dict):
                parts = [
                    str(error[key])
                    for key in ("type", "code", "message")
                    if error.get(key) is not None
                ]
                detail = " | ".join(parts)
            else:
                detail = str(value.get("message") or value.get("detail") or "")
        else:
            detail = raw
        if self.api_key:
            detail = detail.replace(self.api_key, "<redacted>")
        detail = re.sub(
            r"(?i)\b(bearer|api[_-]?key|authorization)\b\s*[:=]?\s*\S+",
            r"\1 <redacted>",
            detail,
        )
        detail = " ".join(detail.split())
        return detail[:800]

    def generate_text(self, request: LLMRequest) -> LLMResponse:
        payload = {
            "model": self.model,
            "messages": request.messages,
            "temperature": (
                self.config.temperature
                if request.temperature is None
                else request.temperature
            ),
            "max_tokens": (
                self.config.max_output_tokens
                if request.max_output_tokens is None
                else request.max_output_tokens
            ),
        }
        data, retries, latency = self._post(payload)
        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise LLMError("LLM response has no choices")
        choice = choices[0]
        message = choice.get("message") or {}
        text = message.get("content")
        if not isinstance(text, str) or not text.strip():
            raise LLMError("LLM response has empty message content")
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        return LLMResponse(
            text=text,
            parsed=None,
            model=str(data.get("model") or self.model),
            request_id=(
                str(data["id"]) if data.get("id") is not None else None
            ),
            finish_reason=(
                str(choice["finish_reason"])
                if choice.get("finish_reason") is not None
                else None
            ),
            usage=usage,
            latency_seconds=latency,
            retries=retries,
        )

    def generate_structured(self, request: LLMRequest) -> LLMResponse:
        if request.response_schema is None:
            raise LLMError("Structured request requires response_schema")
        schema_text = json.dumps(
            request.response_schema, ensure_ascii=False, separators=(",", ":")
        )
        schema_instruction = (
            "Return exactly one JSON object and no markdown. "
            "The object must conform to this JSON Schema: " + schema_text
        )
        messages = [dict(message) for message in request.messages]
        if messages and messages[0].get("role") == "system":
            messages[0]["content"] = (
                messages[0].get("content", "")
                + "\n\n"
                + schema_instruction
            )
        else:
            messages.insert(
                0, {"role": "system", "content": schema_instruction}
            )
        raw = self.generate_text(
            LLMRequest(
                operation=request.operation,
                messages=messages,
                response_schema=request.response_schema,
                context=request.context,
                temperature=request.temperature,
                max_output_tokens=request.max_output_tokens,
                idempotency_key=request.idempotency_key,
            )
        )
        try:
            parsed = _extract_json_object(raw.text)
            validate(parsed, request.response_schema)
            raw.parsed = parsed
            return raw
        except SchemaValidationError as first_error:
            repair = self.generate_text(
                LLMRequest(
                    operation=request.operation + "_repair",
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "Repair the supplied response. Return exactly one JSON "
                                "object and no markdown. Do not add facts that are absent "
                                "from the original response."
                            ),
                        },
                        {
                            "role": "user",
                            "content": (
                                "Validation error: "
                                + str(first_error)
                                + "\nJSON Schema: "
                                + schema_text
                                + "\nOriginal response:\n"
                                + raw.text
                            ),
                        },
                    ],
                    temperature=0.0,
                    max_output_tokens=request.max_output_tokens,
                    idempotency_key=(
                        request.idempotency_key + ":repair"
                        if request.idempotency_key
                        else None
                    ),
                )
            )
            parsed = _extract_json_object(repair.text)
            validate(parsed, request.response_schema)
            repair.parsed = parsed
            repair.usage = {
                "initial": raw.usage,
                "repair": repair.usage,
                "repair_attempted": True,
            }
            return repair
