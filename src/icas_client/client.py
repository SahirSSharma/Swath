"""Typed ICAS client. Same code against the Swath mock and live platform.iceye.com."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import urljoin

import httpx

from icas_client.auth import TokenCache
from icas_client.errors import IcasError


def _join(base: str, path: str) -> str:
    return urljoin(base.rstrip("/") + "/", path.lstrip("/"))


class IcasClient:
    def __init__(
        self,
        api_url: str,
        token_url: str,
        client_id: str,
        client_secret: str,
        *,
        timeout: float = 30.0,
    ):
        self.api_url = api_url.rstrip("/")
        self.http = httpx.Client(timeout=timeout)
        self.tokens = TokenCache(token_url, client_id, client_secret)

    @classmethod
    def from_env(cls) -> "IcasClient":
        missing = [
            k
            for k in (
                "ICAS_API_URL",
                "ICAS_TOKEN_URL",
                "ICAS_CLIENT_ID",
                "ICAS_CLIENT_SECRET",
            )
            if not os.environ.get(k)
        ]
        if missing:
            raise RuntimeError(f"Missing env: {', '.join(missing)}")
        return cls(
            os.environ["ICAS_API_URL"],
            os.environ["ICAS_TOKEN_URL"],
            os.environ["ICAS_CLIENT_ID"],
            os.environ["ICAS_CLIENT_SECRET"],
        )

    def close(self) -> None:
        self.http.close()

    def __enter__(self) -> "IcasClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.tokens.get(self.http)}",
            "Accept": "application/json, application/problem+json",
        }

    def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        expected: tuple[int, ...] = (200, 201),
    ) -> Any:
        url = _join(self.api_url, path)
        response = self.http.request(
            method,
            url,
            headers=self._headers(),
            json=json,
            params=params,
        )
        if response.status_code == 401:
            self.tokens.invalidate()
            response = self.http.request(
                method,
                url,
                headers=self._headers(),
                json=json,
                params=params,
            )
        if response.status_code not in expected:
            try:
                payload = response.json()
            except Exception:
                payload = {"detail": response.text}
            raise IcasError(
                response.status_code, payload if isinstance(payload, dict) else {"detail": payload}
            )
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    def list_contracts(self, **params: Any) -> dict:
        return self.request("GET", "/company/v1/contracts", params=params or None)

    def get_contract(self, contract_id: str) -> dict:
        return self.request("GET", f"/company/v1/contracts/{contract_id}")

    def get_summary(self, contract_id: str) -> dict:
        # Path inferred — public user guide names the operation, not the URL.
        return self.request("GET", f"/company/v1/contracts/{contract_id}/summary")

    def create_task(self, body: dict) -> dict:
        return self.request("POST", "/tasking/v2/tasks", json=body, expected=(201,))

    def get_task(self, task_id: str) -> dict:
        return self.request("GET", f"/tasking/v2/tasks/{task_id}")

    def list_tasks(self, **params: Any) -> dict:
        return self.request("GET", "/tasking/v2/tasks", params=params or None)

    def cancel_task(self, task_id: str) -> dict:
        return self.request("PATCH", f"/tasking/v2/tasks/{task_id}", json={"status": "CANCELED"})

    def get_task_scene(self, task_id: str) -> dict:
        return self.request("GET", f"/tasking/v2/tasks/{task_id}/scene")

    def list_task_products(self, task_id: str, **params: Any) -> dict:
        return self.request(
            "GET", f"/tasking/v2/tasks/{task_id}/products", params=params or None
        )

    def list_task_derivatives(self, task_id: str) -> dict:
        return self.request("GET", f"/tasking/v2/tasks/{task_id}/derivatives")

    def get_task_price(self, **params: Any) -> dict:
        return self.request("GET", "/tasking/v1/price", params=params)

    def feasibility(self, body: list[dict] | dict) -> dict:
        payload = body if isinstance(body, list) else [body]
        return self.request("POST", "/tasking/v2/feasibility", json=payload)

    def search_catalog(self, body: dict) -> dict:
        return self.request("POST", "/catalog/v2/search", json=body)

    def list_catalog_items(self, **params: Any) -> dict:
        return self.request("GET", "/catalog/v2/items", params=params or None)

    def create_purchase(self, body: dict) -> dict:
        return self.request("POST", "/catalog/v2/purchases", json=body, expected=(201,))

    def get_purchase(self, purchase_id: str) -> dict:
        return self.request("GET", f"/catalog/v2/purchases/{purchase_id}")

    def list_purchases(self, **params: Any) -> dict:
        return self.request("GET", "/catalog/v2/purchases", params=params or None)

    def list_purchase_products(self, purchase_id: str, **params: Any) -> dict:
        return self.request(
            "GET",
            f"/catalog/v2/purchases/{purchase_id}/products",
            params=params or None,
        )

    def create_delivery(self, body: dict) -> dict:
        return self.request("POST", "/delivery/v1/deliveries", json=body, expected=(201,))

    def get_delivery(self, delivery_id: str) -> dict:
        return self.request("GET", f"/delivery/v1/deliveries/{delivery_id}")

    def list_deliveries(self, **params: Any) -> dict:
        return self.request("GET", "/delivery/v1/deliveries", params=params or None)

    def register_webhook(self, url: str) -> dict:
        return self.request("POST", "/notifications/v1/webhooks", json={"url": url}, expected=(201,))

    def list_webhooks(self, **params: Any) -> dict:
        return self.request("GET", "/notifications/v1/webhooks", params=params or None)
