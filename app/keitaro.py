"""Тонкий клиент Keitaro Admin API v1."""
import time
from typing import Any

import httpx

from app.config import Settings, get_settings


class KeitaroError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"Keitaro {status}: {message}")
        self.status = status
        self.message = message


class KeitaroClient:
    # Каталоги (офферы, группы, домены, источники) меняются редко — кешируем ненадолго.
    CATALOG_TTL = 300

    def __init__(self, base_url: str, api_key: str, transport: httpx.BaseTransport | None = None):
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Api-Key": api_key},
            timeout=20,
            transport=transport,
        )
        self._cache: dict[str, tuple[float, Any]] = {}

    def _request(self, method: str, path: str, **kwargs) -> Any:
        try:
            resp = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as e:
            raise KeitaroError(502, f"Keitaro недоступен: {e}") from e
        if resp.status_code >= 400:
            try:
                body = resp.json()
                msg = body.get("error") or body.get("detail") or resp.text
            except ValueError:
                msg = resp.text
            raise KeitaroError(resp.status_code, str(msg))
        return resp.json() if resp.content else None

    def _cached(self, key: str, path: str, **kwargs) -> Any:
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < self.CATALOG_TTL:
            return hit[1]
        data = self._request("GET", path, **kwargs)
        self._cache[key] = (time.monotonic(), data)
        return data

    # --- каталоги ---
    def offers(self) -> list[dict]:
        return self._cached("offers", "/offers")

    def groups(self) -> list[dict]:
        return self._cached("groups", "/groups", params={"type": "campaigns"})

    def domains(self) -> list[dict]:
        return self._cached("domains", "/domains")

    def traffic_sources(self) -> list[dict]:
        return self._cached("traffic_sources", "/traffic_sources")

    # --- кампании ---
    def list_campaigns(self) -> list[dict]:
        return self._request("GET", "/campaigns")

    def get_campaign(self, campaign_id: int) -> dict:
        return self._request("GET", f"/campaigns/{campaign_id}")

    def create_campaign(self, payload: dict) -> dict:
        return self._request("POST", "/campaigns", json=payload)

    def delete_campaign(self, campaign_id: int) -> None:
        self._request("DELETE", f"/campaigns/{campaign_id}")

    # --- потоки ---
    def list_streams(self, campaign_id: int) -> list[dict]:
        return self._request("GET", f"/campaigns/{campaign_id}/streams")

    def get_stream(self, stream_id: int) -> dict:
        return self._request("GET", f"/streams/{stream_id}")

    def create_stream(self, payload: dict) -> dict:
        return self._request("POST", "/streams", json=payload)

    def update_stream(self, stream_id: int, payload: dict) -> dict:
        return self._request("PUT", f"/streams/{stream_id}", json=payload)


_client: KeitaroClient | None = None


def get_keitaro(settings: Settings | None = None) -> KeitaroClient:
    """FastAPI-зависимость: один клиент на процесс (общий кеш каталогов)."""
    global _client
    if _client is None:
        s = settings or get_settings()
        _client = KeitaroClient(s.keitaro_url, s.keitaro_api_key)
    return _client
