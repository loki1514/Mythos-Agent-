"""JWT authentication handler with proper base64 decoding.

CRITICAL: The SUPABASE_JWT_SECRET env var is base64-encoded.
You MUST decode it before passing to pyjwt.decode().

Correct:
    secret_bytes = base64.b64decode(jwt_secret_b64)
    payload = jwt.decode(token, secret_bytes, algorithms=["HS256"])

WRONG (will fail with signature verification error):
    payload = jwt.decode(token, jwt_secret_b64, algorithms=["HS256"])
"""

import base64
import logging
import time
from typing import Any, Dict, Optional

import jwt
from jwt.exceptions import (
    DecodeError,
    ExpiredSignatureError,
    InvalidAlgorithmError,
    InvalidSignatureError,
    InvalidTokenError,
)

logger = logging.getLogger(__name__)


class JWTAuthError(Exception):
    """Raised when JWT verification fails for any reason.

    Attributes:
        message: Human-readable error description
        code: Error category code ('expired', 'invalid_signature',
              'invalid_token', 'missing_claim')
    """

    def __init__(self, message: str, code: str = "invalid_token"):
        self.message = message
        self.code = code
        super().__init__(self.message)


class JWTHandler:
    """Handles Supabase JWT verification with correct base64 secret decoding.

    The Supabase JWT secret is provided as a base64-encoded string.
    This handler decodes it to raw bytes at initialization time and
    uses the bytes for all subsequent jwt.decode() calls.

    Expected token claims from Supabase Auth:
        - sub: UUID of the authenticated user
        - email: User's email address
        - app_metadata.org_id: Organization UUID (custom claim)
        - app_metadata.role: User role string (custom claim)
        - exp: Expiration timestamp
        - iat: Issued-at timestamp
    """

    def __init__(self, jwt_secret_b64: str) -> None:
        """Initialize handler with base64-encoded JWT secret.

        Args:
            jwt_secret_b64: The base64-encoded JWT secret string from Supabase.
                            Typically stored in SUPABASE_JWT_SECRET env var.

        Raises:
            ValueError: If the secret is not valid base64.
        """
        if not jwt_secret_b64 or not isinstance(jwt_secret_b64, str):
            raise ValueError(
                "jwt_secret_b64 must be a non-empty string. "
                "Ensure SUPABASE_JWT_SECRET is set."
            )

        try:
            # CRITICAL FIX: Decode base64 string to raw bytes.
            # pyjwt.decode() requires bytes for HMAC (HS256) verification.
            self._secret: bytes = base64.b64decode(jwt_secret_b64)
        except Exception as exc:
            raise ValueError(
                f"SUPABASE_JWT_SECRET is not valid base64: {exc}"
            ) from exc

        if len(self._secret) < 32:
            logger.warning(
                "JWT secret is only %d bytes. "
                "HS256 recommends at least 32 bytes for security.",
                len(self._secret),
            )

        logger.info("JWTHandler initialized (secret: %d bytes)", len(self._secret))

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def verify(self, token: str) -> Dict[str, Any]:
        """Verify a Supabase JWT and return user claims.

        Steps:
            1. Strip "Bearer " prefix if present.
            2. Decode and verify signature with base64-decoded secret bytes.
            3. Validate expiration and standard claims.
            4. Return a normalized dict of user claims.

        Args:
            token: The JWT string, optionally prefixed with "Bearer ".

        Returns:
            dict containing at minimum:
                - user_id (str): The 'sub' claim
                - email (str): The 'email' claim
                - org_id (str | None): Organization ID from app_metadata
                - role (str | None): User role from app_metadata
                - exp (int): Expiration timestamp
                - iat (int): Issued-at timestamp
                - raw (dict): The full unmodified JWT payload

        Raises:
            JWTAuthError: If the token is expired, has an invalid signature,
                          is malformed, or is missing required claims.
        """
        raw_token = self._strip_bearer(token)

        try:
            # Use the base64-decoded bytes secret, NOT the original string.
            payload = jwt.decode(
                raw_token,
                self._secret,
                algorithms=["HS256"],
                options={"verify_signature": True, "verify_exp": True},
            )
        except ExpiredSignatureError as exc:
            raise JWTAuthError("Token has expired", code="expired") from exc
        except InvalidSignatureError as exc:
            raise JWTAuthError(
                "Invalid token signature", code="invalid_signature"
            ) from exc
        except (DecodeError, InvalidTokenError, InvalidAlgorithmError) as exc:
            raise JWTAuthError(
                f"Invalid token format: {exc}", code="invalid_token"
            ) from exc

        # Normalize and validate required claims
        claims = self._normalize_claims(payload)
        self._validate_required_claims(claims)

        logger.debug("JWT verified for user %s", claims.get("user_id"))
        return claims

    def extract_user_id(self, token: str) -> str:
        """Extract the user ID (sub claim) from a token.

        Convenience method that verifies the token and returns only the user_id.

        Args:
            token: The JWT string (may include "Bearer " prefix).

        Returns:
            The user UUID string from the 'sub' claim.

        Raises:
            JWTAuthError: If the token is invalid or the sub claim is missing.
        """
        claims = self.verify(token)
        user_id = claims.get("user_id")
        if not user_id:
            raise JWTAuthError(
                "Token missing 'sub' (user_id) claim", code="missing_claim"
            )
        return user_id

    def extract_org_id(self, token: str) -> Optional[str]:
        """Extract the organization ID from a token's app_metadata.

        Args:
            token: The JWT string (may include "Bearer " prefix).

        Returns:
            The organization UUID string, or None if not present.

        Raises:
            JWTAuthError: If the token itself is invalid.
        """
        claims = self.verify(token)
        return claims.get("org_id")

    def decode_without_verification(self, token: str) -> Dict[str, Any]:
        """Decode a token WITHOUT verifying the signature.

        WARNING: This is intended for debugging/inspection only.
        Never use this for access-control decisions.

        Args:
            token: The JWT string (may include "Bearer " prefix).

        Returns:
            The raw JWT payload dict.
        """
        raw_token = self._strip_bearer(token)
        return jwt.decode(
            raw_token,
            options={"verify_signature": False, "verify_exp": False},
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _strip_bearer(token: str) -> str:
        """Remove 'Bearer ' prefix if present.

        Handles variations in spacing/casing commonly seen in the wild.
        """
        if not token:
            raise JWTAuthError("Token is empty", code="invalid_token")
        prefix = "bearer "
        if token.lower().startswith(prefix):
            return token[len(prefix):].strip()
        return token.strip()

    @staticmethod
    def _normalize_claims(payload: Dict[str, Any]) -> Dict[str, Any]:
        """Flatten Supabase JWT payload into a consistent shape.

        Supabase Auth nests custom claims under 'app_metadata' and
        'user_metadata'. This method hoists the commonly used ones
        to the top level for easier consumption.
        """
        app_metadata = payload.get("app_metadata", {})
        user_metadata = payload.get("user_metadata", {})

        return {
            "user_id": payload.get("sub"),
            "email": payload.get("email") or user_metadata.get("email"),
            "org_id": app_metadata.get("org_id") or user_metadata.get("org_id"),
            "role": app_metadata.get("role") or user_metadata.get("role"),
            "exp": payload.get("exp"),
            "iat": payload.get("iat"),
            "raw": payload,
        }

    @staticmethod
    def _validate_required_claims(claims: Dict[str, Any]) -> None:
        """Ensure the payload contains the minimum required claims."""
        if not claims.get("user_id"):
            raise JWTAuthError(
                "Token missing 'sub' claim", code="missing_claim"
            )
        if not claims.get("exp"):
            raise JWTAuthError(
                "Token missing 'exp' claim", code="missing_claim"
            )
