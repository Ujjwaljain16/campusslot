"""Who is calling. Off by default, and then everybody may do everything.

With AUTH_ENABLED=true the sign-in happens in front of the application: the ingress asks an
OpenID Connect proxy (oauth2-proxy) about every request and passes on the verified email address in
the header below. The application only decides what that person may do. Nothing else may be able to
reach the backend, because the header is trusted: the ingress overwrites it, the nginx of the
frontend removes it, and the network policy closes the other ways in.
"""

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request

from .config import get_settings

IDENTITY_HEADER = "X-Auth-Request-Email"


@dataclass(frozen=True)
class User:
    email: str | None
    is_admin: bool


def current_user(request: Request) -> User:
    settings = get_settings()
    if not settings.auth_enabled:
        return User(email=None, is_admin=True)
    email = request.headers.get(IDENTITY_HEADER, "").strip().lower()
    if not email:
        raise HTTPException(status_code=401, detail="Sign in to use CampusSlot")
    return User(email=email, is_admin=email in settings.admin_emails)


def require_admin(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Only an administrator can change rooms")
    return user
