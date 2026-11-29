"""Проверка initData по документации Telegram Web Apps."""
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl


@dataclass(frozen=True)
class TelegramIdentity:
    id: int
    username: str | None
    first_name: str


class InitDataError(ValueError):
    pass


def validate_init_data(init_data: str, bot_token: str, max_age: int = 86400) -> TelegramIdentity:
    if not init_data or not bot_token:
        raise InitDataError("Откройте приложение внутри Telegram")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
        data = dict(pairs)
        received_hash = data.pop("hash")
    except (ValueError, KeyError) as exc:
        raise InitDataError("Некорректные данные Telegram") from exc
    data.pop("signature", None)  # hash проверяется отдельно по правилам Telegram
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(data.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calculated = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated, received_hash):
        raise InitDataError("Подпись Telegram не прошла проверку")
    try:
        auth_date = int(data.get("auth_date", "0"))
        user = json.loads(data["user"])
        telegram_id = int(user["id"])
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise InitDataError("Некорректный пользователь Telegram") from exc
    now = int(time.time())
    if auth_date > now + 60 or now - auth_date > max_age:
        raise InitDataError("Сессия Mini App устарела. Откройте её заново")
    return TelegramIdentity(
        id=telegram_id,
        username=user.get("username"),
        first_name=str(user.get("first_name") or "Пользователь")[:128],
    )
