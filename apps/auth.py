"""Local lab accounts, password verification and expiring role claims."""

from datetime import datetime, timedelta, timezone
from enum import Enum
import os
from secrets import compare_digest

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
import jwt

ISSUER = "ev-edge-fog-lab"
AUDIENCE = "ev-lab-dashboard"
PASSWORDS = PasswordHasher()


class Role(str, Enum):
    VIEWER = "viewer"
    OPERATOR = "operator"
    ADMIN = "admin"


def signing_key():
    key = os.environ.get("DASHBOARD_JWT_SECRET", "")
    return key if len(key) >= 32 else None


def authenticate(username, password):
    key = signing_key()
    try:
        role = Role(username)
    except ValueError:
        return None
    stored = os.environ.get(f"DASHBOARD_{role.value.upper()}_PASSWORD_HASH", "")
    if not key or not stored:
        return None
    try:
        PASSWORDS.verify(stored, password)
    except (VerificationError, InvalidHashError):
        return None
    now = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "role": role.value,
        "iat": now,
        "exp": now + timedelta(hours=1),
        "iss": ISSUER,
        "aud": AUDIENCE,
    }
    return jwt.encode(payload, key, algorithm="HS256"), role


def credential_role(credential):
    demo = os.environ.get("DASHBOARD_TOKEN", "")
    if len(demo) >= 32 and compare_digest(credential.encode(), demo.encode()):
        return Role.VIEWER
    key = signing_key()
    if not key:
        return None
    try:
        claims = jwt.decode(credential, key, algorithms=["HS256"], issuer=ISSUER,
                            audience=AUDIENCE, options={"require": ["exp", "iat", "sub", "role"]})
        if claims["sub"] == claims["role"]:
            return Role(claims["role"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        pass
    return None


if __name__ == "__main__":
    from getpass import getpass
    print(PASSWORDS.hash(getpass("Local dashboard password: ")))
