"""Amazon SNS mobile push behind a small interface so tests never call SNS."""

from __future__ import annotations

import re
from typing import Any, Protocol

from app.config.settings import Settings

_EXISTING_ENDPOINT = re.compile(r"Endpoint (arn:aws[a-z-]*:sns:[^ ]+) already exists")


class PushError(Exception):
    """A classified SNS failure. ``code`` is stable and safe to log."""

    def __init__(self, code: str, *, endpoint_gone: bool = False, retryable: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.endpoint_gone = endpoint_gone
        self.retryable = retryable


class EndpointExists(PushError):
    def __init__(self, arn: str) -> None:
        super().__init__("endpoint_exists")
        self.arn = arn


class PushGateway(Protocol):
    def create_platform_endpoint(self, application_arn: str, token: str) -> str: ...

    def get_endpoint_attributes(self, endpoint_arn: str) -> dict[str, str] | None: ...

    def set_endpoint_attributes(self, endpoint_arn: str, attributes: dict[str, str]) -> None: ...

    def delete_endpoint(self, endpoint_arn: str) -> None: ...

    def publish(self, endpoint_arn: str, message: str, attributes: dict[str, Any]) -> str: ...


def classify(error: Exception) -> PushError:
    response = getattr(error, "response", None) or {}
    code = str(response.get("Error", {}).get("Code", "")) or type(error).__name__
    message = str(response.get("Error", {}).get("Message", ""))
    if code == "InvalidParameter":
        match = _EXISTING_ENDPOINT.search(message)
        if match:
            return EndpointExists(match.group(1))
    if code in ("EndpointDisabled", "NotFound"):
        return PushError(f"sns_{code.lower()}", endpoint_gone=True)
    if code == "InvalidParameter" and "token" in message.lower():
        return PushError("sns_invalid_token", endpoint_gone=True)
    if code in ("Throttled", "Throttling", "InternalError", "KMSThrottling", "ServiceUnavailable"):
        return PushError(f"sns_{code.lower()}", retryable=True)
    if code in ("EndpointConnectionError", "ConnectTimeoutError", "ReadTimeoutError"):
        return PushError("sns_unreachable", retryable=True)
    return PushError(f"sns_{code.lower() or 'error'}")


class SnsPushGateway:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        if client is None:
            import boto3
            from botocore.config import Config

            client = boto3.client(
                "sns",
                region_name=settings.aws_primary_region,
                config=Config(
                    connect_timeout=5,
                    read_timeout=10,
                    retries={"total_max_attempts": 3, "mode": "standard"},
                ),
            )
        self._sns = client

    def _call(self, name: str, **kwargs: Any) -> Any:
        try:
            return getattr(self._sns, name)(**kwargs)
        except Exception as exc:
            raise classify(exc) from None

    def create_platform_endpoint(self, application_arn: str, token: str) -> str:
        result = self._call("create_platform_endpoint", PlatformApplicationArn=application_arn, Token=token)
        return str(result["EndpointArn"])

    def get_endpoint_attributes(self, endpoint_arn: str) -> dict[str, str] | None:
        try:
            result = self._call("get_endpoint_attributes", EndpointArn=endpoint_arn)
        except PushError as err:
            if err.code == "sns_notfound":
                return None
            raise
        return {str(k): str(v) for k, v in result.get("Attributes", {}).items()}

    def set_endpoint_attributes(self, endpoint_arn: str, attributes: dict[str, str]) -> None:
        self._call("set_endpoint_attributes", EndpointArn=endpoint_arn, Attributes=attributes)

    def delete_endpoint(self, endpoint_arn: str) -> None:
        self._call("delete_endpoint", EndpointArn=endpoint_arn)

    def publish(self, endpoint_arn: str, message: str, attributes: dict[str, Any]) -> str:
        result = self._call(
            "publish",
            TargetArn=endpoint_arn,
            Message=message,
            MessageStructure="json",
            MessageAttributes=attributes,
        )
        return str(result.get("MessageId", ""))
