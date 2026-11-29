import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from aiogram.types import BotCommand, MenuButtonWebApp, Update, WebAppInfo
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot import build_bot, key_text, main_keyboard
from app.catalog import PLANS, get_plan
from app.config import settings
from app.db import SessionLocal, get_session, init_db
from app.models import Order, User
from app.services import create_order, fulfill_order, orders_for_user, upsert_user, user_dict
from app.telegram_auth import InitDataError, validate_init_data

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"


class AuthRequest(BaseModel):
    init_data: str = Field(default="", max_length=8192)


class BuyRequest(AuthRequest):
    plan: str = Field(max_length=24)


def identity(init_data: str):
    try:
        return validate_init_data(init_data, settings.bot_token)
    except InitDataError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


async def dashboard(identity_data, session: AsyncSession) -> dict:
    user = await upsert_user(session, identity_data.id, identity_data.username, identity_data.first_name)
    await session.commit()
    orders = await orders_for_user(session, user)
    return {
        "user": {"first_name": user.first_name, "username": user.username},
        "subscription": user_dict(user),
        "orders": [
            {"id": o.public_id, "plan": o.plan_code, "days": o.days, "stars": o.amount_stars,
             "status": o.status, "created_at": o.created_at.isoformat()}
            for o in orders
        ],
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    app.state.bot = None
    app.state.dp = None
    app.state.bot_ready = False
    if settings.bot_token:
        bot, dp = build_bot()
        app.state.bot, app.state.dp = bot, dp
        try:
            await bot.set_my_commands([
                BotCommand(command="start", description="Главное меню"),
                BotCommand(command="plans", description="Тарифы"),
                BotCommand(command="key", description="Мой ключ"),
            ])
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="AID VPN", web_app=WebAppInfo(url=settings.base_url)))
            if not settings.dev_mode:
                await bot.set_webhook(
                    url=f"{settings.base_url}{settings.webhook_path}",
                    secret_token=settings.webhook_secret,
                    allowed_updates=dp.resolve_used_update_types(),
                    drop_pending_updates=False,
                )
            app.state.bot_ready = True
            logger.info("AID VPN started; webhook=%s", not settings.dev_mode)
        except Exception:
            # Сайт и /health остаются доступными, чтобы было видно ошибку конфигурации.
            logger.exception("Telegram initialization failed. Проверьте BOT_TOKEN и BASE_URL")
    else:
        logger.warning("BOT_TOKEN is empty: сайт работает, Telegram-бот отключён")
    yield
    if app.state.bot:
        await app.state.bot.session.close()


app = FastAPI(title="AID VPN", docs_url=None, redoc_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    return response


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/legal/{page}", include_in_schema=False)
async def legal(page: str):
    if page not in {"offer", "privacy"}:
        raise HTTPException(status_code=404)
    return FileResponse(STATIC_DIR / f"{page}.html")


@app.get("/health")
async def health():
    return {"status": "ok", "service": "aidvpn", "bot_configured": bool(settings.bot_token)}


@app.post(settings.webhook_path, include_in_schema=False)
async def telegram_webhook(request: Request, x_telegram_bot_api_secret_token: str | None = Header(default=None)):
    if not request.app.state.bot or x_telegram_bot_api_secret_token != settings.webhook_secret:
        raise HTTPException(status_code=403)
    data = await request.json()
    update = Update.model_validate(data)
    await request.app.state.dp.feed_update(request.app.state.bot, update)
    return Response(status_code=200)


@app.get("/api/config")
async def public_config():
    return {
        "app_name": settings.app_name,
        "support_username": settings.support_username,
        "bot_username": settings.bot_username,
        "plans": [{"code": p.code, "days": p.days, "stars": p.stars, "title": p.title,
                   "tagline": p.tagline, "popular": p.popular} for p in PLANS],
    }


@app.post("/api/session")
async def api_session(body: AuthRequest, session: AsyncSession = Depends(get_session)):
    who = identity(body.init_data)
    return await dashboard(who, session)


@app.post("/api/buy")
async def api_buy(body: BuyRequest, request: Request, session: AsyncSession = Depends(get_session)):
    who = identity(body.init_data)
    plan = get_plan(body.plan)
    if not plan or not request.app.state.bot:
        raise HTTPException(status_code=400, detail="Тариф недоступен")
    user = await upsert_user(session, who.id, who.username, who.first_name)
    order = await create_order(session, user, plan)
    try:
        link = await request.app.state.bot.create_invoice_link(
            title=f"AID VPN · {plan.title}",
            description=f"Подписка на {plan.days} дней. Автоматическая выдача или продление ключа.",
            payload=order.public_id,
            provider_token="",
            currency="XTR",
            prices=[{"label": f"AID VPN · {plan.days} дней", "amount": plan.stars}],
        )
    except Exception as exc:
        order.status = "cancelled"
        await session.commit()
        logger.exception("Cannot create Stars invoice")
        raise HTTPException(status_code=502, detail="Не удалось создать счёт. Попробуйте позже.") from exc
    return {"invoice_url": link, "order_id": order.public_id}


@app.post("/api/refresh")
async def api_refresh(body: AuthRequest, session: AsyncSession = Depends(get_session)):
    who = identity(body.init_data)
    return await dashboard(who, session)


@app.post("/api/admin/retry/{public_id}")
async def admin_retry(public_id: str, request: Request):
    # Запасной HTTP-вариант доступен только с webhook secret; обычно используйте /retry в боте.
    if request.headers.get("X-Admin-Secret") != settings.webhook_secret:
        raise HTTPException(status_code=403)
    async with SessionLocal() as session:
        order = await session.scalar(select(Order).where(Order.public_id == public_id))
        if not order or not order.charge_id:
            raise HTTPException(status_code=404, detail="Оплаченный заказ не найден")
        order_id, telegram_id = order.id, (await session.get(User, order.user_id)).telegram_id
    try:
        async with SessionLocal() as session:
            order, user = await fulfill_order(session, order_id, allow_retry=True)
        if request.app.state.bot:
            await request.app.state.bot.send_message(telegram_id, key_text(user), reply_markup=main_keyboard())
        return {"ok": True, "order": order.public_id}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
