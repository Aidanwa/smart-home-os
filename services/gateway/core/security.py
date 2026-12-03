import os
import secrets
from datetime import datetime, timedelta, timezone
import jwt
from passlib.context import CryptContext

from shared.security import JWT_SECRET_KEY as SECRET_KEY  # raises at startup if unset
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 30  # 30 Days for low-friction home dashboards

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def hash_password(password: str) -> str:
    """Hash plain text passwords securely using bcrypt."""
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify an unhashed incoming password against its DB representation."""
    return pwd_context.verify(plain_password, hashed_password)

def create_access_token(user_id: str, session_version: int, minutes: int = ACCESS_TOKEN_EXPIRE_MINUTES,
                        src: str | None = None) -> str:
    """A signed login cookie. session_version: the user's users.session_version now (raising it later
    revokes this cookie). Each cookie has its own id (jti), so logging out can revoke just this one
    (api/auth.py). src: see token_source."""
    expire = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    to_encode = {"sub": user_id, "exp": expire, "sv": session_version, "jti": secrets.token_urlsafe(16)}
    if src:
        to_encode["src"] = src
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

def decode_claims(token: str) -> dict | None:
    """The claims of a validly signed, unexpired token, or None."""
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None

def token_source(token: str) -> str | None:
    """The signed `src` claim, or None for the browser's own login: "agent" in the cookies the agent
    makes, "token" in the one the agent proxy makes for an API token. For the history, and to *refuse*
    what only the browser may do (health data, its settings): it must never grant access."""
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM]).get("src")
    except jwt.PyJWTError:
        return None
    

    