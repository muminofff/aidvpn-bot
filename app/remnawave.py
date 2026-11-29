"""Минимальный async-клиент Remnawave API v2, без стороннего SDK."""
from datetime import datetime, timezone
from typing import Any

import httpx

from app.config import settings


class RemnawaveError(RuntimeError):
    pass


class RemnawaveClient:
    def __init__(self) -> None:
        headers = {"Authorization": f"Bearer {settings.remnawave_api_token}"}
        if settings.remnawave_caddy_token:
            headers["X-Api-Key"] = settings.remnawave_caddy_token
        self.client = httpx.AsyncClient(
            base_url=f"{settings.remnawave_base_url}/api",
            headers=headers,
            timeout=httpx.Timeout(20.0, connect=8.0),
            follow_redirects=False,
        )

    async def close(self) -> None:
        await self.client.aclose()

    @staticmethod
    def _data(payload: Any) -> dict[str, Any]:
        if isinstance(payload, dict) and isinstance(payload.get("response"), dict):
            return payload["response"]
        if isinstance(payload, dict):
            return payload
        raise RemnawaveError("Панель вернула неожиданный ответ")

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = await self.client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise RemnawaveError("Панель Remnawave недоступна") from exc
        if response.status_code >= 400:
            # В лог не попадают тело ответа, URL с ключом и Authorization.
            raise RemnawaveError(f"Remnawave HTTP {response.status_code}")
        try:
            return self._data(response.json())
        except (ValueError, TypeError) as exc:
            raise RemnawaveError("Некорректный JSON от панели") from exc

    async def get_user(self, username: str) -> dict[str, Any] | None:
        try:
            response = await self.client.get(f"/users/by-username/{username}")
        except httpx.HTTPError as exc:
            raise RemnawaveError("Панель Remnawave недоступна") from exc
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise RemnawaveError(f"Remnawave HTTP {response.status_code}")
        return self._data(response.json())

    async def create_user(self, username: str, telegram_id: int, expires_at: datetime) -> dict[str, Any]:
        body: dict[str, Any] = {
            "username": username,
            "telegramId": telegram_id,
            "description": "AID VPN · Telegram shop",
            "status": "ACTIVE",
            "expireAt": expires_at.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "trafficLimitBytes": 0,
            "trafficLimitStrategy": "NO_RESET",
        }
        if settings.squads:
            body["activeInternalSquads"] = settings.squads
        return await self._request("POST", "/users", json=body)

    async def extend_user(self, uuid: str, expires_at: datetime) -> dict[str, Any]:
        return await self._request(
            "PATCH",
            "/users",
            json={
                "uuid": uuid,
                "status": "ACTIVE",
                "expireAt": expires_at.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            },
        )

    async def health(self) -> bool:
        """Проверка соединения без раскрытия данных панели."""
        try:
            response = await self.client.get("/users", params={"size": 1, "start": 0})
            return response.status_code < 500
        except httpx.HTTPError:
            return False
