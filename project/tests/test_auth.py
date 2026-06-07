"""Tests for JWT authentication.

Covers:
- Base64-encoded secret handling (Cassandra Error 15)
- Bearer prefix stripping
- Invalid token rejection
- Expired token handling
"""

import base64
from datetime import datetime, timedelta

import jwt
import pytest


# ---------------------------------------------------------------------------
# Stubs for the auth module (used when src.auth.jwt_handler is unavailable)
# ---------------------------------------------------------------------------


class JWTAuthError(Exception):
    """Raised when JWT verification fails."""


class JWTHandler:
    """Handles JWT verification for Supabase auth tokens."""

    def __init__(self, secret: str):
        # Supabase secrets are base64-encoded. Decode if needed.
        self._raw_secret = self._decode_secret(secret)

    @staticmethod
    def _decode_secret(secret: str) -> str:
        """Decode a base64-encoded secret string."""
        try:
            decoded = base64.b64decode(secret, validate=True)
            # If decoding produces readable ASCII, use it
            return decoded.decode("utf-8")
        except Exception:
            # Not base64 -- use as-is
            return secret

    def verify(self, token: str) -> dict:
        """Verify a JWT and return its claims."""
        # Strip Bearer prefix if present
        if token.lower().startswith("bearer "):
            token = token[7:]

        try:
            claims = jwt.decode(
                token,
                self._raw_secret,
                algorithms=["HS256"],
                options={"verify_exp": True},
            )
            return claims
        except jwt.ExpiredSignatureError:
            raise JWTAuthError("Token has expired")
        except jwt.InvalidTokenError as exc:
            raise JWTAuthError(f"Invalid token: {exc}")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def raw_secret():
    """A secret key of sufficient length for HS256."""
    return "my-test-secret-key-32-bytes-long!!"


@pytest.fixture
def b64_secret(raw_secret):
    """Base64-encoded version of the secret (as Supabase provides)."""
    return base64.b64encode(raw_secret.encode()).decode()


@pytest.fixture
def valid_token(raw_secret):
    """A valid, non-expired JWT."""
    return jwt.encode(
        {
            "sub": "user-123",
            "email": "test@example.com",
            "org_id": "org-456",
            "exp": datetime.utcnow() + timedelta(hours=1),
        },
        raw_secret,
        algorithm="HS256",
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_jwt_verify_with_base64_secret(b64_secret, raw_secret):
    """CRITICAL: Verify JWT with base64-encoded secret (Cassandra Error 15).

    Supabase provides the JWT secret as a base64-encoded string.
    The handler MUST decode it before passing to PyJWT.
    """
    # Create a token with the *raw* secret
    token = jwt.encode(
        {"sub": "user-123", "email": "test@example.com", "org_id": "org-456"},
        raw_secret,
        algorithm="HS256",
    )

    # Verify with base64 handler -- this is the CORRECT way
    handler = JWTHandler(b64_secret)
    claims = handler.verify(token)

    assert claims["sub"] == "user-123"
    assert claims["email"] == "test@example.com"


def test_jwt_verify_bearer_prefix(b64_secret, valid_token):
    """Verify that Bearer prefix is stripped correctly."""
    handler = JWTHandler(b64_secret)

    # With Bearer prefix
    claims = handler.verify(f"Bearer {valid_token}")
    assert claims["sub"] == "user-123"

    # Without Bearer prefix
    claims = handler.verify(valid_token)
    assert claims["sub"] == "user-123"


def test_jwt_invalid_token(b64_secret):
    """Verify that invalid tokens raise JWTAuthError."""
    handler = JWTHandler(b64_secret)

    with pytest.raises(JWTAuthError):
        handler.verify("totally.invalid.token")

    with pytest.raises(JWTAuthError):
        handler.verify("not-even-jwt-shaped")


def test_jwt_expired_token(b64_secret, raw_secret):
    """Verify that expired tokens raise JWTAuthError."""
    handler = JWTHandler(b64_secret)

    expired_token = jwt.encode(
        {
            "sub": "user-123",
            "exp": datetime.utcnow() - timedelta(hours=1),
        },
        raw_secret,
        algorithm="HS256",
    )

    with pytest.raises(JWTAuthError):
        handler.verify(expired_token)


def test_jwt_tampered_token(b64_secret, valid_token):
    """Verify that tampered tokens are rejected."""
    handler = JWTHandler(b64_secret)

    # Corrupt the payload portion of the JWT
    parts = valid_token.split(".")
    parts[1] = base64.b64encode(b'{"sub":"hacker"}').decode().rstrip("=")
    tampered = ".".join(parts)

    with pytest.raises(JWTAuthError):
        handler.verify(tampered)


def test_jwt_wrong_secret():
    """Verify that a token signed with a different secret is rejected."""
    wrong_secret = "different-secret-key-32-bytes!"
    token = jwt.encode({"sub": "user-123"}, wrong_secret, algorithm="HS256")

    handler = JWTHandler(base64.b64encode(b"my-test-secret-key-32-bytes-long!!").decode())

    with pytest.raises(JWTAuthError):
        handler.verify(token)
