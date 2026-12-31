"""Signed delivery to the DeadlineX Apps Script web app."""
import hashlib
import hmac
import json
import re
import secrets
import time

import httpx


def send(url: str, secret: str, to: str, subject: str, body: str, html: str) -> bool:
    if not re.fullmatch(r"https://script\.google\.com/macros/s/[A-Za-z0-9_-]+/exec", url):
        return False
    if len(secret) < 32 or to.lower().endswith("@example.com"):
        return False
    payload = json.dumps(dict(ts=int(time.time()), id=secrets.token_hex(16), to=to,
                              subject=subject, body=body, html=html), separators=(",", ":"))
    signature = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    try:
        response = httpx.post(url, json={"payload": payload, "signature": signature},
                              timeout=15, follow_redirects=False)
        # ContentService returns a one-time response URL. Never replay the POST there.
        if response.status_code in (302, 303):
            location = response.headers.get("location", "")
            if not location.startswith("https://script.googleusercontent.com/"):
                return False
            response = httpx.get(location, timeout=8, follow_redirects=False)
        return response.status_code == 200 and response.json() == {"ok": True}
    except (httpx.HTTPError, ValueError):
        return False
