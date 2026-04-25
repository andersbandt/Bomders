from __future__ import annotations

import os
from typing import Any

import requests

from app.integrations.digikey.auth import DKAuth, _base_url


class DKClient:
    def __init__(self, auth: DKAuth):
        self.auth = auth

    def _base(self) -> str:
        return _base_url(self.auth.sandbox)

    def _headers_2leg(self) -> dict:
        return {
            "Authorization": f"Bearer {self.auth.get_2leg_token()}",
            "X-DIGIKEY-Client-Id": self.auth.client_id,
            "X-DIGIKEY-Locale-Site": "US",
            "X-DIGIKEY-Locale-Language": "en",
            "X-DIGIKEY-Locale-Currency": "USD",
        }

    # ── Product Information V4 ─────────────────────────────────────────────

    def search_products(self, keyword: str, limit: int = 10) -> list[dict]:
        resp = requests.post(
            f"{self._base()}/products/v4/search/keyword",
            headers={**self._headers_2leg(), "Content-Type": "application/json"},
            json={"Keywords": keyword, "Limit": min(limit, 50), "Offset": 0},
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json().get("Products", [])

    def product_by_mpn(self, mpn: str) -> dict | None:
        """Returns the best product match for a given MPN, or None.

        Requires either an exact MPN match or a prefix overlap of at least 4
        characters to avoid false positives on generic values like 'Red' or 'FUSE'.
        """
        results = self.search_products(mpn, limit=5)
        if not results:
            return None
        mpn_upper = mpn.upper()
        # Exact match first
        for p in results:
            if (p.get("ManufacturerProductNumber") or "").upper() == mpn_upper:
                return p
        # Accept a fallback only if there's a meaningful prefix overlap (handles
        # minor DK vs mfr MPN formatting differences, blocks single-word false hits)
        for p in results:
            result_mpn = (p.get("ManufacturerProductNumber") or "").upper()
            overlap = len(os.path.commonprefix([mpn_upper, result_mpn]))
            if overlap >= 4:
                return p
        return None

    # ── Order Status V4 ────────────────────────────────────────────────────

    def _headers_orders(self) -> dict:
        if not self.auth.account_id:
            raise RuntimeError(
                'account_id is required for order sync with 2-legged OAuth. '
                'Add "account_id": "YOUR_ID" to instance/dk_config.json. '
                'Find it at digikey.com → My Account → Account Settings.'
            )
        return {**self._headers_2leg(), "X-DIGIKEY-Account-Id": self.auth.account_id}

    def list_orders(self, date_from: str, date_to: str) -> list[dict]:
        """date_from / date_to: ISO date strings like '2024-01-01'. Paginates automatically."""
        all_orders = []
        page = 1
        while True:
            resp = requests.get(
                f"{self._base()}/orderstatus/v4/orders",
                headers=self._headers_orders(),
                params={"StartDate": date_from, "EndDate": date_to,
                        "PageSize": 25, "PageNumber": page},
                timeout=30,
            )
            resp.raise_for_status()
            data = resp.json()
            batch = data.get("Orders", [])
            all_orders.extend(batch)
            if len(batch) < 25:
                break
            page += 1
        return all_orders

    def get_order(self, order_number: str) -> dict:
        resp = requests.get(
            f"{self._base()}/orderstatus/v4/salesorder/{order_number}",
            headers=self._headers_2leg(),
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()
