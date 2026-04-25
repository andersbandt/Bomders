from __future__ import annotations

import json
import time
from pathlib import Path

import requests


def _base_url(sandbox: bool) -> str:
    return "https://sandbox-api.digikey.com" if sandbox else "https://api.digikey.com"


class DKAuth:
    def __init__(self, client_id: str, client_secret: str, sandbox: bool = True,
                 tokens_path: Path | None = None, account_id: str | None = None):
        self.client_id = client_id
        self.client_secret = client_secret
        self.sandbox = sandbox
        self.tokens_path = tokens_path
        self.account_id = account_id
        self._tokens: dict = {}
        if tokens_path and tokens_path.exists():
            try:
                self._tokens = json.loads(tokens_path.read_text())
            except Exception:
                pass

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def _token_url(self) -> str:
        return f"{_base_url(self.sandbox)}/v1/oauth2/token"

    def _save(self) -> None:
        if self.tokens_path:
            self.tokens_path.write_text(json.dumps(self._tokens, indent=2))

    def _post_token(self, data: dict) -> dict:
        resp = requests.post(
            self._token_url(),
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    # ── Two-legged (Product Info) ──────────────────────────────────────────

    def get_2leg_token(self) -> str:
        cached = self._tokens.get("two_legged", {})
        if cached.get("access_token") and cached.get("expires_at", 0) > time.time() + 60:
            return cached["access_token"]

        resp = self._post_token({
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        })
        self._tokens["two_legged"] = {
            "access_token": resp["access_token"],
            "expires_at": time.time() + int(resp.get("expires_in", 3600)),
        }
        self._save()
        return resp["access_token"]

