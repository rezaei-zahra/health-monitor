"""Create, store and check API keys. No Flask here, so it is easy to test."""

import hashlib
import hmac
import re
import secrets

from app.models.api_key import ApiKey

KEY_PREFIX = "hm_"
NAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")
DIGEST_PATTERN = re.compile(r"[0-9a-f]{64}")
MAX_TOKEN_LENGTH = 200


def generate_key() -> str:
    """A new key: 32 random bytes, so there is nothing to guess."""
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def parse_keys(text: str) -> tuple[ApiKey, ...]:
    """Read "alice:<digest>,ci-bot:<digest>" (the API_KEYS variable).

    Error messages say which entry is wrong but never repeat it: a mistake here could mean
    that somebody pasted a real key.
    """
    keys: list[ApiKey] = []
    entries = [entry.strip() for entry in text.split(",") if entry.strip()]
    for number, entry in enumerate(entries, start=1):
        name, separator, digest = entry.partition(":")
        digest = digest.lower()
        if (
            not separator
            or not NAME_PATTERN.fullmatch(name)
            or not DIGEST_PATTERN.fullmatch(digest)
        ):
            raise ValueError(
                f"API_KEYS entry {number} must look like name:digest, where the name is "
                "lower-case letters, digits, - or _ (up to 32 characters) and the digest is the "
                "SHA-256 of the key in 64 hex characters (did you paste the key itself?)"
            )
        if any(key.name == name for key in keys):
            raise ValueError(f"API_KEYS has the name {name!r} twice")
        keys.append(ApiKey(name, digest))
    return tuple(keys)


class KeyRing:
    def __init__(self, keys: tuple[ApiKey, ...]) -> None:
        self._keys = keys

    def authenticate(self, token: str | None) -> ApiKey | None:
        """The client that owns `token`, or None."""
        if token is None:
            return None
        digest = hash_key(token)
        found = None
        for key in self._keys:
            # compare_digest takes the same time wherever the texts differ, and we do not stop
            # at the first match: the time we take must not tell which key was right.
            if hmac.compare_digest(digest, key.digest):
                found = key
        return found


def bearer_token(header: str | None) -> str | None:
    """The token in "Authorization: Bearer <token>", or None for anything else."""
    if not header:
        return None
    parts = header.split()
    if len(parts) != 2 or parts[0].lower() != "bearer" or len(parts[1]) > MAX_TOKEN_LENGTH:
        return None
    return parts[1]
