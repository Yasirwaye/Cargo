"""Talking to the cloud. Every request is signed with this PC's key. Outside this computer it must be HTTPS."""
import json
import ssl
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

import certifi

import config


class Offline(Exception):
    """The server cannot be reached or is not answering properly. Try again later; nothing is lost."""


class Locked(Exception):
    """The licence is expired or locked. Changes stay on this computer."""


class ClockWrong(Exception):
    """This computer's date or time is more than five minutes off."""


class Refused(Exception):
    def __init__(self, status: int, body: dict):
        super().__init__(f"{status}: {body.get('message', '')}")
        self.status, self.body = status, body


class Api:
    def __init__(self, base_url: str, identity, *, timeout: float = 15, clock=time.time):
        address = urlparse(base_url)
        if address.scheme != "https" and address.hostname not in ("localhost", "127.0.0.1"):
            raise ValueError("The server address must start with https://")
        self.base_url, self.identity, self.timeout, self.clock = base_url.rstrip("/"), identity, timeout, clock
        self.context = ssl.create_default_context(cafile=certifi.where()) if address.scheme == "https" else None

    def request(self, method: str, path: str, body: dict = None, extra_headers: dict = None) -> dict:
        data = json.dumps(body).encode() if body is not None else b""
        headers = {"Content-Type": "application/json", "User-Agent": config.USER_AGENT,
                   **self.identity.headers(method, path, data, self.clock()), **(extra_headers or {})}
        request = urllib.request.Request(self.base_url + path, method=method, data=data or None, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout, context=self.context) as reply:
                return json.loads(reply.read() or b"{}")
        except urllib.error.HTTPError as error:
            try:
                answer = json.loads(error.read() or b"{}")
            except ValueError:
                answer = {}
            if error.code == 403 and answer.get("locked"):
                raise Locked(answer.get("message", "")) from None
            if error.code == 401 and answer.get("clock"):
                raise ClockWrong(answer.get("message", "")) from None
            if error.code >= 500:
                raise Offline(f"server error {error.code}") from None
            raise Refused(error.code, answer) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, ValueError) as error:
            raise Offline(str(error)) from None


def enroll(base_url: str, identity, code: str, label: str = "", timeout: float = 15) -> dict:
    """The one unsigned call: register this PC with a one-time code. Sends the PUBLIC key only."""
    body = json.dumps({"code": code.strip(), "device_id": identity.device_id, "public_key": identity.public_hex, "label": label, "app_version": config.APP_VERSION}).encode()
    request = urllib.request.Request(base_url.rstrip("/") + "/api/v1/enroll", method="POST", data=body,
                                     headers={"Content-Type": "application/json", "User-Agent": config.USER_AGENT})
    context = ssl.create_default_context(cafile=certifi.where()) if base_url.startswith("https") else None
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as reply:
            return json.loads(reply.read())
    except urllib.error.HTTPError as error:
        raise Refused(error.code, json.loads(error.read() or b"{}")) from None
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as error:
        raise Offline(str(error)) from None
