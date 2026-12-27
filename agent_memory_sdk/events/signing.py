"""Ed25519 keys that sign the journal's hash chain."""

import base64
import hashlib
import json
import os
from pathlib import Path

try:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, utils
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PrivateKey,
        Ed25519PublicKey,
    )
except ImportError as error:
    raise ImportError(
        "Signing needs the cryptography package. Install it with: "
        "pip install 'agentic-memory-os[audit]'"
    ) from error


def _thumbprint(**jwk) -> str:
    """The RFC 7638 name of a public key."""
    text = json.dumps(jwk, sort_keys=True, separators=(",", ":"))
    return _base64url(hashlib.sha256(text.encode()).digest())


def _base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


class VerifyKey:
    """The public half of a signing key. Give this to whoever checks the records."""

    algorithm = "Ed25519"

    def __init__(self, key: Ed25519PublicKey):
        self._key = key
        raw = key.public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        self.key_id = hashlib.sha256(raw).hexdigest()[:32]
        self.thumbprint = _thumbprint(crv="Ed25519", kty="OKP", x=_base64url(raw))

    @classmethod
    def load(cls, path) -> "VerifyKey":
        key = serialization.load_pem_public_key(Path(path).read_bytes())
        if not isinstance(key, Ed25519PublicKey):
            raise ValueError(f"{path} is not an Ed25519 public key")
        return cls(key)

    def save(self, path) -> None:
        Path(path).write_bytes(
            self._key.public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )

    def verify(self, message: bytes, signature: str) -> bool:
        try:
            return self.verify_bytes(message, bytes.fromhex(signature))
        except ValueError:
            return False

    def verify_bytes(self, message: bytes, signature: bytes) -> bool:
        try:
            self._key.verify(signature, message)
        except InvalidSignature:
            return False
        return True


class ES256Key:
    """An ECDSA P-256 public key, to check records written by other software."""

    algorithm = "ES256"

    def __init__(self, key: ec.EllipticCurvePublicKey):
        if not isinstance(key.curve, ec.SECP256R1):
            raise ValueError("the key is not on the P-256 curve")
        self._key = key
        numbers = key.public_numbers()
        x, y = (_base64url(n.to_bytes(32, "big")) for n in (numbers.x, numbers.y))
        self.thumbprint = _thumbprint(crv="P-256", kty="EC", x=x, y=y)

    def verify_bytes(self, digest: bytes, signature: bytes) -> bool:
        if len(signature) != 64:
            return False
        r, s = (
            int.from_bytes(part, "big") for part in (signature[:32], signature[32:])
        )
        try:
            self._key.verify(
                utils.encode_dss_signature(r, s),
                digest,
                ec.ECDSA(utils.Prehashed(hashes.SHA256())),
            )
        except InvalidSignature:
            return False
        return True


def load_verify_key(path):
    """Read an Ed25519 or P-256 public key."""
    key = serialization.load_pem_public_key(Path(path).read_bytes())
    if isinstance(key, ec.EllipticCurvePublicKey):
        return ES256Key(key)
    return VerifyKey.load(path)


class SigningKey:
    """Signs new journal entries. Keep it away from whoever can edit the database."""

    def __init__(self, key: Ed25519PrivateKey):
        self._key = key
        self.verify_key = VerifyKey(key.public_key())
        self.key_id = self.verify_key.key_id

    @classmethod
    def generate(cls) -> "SigningKey":
        return cls(Ed25519PrivateKey.generate())

    @classmethod
    def load(cls, path) -> "SigningKey":
        key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise ValueError(f"{path} is not an Ed25519 private key")
        return cls(key)

    def save(self, path) -> None:
        """Write the private key to a new file that only its owner can read."""
        body = self._key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        descriptor = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as file:
            file.write(body)

    def sign(self, message: bytes) -> str:
        return self._key.sign(message).hex()
