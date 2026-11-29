import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"

from app.catalog import get_plan
from app.db import init_db
from app.models import Order
from app.remnawave import RemnawaveError
from app.services import create_order, fulfill_order, mark_paid, upsert_user


class FakePanel:
    user = None
    patch_calls = 0
    fail_once = False

    async def get_user(self, username):
        return self.user

    async def create_user(self, username, telegram_id, expires_at):
        self.user = {"uuid": "11111111-1111-1111-1111-111111111111", "username": username,
                     "expireAt": expires_at.isoformat().replace("+00:00", "Z"),
                     "subscriptionUrl": "https://sub.example.com/test-key"}
        return self.user

    async def extend_user(self, uuid, expires_at):
        self.patch_calls += 1
        self.user["expireAt"] = expires_at.isoformat().replace("+00:00", "Z")
        if self.fail_once:
            self.fail_once = False
            raise RemnawaveError("ответ оборвался после PATCH")
        return self.user

    async def close(self):
        pass


@pytest.mark.asyncio
async def test_create_extend_duplicate_and_retry(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    from app.models import Base
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    fake = FakePanel()
    monkeypatch.setattr("app.services.RemnawaveClient", lambda: fake)

    async with Session() as session:
        user = await upsert_user(session, 1001, "buyer", "Buyer")
        await session.commit()
        order = await create_order(session, user, get_plan("month"))
        await mark_paid(session, order.public_id, 1001, 150, "charge-1", "provider-1")
        first_id = order.id
    async with Session() as session:
        order, user = await fulfill_order(session, first_id)
        assert order.status == "fulfilled"
        assert user.subscription_url.endswith("test-key")
        first_expiry = user.expires_at
    # Повторный webhook с тем же charge_id не добавляет 30 дней.
    async with Session() as session:
        order, _, _ = await mark_paid(session, order.public_id, 1001, 150, "charge-1", "provider-1")
        assert order.status == "fulfilled"
        _, user = await fulfill_order(session, first_id)
        assert user.expires_at == first_expiry

    async with Session() as session:
        user = await upsert_user(session, 1001)
        second = await create_order(session, user, get_plan("quarter"))
        await mark_paid(session, second.public_id, 1001, 390, "charge-2", "provider-2")
        second_id = second.id
    fake.fail_once = True
    async with Session() as session:
        with pytest.raises(RemnawaveError):
            await fulfill_order(session, second_id)
    # Панель уже продлила доступ, но заказ остался failed.
    expiry_after_patch = fake.user["expireAt"]
    async with Session() as session:
        failed = await session.get(Order, second_id)
        assert failed.status == "failed"
        assert failed.target_expires_at is not None
    # Retry ставит сохранённый target_expires_at и не продлевает повторно.
    async with Session() as session:
        order, user = await fulfill_order(session, second_id, allow_retry=True)
        assert order.status == "fulfilled"
        assert fake.user["expireAt"] == expiry_after_patch
    assert fake.patch_calls == 2
    await engine.dispose()
