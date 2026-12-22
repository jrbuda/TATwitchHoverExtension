"""What the relay takes from the hub: its public keys and its channel list.

Claim tokens are verified here, offline, as the LCA integration contract says (section 3.5).
The hub is never asked about a single request.
"""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.request

import jwt
from jwt.algorithms import OKPAlgorithm

AUDIENCE = "overlay"
PUBLISH_SCOPE = "overlay:publish"

JWKS_TTL = 300.0      # contract 3.1: cache 5 minutes ...
JWKS_MIN_GAP = 10.0   # ... and never fetch more than once per 10 s
CLOCK_SKEW = 30

CHANNELS_EVERY = 300.0
CHANNELS_RETRY = 10.0  # until the first good answer: without a list nothing can be published


def fetch_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _warn(message: str) -> None:
    sys.stderr.write(f"  ! {message}\n")


class Refused(Exception):
    """An error answer in the contract's shape. `claims` is set once the token proved genuine."""

    def __init__(self, status: int, code: str, detail: str,
                 claims: dict | None = None, headers: dict | None = None) -> None:
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.claims = claims or {}
        self.headers = headers or {}


class HubKeys:
    """The hub's public keys by `kid`. The last good set survives a failed fetch."""

    def __init__(self, url: str, fetch=fetch_json, clock=time.monotonic) -> None:
        self._url = url
        self._fetch = fetch
        self._clock = clock
        self._lock = threading.Lock()
        self._keys: dict[str, object] = {}
        self._fetched_at: float | None = None
        self._tried_at: float | None = None

    def key_for(self, kid: str) -> object | None:
        with self._lock:
            now = self._clock()
            stale = self._fetched_at is None or now - self._fetched_at >= JWKS_TTL
            may_try = self._tried_at is None or now - self._tried_at >= JWKS_MIN_GAP
            if (stale or kid not in self._keys) and may_try:
                self._refetch(now)
            return self._keys.get(kid)

    def _refetch(self, now: float) -> None:
        self._tried_at = now
        try:
            keys = {}
            for jwk in self._fetch(self._url).get("keys", []):
                if jwk.get("kty") == "OKP" and jwk.get("crv") == "Ed25519" and jwk.get("kid"):
                    keys[str(jwk["kid"])] = OKPAlgorithm.from_jwk(json.dumps(jwk))
        except Exception as exc:  # noqa: BLE001 - keep the keys we have
            _warn(f"hub keys could not be read: {type(exc).__name__}")
            return
        self._keys, self._fetched_at = keys, now


class HubAuth:
    def __init__(self, keys: HubKeys, issuer: str) -> None:
        self._keys = keys
        self._issuer = issuer

    def verify_claim(self, header: str | None, channel: str) -> dict:
        """The claims of a token that may publish to `channel`, or raises Refused."""
        kind, _, token = (header or "").strip().partition(" ")
        token = token.strip()
        if kind.lower() != "bearer" or not token:
            raise Refused(401, "token_missing", "This needs a bearer token.")
        claims = self._decode(token)

        def refuse(status: int, code: str, detail: str) -> Refused:
            return Refused(status, code, detail, claims)

        if claims.get("typ") != "claim":
            raise refuse(403, "claim_required", "Publishing needs a claim token.")
        # Lists only: `in` on a string would also match part of a name.
        resources, scopes = (
            value if isinstance(value, list) else []
            for value in (claims.get("resources"), claims.get("scopes"))
        )
        if claims.get("channel") != channel:
            raise refuse(403, "not_permitted", "This claim is for another channel.")
        if f"overlay:{channel}" not in resources:
            raise refuse(409, "not_claimed", f"The claim does not hold overlay:{channel}.")
        if PUBLISH_SCOPE not in scopes:
            raise refuse(403, "not_permitted", f"This needs the {PUBLISH_SCOPE} scope.")
        return claims

    def _decode(self, token: str) -> dict:
        invalid = Refused(401, "token_invalid", "The token is not valid.")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError:
            raise invalid from None
        if header.get("alg") != "EdDSA" or not header.get("kid"):
            raise invalid
        key = self._keys.key_for(str(header["kid"]))
        if key is None:
            raise invalid
        try:
            claims = jwt.decode(
                token, key, algorithms=["EdDSA"], audience=AUDIENCE, issuer=self._issuer,
                leeway=CLOCK_SKEW, options={"require": ["exp", "nbf", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError:
            raise invalid from None
        # An access token lists several services; a claim token names exactly one.
        if claims.get("typ") == "claim" and claims["aud"] != AUDIENCE:
            raise invalid
        if claims.get("typ") not in ("access", "claim"):
            raise invalid
        return claims


class Channels:
    """The hub's channel list. The last good one is kept while the hub is unreachable."""

    def __init__(self, url: str, fetch=fetch_json) -> None:
        self._url = url
        self._fetch = fetch
        self._names: frozenset[str] = frozenset()

    def __contains__(self, name: str) -> bool:
        return name in self._names

    def refresh(self) -> bool:
        try:
            names = self._fetch(self._url)["channels"]
            if not isinstance(names, list) or not names or not all(
                isinstance(name, str) and name for name in names
            ):
                raise ValueError("not a channel list")
        except Exception as exc:  # noqa: BLE001 - keep the list we have
            _warn(f"hub channel list could not be read: {type(exc).__name__}")
            return False
        self._names = frozenset(names)
        return True

    def start(self) -> None:
        """Reads the list now, then keeps it fresh in the background."""
        self.refresh()
        threading.Thread(target=self._run, name="channels", daemon=True).start()

    def _run(self) -> None:
        while True:
            time.sleep(CHANNELS_EVERY if self._names else CHANNELS_RETRY)
            self.refresh()
