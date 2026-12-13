#!/usr/bin/env python3
"""Local-only admin access token for the admin API, signed by a key generated on this machine.

    cd services/backend
    uv run python ../../scripts/local/dev_admin_token.py          # prints a 12-hour token

The key lives in .local/dev-admin/ (gitignored) and its public JWKS in .local/dev-admin/public/,
which scripts/local/run_local.sh serves on localhost. The API accepts the token only when
started with COGNITO_JWKS_URL pointing there and the local pool and client IDs below.
Production refuses a non-HTTPS JWKS URL.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / ".local" / "dev-admin"
POOL_ID = "ap-south-1_LocalDev"
CLIENT_ID = "local-admin"
ISSUER = f"https://cognito-idp.ap-south-1.amazonaws.com/{POOL_ID}"
KID = "local-dev"


def load_key() -> Any:
    DIR.mkdir(parents=True, exist_ok=True)
    pem = DIR / "key.pem"
    if pem.exists():
        return serialization.load_pem_private_key(pem.read_bytes(), password=None)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    pem.chmod(0o600)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    (DIR / "public").mkdir(exist_ok=True)
    (DIR / "public" / "jwks.json").write_text(
        json.dumps({"keys": [{**public, "kid": KID, "use": "sig", "alg": "RS256"}]})
    )
    return key


def main() -> int:
    key = load_key()
    now = int(time.time())
    claims = {
        "sub": "local-owner",
        "username": "local-owner",
        "iss": ISSUER,
        "token_use": "access",
        "client_id": CLIENT_ID,
        "iat": now,
        "exp": now + 12 * 3600,
        "cognito:groups": ["admins"],
    }
    print(jwt.encode(claims, key, algorithm="RS256", headers={"kid": KID}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
