"""Verifies Supabase login tokens (JWTs) sent by the browser.

AUTH_MODE=supabase (default): needs SUPABASE_URL. Supports both Supabase signing setups:
  - new projects: asymmetric keys, checked against the project's public JWKS endpoint
  - legacy projects: HS256 with SUPABASE_JWT_SECRET
AUTH_MODE=dev: local development only. Any email logs in without a password. Never deploy this.
"""
import os, hashlib, jwt
from jwt import PyJWKClient

MODE = os.getenv("AUTH_MODE", "supabase").lower()
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
JWT_SECRET = os.getenv("SUPABASE_JWT_SECRET", "")
_jwks = PyJWKClient(f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json", cache_keys=True, lifespan=3600) if SUPABASE_URL else None

class AuthError(Exception): pass

def verify(token: str) -> dict:
    """Return {'id', 'email'} for a valid token, else raise AuthError."""
    if not token: raise AuthError("Not logged in")
    if MODE == "dev":
        if not token.startswith("dev:") or "@" not in token: raise AuthError("Bad dev token")
        email = token[4:].strip().lower()
        return {"id": "dev-" + hashlib.sha256(email.encode()).hexdigest()[:16], "email": email}
    try:
        alg = jwt.get_unverified_header(token).get("alg")
        if alg == "HS256":
            if not JWT_SECRET: raise AuthError("Server is missing SUPABASE_JWT_SECRET")
            key = JWT_SECRET
        else:
            if not _jwks: raise AuthError("Server is missing SUPABASE_URL")
            key = _jwks.get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=["HS256", "RS256", "ES256"], audience="authenticated",
                            options={"require": ["exp", "sub"]})
    except AuthError: raise
    except Exception as e:
        raise AuthError("Session expired or invalid, please log in again") from e
    if claims.get("role") != "authenticated": raise AuthError("Not logged in")
    meta = claims.get("user_metadata") or {}
    # Supabase marks whether the email was confirmed; admin rights need a confirmed email (see admin.py)
    return {"id": claims["sub"], "email": claims.get("email"), "email_verified": meta.get("email_verified")}
