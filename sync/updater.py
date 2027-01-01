"""Program updates. The owner signs a small description of each release on their own computer; the server only passes it on; this PC checks the signature with the
licence public key it already trusts, downloads the installer from the address INSIDE the signed description, and checks its SHA-256 before anyone can run it."""
import hashlib
import ssl
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

import certifi

import config
from licensing import signed
from sync.http import Api


def _numbers(text: str) -> tuple:
    try:
        return tuple(int(x) for x in str(text).strip().split("."))
    except ValueError:
        return (0,)


def check(api: Api, public_key_hex: str, current: str = None) -> dict:
    """{'state': 'current'|'available'|'too_old', 'latest', 'minimum', 'message', 'release': dict or None}. An invalid signature is treated as no release at all."""
    current = current or config.APP_VERSION
    answer = api.request("GET", "/api/v1/version")
    latest, minimum, release = answer.get("latest", current), answer.get("minimum", current), None
    if answer.get("release"):
        try:
            release = signed.read("LBR1", answer["release"], public_key_hex)
            latest = release["version"]
        except (ValueError, KeyError):
            release = None                                   # not signed by the owner's key: never believed
    if _numbers(current) < _numbers(minimum):
        state, message = "too_old", f"This version ({current}) is too old and can no longer send changes. Install version {latest} now. Nothing is lost: your data stays on this computer."
    elif _numbers(current) < _numbers(latest):
        state, message = "available", f"Version {latest} is available (you have {current})."
    else:
        state, message = "current", f"You have the newest version ({current})."
    if state != "current" and not release:
        message += " Ask your supplier for the installer."
    return {"state": state, "latest": latest, "minimum": minimum, "message": message, "release": release}


def download(release: dict, folder, progress=None) -> Path:
    """Downloads the installer named in a VERIFIED release and checks its SHA-256. Returns the file's path; deletes it and raises if it does not match."""
    url = release["url"]
    if urlparse(url).scheme != "https":
        raise ValueError("The download address is not secure (https).")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    name = Path(urlparse(url).path).name or f"LabuuhCargo-{release['version']}-setup.exe"
    target = folder / name
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": config.USER_AGENT})
    with urllib.request.urlopen(request, timeout=60, context=ssl.create_default_context(cafile=certifi.where())) as reply, open(target, "wb") as out:
        total = int(reply.headers.get("Content-Length") or release.get("size") or 0)
        done = 0
        while chunk := reply.read(1 << 16):
            out.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if digest.hexdigest() != release["sha256"].lower():
        target.unlink(missing_ok=True)
        raise ValueError("The downloaded file does not match the signed description, so it was deleted. Do not install it. Try again, or ask your supplier.")
    return target
