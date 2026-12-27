"""Sign in with Google (OAuth 2.0 authorization code flow with PKCE)."""

import base64
import hashlib
import json
import time
from urllib.parse import urlencode

import httpx

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")


class GoogleError(Exception):
    """Google's answer could not be used."""


def authorization_url(client_id: str, redirect_uri: str, state: str, nonce: str, verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return AUTHORIZE_URL + "?" + urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email",
        "state": state,
        "nonce": nonce,
        "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    })


def fetch_identity(client_id: str, client_secret: str, redirect_uri: str,
                   code: str, verifier: str, nonce: str) -> dict:
    """Swap the code for an ID token and return {"sub", "email"}."""
    try:
        response = httpx.post(TOKEN_URL, timeout=15, data={
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
        })
        response.raise_for_status()
        token = response.json()["id_token"]
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise GoogleError("Token request failed.") from error
    return read_identity(token, client_id, nonce)


def read_identity(token: str, client_id: str, nonce: str) -> dict:
    """Check the claims of an ID token received directly from Google.

    The signature is not checked because the token comes straight from Google's
    token endpoint over HTTPS. Never pass in a token sent by a browser.
    """
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        valid = (
            claims["iss"] in ISSUERS
            and claims["aud"] == client_id
            and claims["exp"] > time.time()
            and claims["nonce"] == nonce
            and claims["email_verified"] is True
        )
        identity = {"sub": str(claims["sub"]), "email": claims["email"].lower()}
    except (IndexError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise GoogleError("Unreadable ID token.") from error
    if not valid:
        raise GoogleError("The ID token was rejected.")
    return identity
