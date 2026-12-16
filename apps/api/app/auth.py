"""Checks Supabase access tokens against the project's public signing keys."""

import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import jwt
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError

from app.domain.invitations import normalize_email
from app.errors import ApiError

log = logging.getLogger("spendpilot.auth")

# Public-key algorithms only. A shared-secret token could be forged by anyone holding the secret.
ALGORITHMS = ["ES256", "RS256"]


@dataclass(frozen=True)
class Identity:
    auth_id: UUID
    email: str
    name: str


def _refused() -> ApiError:
    return ApiError(401, "not_signed_in", "Your session has ended. Sign in again.")


class TokenVerifier:
    def __init__(self, issuer: str) -> None:
        self._issuer = issuer
        self._keys = PyJWKClient(f"{issuer}/.well-known/jwks.json", timeout=5)

    def verify(self, token: str) -> Identity:
        claims = self._claims(token)
        try:
            auth_id = UUID(claims["sub"])
        except (ValueError, TypeError, AttributeError):
            raise _refused() from None
        email = claims.get("email")
        if claims.get("role") != "authenticated" or claims.get("is_anonymous") or not email:
            raise _refused()
        email = normalize_email(str(email))
        metadata = claims.get("user_metadata")
        given = metadata.get("name") if isinstance(metadata, dict) else None
        name = given.strip()[:120] if isinstance(given, str) else ""
        return Identity(auth_id=auth_id, email=email, name=name or email.split("@")[0])

    def _claims(self, token: str) -> dict[str, Any]:
        try:
            algorithm = jwt.get_unverified_header(token).get("alg")
            if algorithm not in ALGORITHMS:
                log.warning(
                    "Refused a token signed with a shared secret or unknown algorithm. In "
                    "Supabase, open JWT signing keys and make the current key ES256."
                )
                raise _refused()
            key = self._keys.get_signing_key_from_jwt(token)
            claims: dict[str, Any] = jwt.decode(
                token,
                key.key,
                algorithms=ALGORITHMS,
                audience="authenticated",
                issuer=self._issuer,
                leeway=10,
                options={"require": ["exp", "iat", "sub", "aud", "iss"]},
            )
        except PyJWKClientConnectionError:
            log.error(
                "Could not fetch the signing keys. Check NEXT_PUBLIC_SUPABASE_URL and the network."
            )
            raise ApiError(
                503, "sign_in_unavailable", "We can't check your sign-in right now. Try again soon."
            ) from None
        except (jwt.PyJWTError, PyJWKClientError):
            raise _refused() from None
        return claims
