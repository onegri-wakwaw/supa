from functools import lru_cache

import jwt
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from jwt import PyJWKClient
from jwt.exceptions import PyJWTError

from ..models import ExternalIdentity


@lru_cache(maxsize=4)
def _jwks_client(url: str) -> PyJWKClient:
    return PyJWKClient(url, cache_jwk_set=True, lifespan=300, timeout=5)


def verify_access_token(token: str) -> dict:
    issuer = getattr(settings, "SUPA_OIDC_ISSUER", "")
    audience = getattr(settings, "SUPA_OIDC_AUDIENCE", "")
    jwks_url = getattr(settings, "SUPA_OIDC_JWKS_URL", "")
    if not issuer or not audience or not jwks_url:
        raise ImproperlyConfigured("SUPA OIDC issuer, audience, and JWKS URL must be configured.")

    signing_key = _jwks_client(jwks_url).get_signing_key_from_jwt(token).key
    claims = jwt.decode(
        token,
        signing_key,
        algorithms=["RS256"],
        audience=audience,
        issuer=issuer,
        leeway=getattr(settings, "SUPA_OIDC_CLOCK_SKEW_SECONDS", 30),
        options={"require": ["iss", "sub", "aud", "exp", "iat"]},
    )
    if not isinstance(claims.get("sub"), str) or not claims["sub"].strip():
        raise jwt.InvalidTokenError("The subject claim is missing.")
    return claims


def authenticate_bearer_token(token: str):
    try:
        claims = verify_access_token(token)
    except ImproperlyConfigured as exc:
        raise AuthenticationFailed("Bearer authentication is not configured.") from exc
    except (PyJWTError, OSError, ValueError) as exc:
        raise AuthenticationFailed("The bearer token is invalid or expired.") from exc

    issuer = getattr(settings, "SUPA_OIDC_ISSUER", "")
    identity = (
        ExternalIdentity.objects.select_related("user")
        .filter(issuer=issuer, subject=claims["sub"])
        .first()
    )
    if identity is None:
        raise AuthenticationFailed(
            "This identity is not linked to a SUPA account. Contact the platform administrator."
        )
    if not identity.user.is_active:
        raise AuthenticationFailed("This SUPA account is inactive.")
    return identity.user, claims


class OIDCBearerAuthentication(BaseAuthentication):
    """Validate Authentik JWT access tokens and resolve an explicitly linked SUPA user."""

    def authenticate(self, request):
        # TenantContextMiddleware verifies bearer tokens before binding PostgreSQL RLS context.
        raw_request = getattr(request, "_request", request)
        cached = getattr(raw_request, "_supa_oidc_auth", None)
        if cached is not None:
            return cached

        parts = get_authorization_header(request).split()
        if not parts:
            return None
        if parts[0].lower() != b"bearer":
            return None
        if len(parts) != 2:
            raise AuthenticationFailed("Malformed bearer authorization header.")

        try:
            token = parts[1].decode("ascii")
        except UnicodeDecodeError as exc:
            raise AuthenticationFailed("Malformed bearer token.") from exc
        return authenticate_bearer_token(token)

    def authenticate_header(self, request):
        return "Bearer"
