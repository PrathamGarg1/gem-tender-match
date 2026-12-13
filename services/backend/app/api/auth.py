"""Cognito access-token validation for the owner admin dashboard.

Rules: signature from the user-pool JWKS, exact issuer, unexpired, token_use=access,
client_id equal to the admin app client, and cognito:groups containing admins.
The ID-token `aud` rule is deliberately not used: access tokens carry client_id.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import jwt
from fastapi import Depends, Request

from app.api.errors import ApiException
from app.config.settings import Settings

log = logging.getLogger(__name__)

ADMIN_GROUP = "admins"


@dataclass(frozen=True)
class AdminPrincipal:
    username: str
    groups: list[str]


class AdminTokenVerifier:
    def __init__(self, settings: Settings, *, signing_key_resolver: Any = None) -> None:
        self.issuer = settings.cognito_issuer
        self.client_id = settings.cognito_app_client_id
        jwks_url = settings.cognito_jwks_url or (
            f"{self.issuer}/.well-known/jwks.json" if self.issuer else None
        )
        self._resolver = signing_key_resolver
        self._jwks = (
            jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=3600, timeout=10)
            if jwks_url and signing_key_resolver is None
            else None
        )

    @property
    def configured(self) -> bool:
        return bool(self.issuer and self.client_id and (self._jwks or self._resolver))

    def _key(self, token: str) -> Any:
        if self._resolver is not None:
            return self._resolver(token)
        assert self._jwks is not None
        return self._jwks.get_signing_key_from_jwt(token).key

    def verify(self, token: str) -> AdminPrincipal:
        if not self.configured:
            raise ApiException(503, "admin_auth_unconfigured", "Admin authentication is not configured.")
        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                self._key(token),
                algorithms=["RS256"],
                issuer=self.issuer,
                options={"require": ["exp", "iat", "iss", "token_use", "client_id"], "verify_aud": False},
                leeway=30,
            )
        except (jwt.PyJWTError, ValueError) as exc:
            raise ApiException(401, "invalid_token", "Sign in again.") from exc
        if claims.get("token_use") != "access":
            raise ApiException(401, "invalid_token", "An access token is required.")
        if claims.get("client_id") != self.client_id:
            raise ApiException(401, "invalid_token", "Token was issued to another client.")
        groups = claims.get("cognito:groups") or []
        if not isinstance(groups, list) or ADMIN_GROUP not in groups:
            raise ApiException(403, "forbidden", "Admin group membership is required.")
        username = str(claims.get("username") or claims.get("sub") or "")
        return AdminPrincipal(username=username, groups=[str(g) for g in groups])


def require_admin(request: Request) -> AdminPrincipal:
    from app.api.deps import get_container

    container = get_container(request)
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise ApiException(401, "missing_token", "Sign in to continue.")
    verifier = container.admin_auth
    if verifier is None:
        raise ApiException(503, "admin_auth_unconfigured", "Admin authentication is not configured.")
    return verifier.verify(token.strip())


AdminDep = Depends(require_admin)
