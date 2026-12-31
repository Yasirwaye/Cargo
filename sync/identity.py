"""This PC's identity: its own signing key. The private key never leaves the PC and is stored wrapped by the key store (Windows DPAPI)."""
import hashlib
import base64
import time
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from database import keystore


class Identity:
    def __init__(self, private_key: Ed25519PrivateKey, device_id: str):
        self._key, self.device_id = private_key, device_id

    @classmethod
    def load_or_create(cls, folder, device_id: str) -> "Identity":
        path = Path(folder) / "device.key"
        if path.exists():
            raw = keystore.unprotect(path.read_bytes())
            return cls(Ed25519PrivateKey.from_private_bytes(raw), device_id)
        key = Ed25519PrivateKey.generate()
        raw = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(keystore.protect(raw))
        return cls(key, device_id)

    @property
    def public_hex(self) -> str:
        return self._key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()

    def headers(self, method: str, path_and_query: str, body: bytes, now: float = None) -> dict:
        """Signature over: method, path and query, time, hash of the body and the device id. Changing any of them breaks it."""
        stamp = int(now if now is not None else time.time())
        canonical = f"{method}\n{path_and_query}\n{stamp}\n{hashlib.sha256(body).hexdigest()}\n{self.device_id}"
        signature = base64.urlsafe_b64encode(self._key.sign(canonical.encode())).decode().rstrip("=")
        return {"X-Device-Id": self.device_id, "X-Timestamp": str(stamp), "X-Signature": signature}
