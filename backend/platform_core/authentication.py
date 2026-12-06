"""Compatibility imports; implementation lives in the identity domain."""
from .identity.authentication import (
    OIDCBearerAuthentication,
    authenticate_bearer_token,
    verify_access_token,
)

__all__ = ["OIDCBearerAuthentication", "authenticate_bearer_token", "verify_access_token"]
