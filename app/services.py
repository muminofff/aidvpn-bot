import asyncio
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import Plan
from app.models import Order, User, utcnow
from app.remnawave import RemnawaveClient, RemnawaveError

_order_locks: dict[int, asyncio.Lock] = {}
_user_locks: dict[int, asyncio.Lock] = {}


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


async def upsert_user(session: AsyncSession, telegram_id: int, username: str | None = None, first_name: str = "") -> User:
    user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    if user is None:
        user = User(telegram_id=telegram_id, username=username, first_name=first_name or "Пользователь")
        session.add(user)
        await session.flush()
    else:
        user.username = username
        user.first_name = first_name or user.first_name
    return user


async def create_order(session: AsyncSession, user: User, plan: Plan) -> Order:
    for _ in range(5):
        public_id = secrets.token_hex(6)
        if not await session.scalar(select(Order).where(Order.public_id == public_id)):
            break
    order = Order(
        public_id=public_id,
        user_id=user.id,
        plan_code=plan.code,
        days=plan.days,
        amount_stars=plan.stars,
        status="created",
    )
    session.add(order)
    await session.commit()
    await session.refresh(order)
    return order


def user_dict(user: User) -> dict:
    expires = as_utc(user.expires_at)
    return {
        "active": bool(expires and expires > datetime.now(timezone.utc) and user.subscription_url),
        "expires_at": expires.isoformat() if expires else None,
        "subscription_url": user.subscription_url,
        "remnawave_username": user.remnawave_username,
    }


async def orders_for_user(session: AsyncSession, user: User, limit: int = 10) -> list[Order]:
    return list(await session.scalars(
        select(Order).where(Order.user_id == user.id).order_by(Order.id.desc()).limit(limit)
    ))


async def fulfill_order(session: AsyncSession, order_id: int, allow_retry: bool = False) -> tuple[Order, User]:
    """Выдача строго один раз; status=processing защищает от параллельных webhook."""
    lock = _order_locks.setdefault(order_id, asyncio.Lock())
    async with lock:
        order = await session.get(Order, order_id)
        if not order:
            raise ValueError("Заказ не найден")
        if order.status == "fulfilled":
            return order, await session.get(User, order.user_id)
        allowed = {"paid", "failed"} if allow_retry else {"paid"}
        if order.status not in allowed:
            raise ValueError("Заказ уже обрабатывается")
        order.status = "processing"
        order.error = None
        await session.commit()
        user = await session.get(User, order.user_id)
        try:
            async with _user_locks.setdefault(user.id, asyncio.Lock()):
                panel = RemnawaveClient()
                try:
                    username = user.remnawave_username or f"aid_{user.telegram_id}"
                    panel_user = await panel.get_user(username)
                    now = datetime.now(timezone.utc)
                    if panel_user is None:
                        expires = as_utc(order.target_expires_at) or (now + timedelta(days=order.days))
                        order.target_expires_at = expires
                        await session.commit()
                        panel_user = await panel.create_user(username, user.telegram_id, expires)
                    else:
                        old_expiry = panel_user.get("expireAt")
                        try:
                            current = datetime.fromisoformat(old_expiry.replace("Z", "+00:00")) if old_expiry else None
                        except (ValueError, AttributeError):
                            current = as_utc(user.expires_at)
                        base = max(now, as_utc(current) or now)
                        expires = as_utc(order.target_expires_at) or (base + timedelta(days=order.days))
                        order.target_expires_at = expires
                        await session.commit()
                        panel_user = await panel.extend_user(panel_user["uuid"], expires)
                    key = panel_user.get("subscriptionUrl")
                    if not key:
                        raise RemnawaveError("Панель не вернула subscriptionUrl")
                    user.remnawave_username = panel_user.get("username", username)
                    user.remnawave_uuid = panel_user.get("uuid")
                    user.subscription_url = key
                    user.expires_at = as_utc(datetime.fromisoformat(panel_user["expireAt"].replace("Z", "+00:00")))
                    order.status = "fulfilled"
                    order.fulfilled_at = utcnow()
                    await session.commit()
                finally:
                    await panel.close()
        except Exception as exc:
            await session.rollback()
            order = await session.get(Order, order_id)
            order.status = "failed"
            order.error = str(exc)[:500]
            await session.commit()
            raise
        return order, user


async def mark_paid(session: AsyncSession, public_id: str, telegram_id: int, amount: int,
                    charge_id: str, provider_charge_id: str | None) -> tuple[Order, User, bool]:
    order = await session.scalar(select(Order).where(Order.public_id == public_id))
    if not order:
        raise ValueError("Заказ не найден")
    user = await session.get(User, order.user_id)
    if user.telegram_id != telegram_id or order.amount_stars != amount:
        raise ValueError("Платёж не совпадает с заказом")
    if order.charge_id and order.charge_id != charge_id:
        raise ValueError("Заказ уже оплачен другим платежом")
    first_payment = order.charge_id is None
    order.charge_id = charge_id
    order.provider_charge_id = provider_charge_id
    if order.status == "created":
        order.status = "paid"
        order.paid_at = utcnow()
    elif order.status == "failed":
        order.status = "paid"
    await session.commit()
    return order, user, first_payment


async def get_stats(session: AsyncSession) -> dict:
    users = await session.scalar(select(func.count(User.id))) or 0
    active = await session.scalar(select(func.count(User.id)).where(User.expires_at > utcnow())) or 0
    orders = await session.scalar(select(func.count(Order.id)).where(Order.status == "fulfilled")) or 0
    stars = await session.scalar(select(func.coalesce(func.sum(Order.amount_stars), 0)).where(Order.status.in_(["paid", "processing", "fulfilled"]))) or 0
    failed = await session.scalar(select(func.count(Order.id)).where(Order.status == "failed")) or 0
    return {"users": users, "active": active, "orders": orders, "stars": stars, "failed": failed}
