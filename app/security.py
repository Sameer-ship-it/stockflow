"""Application bearer-token authentication for the temporary AWS API."""

import hmac

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings
from app.core.secrets import get_secret_string

_bearer = HTTPBearer(auto_error=False)


def require_api_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> None:
    """Require the configured API token in deployed environments.

    Local development remains unauthenticated. AWS and explicitly protected
    environments fail closed when the token ARN is absent.
    """

    settings = get_settings()
    auth_required = settings.api_auth_required or settings.environment.casefold() == "aws"
    if not auth_required:
        return
    if not settings.api_token_secret_arn:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API authentication is not configured",
        )
    expected = get_secret_string(settings.api_token_secret_arn)
    supplied = credentials.credentials if credentials else ""
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
