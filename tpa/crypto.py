"""Signing and hashing helpers.

Every signature in the system is Ed25519 over the SHA-256 of a canonical JSON
encoding. Canonical = sorted keys, no whitespace, so the same data always gives
the same bytes (and therefore the same hash) on every body's machine.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def canonical(data: Any) -> bytes:
    """Deterministic JSON bytes: sorted keys, compact separators, UTF-8."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest(data: Any) -> str:
    """Hex SHA-256 of the canonical encoding."""
    return hashlib.sha256(canonical(data)).hexdigest()


@dataclass
class KeyPair:
    """An Ed25519 key pair owned by one party (an investor or a body).

    In production the private half lives in a hardware security module; here it
    lives in memory, which is fine for a synthetic-data prototype.
    """
    owner: str
    _private: Ed25519PrivateKey

    @classmethod
    def generate(cls, owner: str, secret: bytes | None = None) -> "KeyPair":
        """Random key, or - when `secret` is given - a key derived from (secret, owner),
        so a restarted server gets the same keys back. Anyone holding the secret can
        rebuild every key, so in production each body keeps its own key in an HSM."""
        if secret is None:
            return cls(owner=owner, _private=Ed25519PrivateKey.generate())
        seed = hashlib.sha256(b"tpa-key-v1|" + secret + b"|" + owner.encode()).digest()
        return cls(owner=owner, _private=Ed25519PrivateKey.from_private_bytes(seed))

    @property
    def public(self) -> Ed25519PublicKey:
        return self._private.public_key()

    def public_hex(self) -> str:
        return self.public.public_bytes(Encoding.Raw, PublicFormat.Raw).hex()

    def sign(self, data: Any) -> str:
        return self._private.sign(bytes.fromhex(digest(data))).hex()


def verify(public: Ed25519PublicKey, data: Any, signature_hex: str) -> bool:
    try:
        public.verify(bytes.fromhex(signature_hex), bytes.fromhex(digest(data)))
        return True
    except (InvalidSignature, ValueError):
        return False
