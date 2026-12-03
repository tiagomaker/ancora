"""API keys: generation, hashing and scopes."""

from __future__ import annotations

import hashlib
import hmac
import secrets

KEY_PREFIX = "anc_"

SCOPES = {
    "admin": "Everything, including managing API keys and webhooks",
    "collections:write": "Create, update and delete collections",
    "documents:write": "Upload and delete documents",
    "read": "List collections, documents and conversations",
    "chat": "Ask questions and search",
}


def generate_key() -> tuple[str, str, str]:
    """Returns (plaintext key, display prefix, sha256 hash). Only the hash is stored."""
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    return key, key[:12], hash_key(key)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def sign_payload(secret: str, body: bytes, timestamp: str) -> str:
    """HMAC-SHA256 signature for outgoing webhooks: sha256=<hex> over "<timestamp>.<body>"."""
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()
