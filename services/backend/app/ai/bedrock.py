"""Amazon Bedrock Converse client (us-east-1) behind a small protocol so tests use a fake.

gpt-oss returns a ``reasoningContent`` block before the ``text`` block. Only
text blocks are read. Reasoning tokens are billed as output tokens and count
against ``maxTokens``, so a response that stops on ``max_tokens`` may carry
partial or no text; callers treat that as malformed output, not as an answer.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any, Protocol

from app.config.settings import Settings

log = logging.getLogger(__name__)

RETRYABLE_CODES = {
    "ThrottlingException",
    "ModelTimeoutException",
    "ServiceUnavailableException",
    "InternalServerException",
    "ModelNotReadyException",
    "TooManyRequestsException",
}
NON_RETRYABLE_CODES = {"ValidationException", "AccessDeniedException", "ResourceNotFoundException"}


class ModelError(Exception):
    def __init__(self, code: str, *, retryable: bool) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


@dataclass
class ModelResponse:
    text: str
    input_tokens: int
    output_tokens: int
    stop_reason: str | None
    model_id: str
    duration_ms: int
    reasoning_blocks: int = 0

    @property
    def hit_max_tokens(self) -> bool:
        return self.stop_reason == "max_tokens"


class ModelClient(Protocol):
    model_id: str

    async def converse(self, system: str, user: str, *, max_tokens: int) -> ModelResponse: ...


def parse_converse_response(response: dict[str, Any], model_id: str, duration_ms: int) -> ModelResponse:
    content = response.get("output", {}).get("message", {}).get("content", []) or []
    texts: list[str] = []
    reasoning = 0
    for block in content:
        if not isinstance(block, dict):
            continue
        if "reasoningContent" in block:
            reasoning += 1
            continue
        text = block.get("text")
        if isinstance(text, str):
            texts.append(text)
    usage = response.get("usage", {}) or {}
    return ModelResponse(
        text="".join(texts),
        input_tokens=int(usage.get("inputTokens", 0) or 0),
        output_tokens=int(usage.get("outputTokens", 0) or 0),
        stop_reason=response.get("stopReason"),
        model_id=model_id,
        duration_ms=duration_ms,
        reasoning_blocks=reasoning,
    )


def converse_request(model_id: str, system: str, user: str, max_tokens: int) -> dict[str, Any]:
    return {
        "modelId": model_id,
        "system": [{"text": system}],
        "messages": [{"role": "user", "content": [{"text": user}]}],
        "inferenceConfig": {"maxTokens": max_tokens, "temperature": 0},
        "additionalModelRequestFields": {"reasoning_effort": "low"},
    }


class BedrockModelClient:
    """One boto3 bedrock-runtime client, created once and reused, with adaptive retries."""

    def __init__(self, settings: Settings, client: Any = None) -> None:
        self.model_id = settings.bedrock_model_id
        self._semaphore = asyncio.Semaphore(settings.bedrock_concurrency)
        if client is None:
            import boto3
            from botocore.config import Config

            client = boto3.client(
                "bedrock-runtime",
                region_name=settings.bedrock_region,
                config=Config(
                    connect_timeout=settings.bedrock_connect_timeout_s,
                    read_timeout=settings.bedrock_read_timeout_s,
                    retries={"total_max_attempts": 5, "mode": "adaptive"},
                    max_pool_connections=max(10, settings.bedrock_concurrency * 2),
                ),
            )
        self._client = client

    def _call(self, request: dict[str, Any]) -> dict[str, Any]:
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            result: dict[str, Any] = self._client.converse(**request)
            return result
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", "ClientError"))
            raise ModelError(code, retryable=code in RETRYABLE_CODES) from exc
        except BotoCoreError as exc:
            # Connection and read timeouts after botocore's own retries.
            raise ModelError(type(exc).__name__, retryable=True) from exc

    async def converse(self, system: str, user: str, *, max_tokens: int) -> ModelResponse:
        request = converse_request(self.model_id, system, user, max_tokens)
        async with self._semaphore:
            started = time.monotonic()
            response = await asyncio.to_thread(self._call, request)
        duration = int((time.monotonic() - started) * 1000)
        return parse_converse_response(response, self.model_id, duration)
