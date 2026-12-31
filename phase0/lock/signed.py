"""Messages signed on the owner's server. The app holds only the public key, so it can check them but cannot make them."""
import base64
import json
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


def read(prefix: str, message: str, public_key_hex: str) -> dict:
    """Raises ValueError unless the message is complete and was signed with the matching key."""
    try:
        kind, body, signature = re.sub(r"\s", "", message).split(".")
        if kind != prefix:
            raise ValueError
        pad = lambda s: s + "=" * (-len(s) % 4)  # noqa: E731  the Worker leaves out base64 padding
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex)).verify(base64.urlsafe_b64decode(pad(signature)), body.encode())
        return json.loads(base64.urlsafe_b64decode(pad(body)))
    except (ValueError, InvalidSignature):
        raise ValueError("The signature is not valid.") from None
