import logging
from datetime import datetime

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, LabeledPrice,
    Message, PreCheckoutQuery, WebAppInfo,
)
from sqlalchemy import select

from app.catalog import PLANS, get_plan
from app.config import settings
from app.db import SessionLocal
from app.models import Order, User
from app.services import (
    as_utc, create_order, fulfill_order, get_stats, mark_paid, upsert_user,
)

logger = logging.getLogger(__name__)
router = Router()


def main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Открыть AID VPN", web_app=WebAppInfo(url=settings.base_url))],
        [InlineKeyboardButton(text="Мой ключ", callback_data="my:key"),
         InlineKeyboardButton(text="Тарифы", callback_data="plans")],
        [InlineKeyboardButton(text="Поддержка", url=f"https://t.me/{settings.support_username}")],
    ])


def plans_keyboard() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(
        text=f"{p.title} · {p.days} дн. · {p.stars} ★", callback_data=f"buy:{p.code}"
    )] for p in PLANS]
    rows.append([InlineKeyboardButton(text="Мой ключ", callback_data="my:key")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def key_text(user: User) -> str:
    if not user.subscription_url:
        return "У вас пока нет ключа. Выберите тариф — после оплаты ключ появится здесь автоматически."
    expiry = as_utc(user.expires_at)
    date = expiry.astimezone().strftime("%d.%m.%Y %H:%M") if expiry else "—"
    status = "активна" if expiry and expiry > datetime.now(expiry.tzinfo) else "истекла"
    return (
        f"<b>Ваша подписка {status}</b>\n"
        f"Действует до: <b>{date}</b>\n\n"
        f"Ссылка-подписка:\n<code>{user.subscription_url}</code>\n\n"
        "Добавьте её в Hiddify, Happ или Streisand. Не публикуйте ссылку — это ваш личный ключ."
    )


async def notify_admins(bot: Bot, text: str) -> None:
    for admin_id in settings.admins:
        try:
            await bot.send_message(admin_id, text)
        except Exception:
            logger.warning("Cannot notify admin %s", admin_id)


@router.message(CommandStart())
async def start(message: Message) -> None:
    async with SessionLocal() as session:
        await upsert_user(session, message.from_user.id, message.from_user.username, message.from_user.first_name)
        await session.commit()
    await message.answer(
        "<b>AID VPN — интернет без лишних границ.</b>\n\n"
        "Быстрое подключение, один ключ для ваших устройств и автоматическая выдача после оплаты.\n\n"
        "Откройте приложение или выберите тариф кнопками ниже.",
        reply_markup=main_keyboard(),
    )


@router.message(Command("plans"))
async def plans_command(message: Message) -> None:
    await message.answer("Выберите период. Повторная покупка продлевает текущий ключ:", reply_markup=plans_keyboard())


@router.message(Command("key"))
async def key_command(message: Message) -> None:
    async with SessionLocal() as session:
        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
    if not user:
        await message.answer("Сначала нажмите /start")
        return
    await message.answer(key_text(user), reply_markup=main_keyboard(), disable_web_page_preview=True)


@router.callback_query(F.data == "plans")
async def show_plans(callback: CallbackQuery) -> None:
    await callback.message.answer("Тарифы AID VPN · оплата Telegram Stars:", reply_markup=plans_keyboard())
    await callback.answer()


@router.callback_query(F.data == "my:key")
async def show_key(callback: CallbackQuery) -> None:
    async with SessionLocal() as session:
        user = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
    await callback.message.answer(key_text(user) if user else "Нажмите /start", disable_web_page_preview=True)
    await callback.answer()


@router.callback_query(F.data.startswith("buy:"))
async def buy(callback: CallbackQuery) -> None:
    plan = get_plan(callback.data.split(":", 1)[1])
    if not plan:
        await callback.answer("Тариф не найден", show_alert=True)
        return
    async with SessionLocal() as session:
        user = await upsert_user(session, callback.from_user.id, callback.from_user.username, callback.from_user.first_name)
        order = await create_order(session, user, plan)
    await callback.message.answer_invoice(
        title=f"AID VPN · {plan.title}",
        description=f"Подписка на {plan.days} дней. Автоматическая выдача или продление ключа.",
        payload=order.public_id,
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=f"AID VPN · {plan.days} дней", amount=plan.stars)],
        start_parameter=order.public_id,
    )
    await callback.answer()


@router.pre_checkout_query()
async def checkout(query: PreCheckoutQuery) -> None:
    async with SessionLocal() as session:
        order = await session.scalar(select(Order).where(Order.public_id == query.invoice_payload))
        user = await session.get(User, order.user_id) if order else None
        valid = bool(
            order and user and user.telegram_id == query.from_user.id
            and order.status == "created" and order.amount_stars == query.total_amount
            and query.currency == "XTR"
        )
    if not valid:
        await query.answer(ok=False, error_message="Заказ недоступен. Создайте новый в приложении.")
        return
    await query.answer(ok=True)


@router.message(F.successful_payment)
async def paid(message: Message) -> None:
    payment = message.successful_payment
    try:
        async with SessionLocal() as session:
            order, user, _ = await mark_paid(
                session, payment.invoice_payload, message.from_user.id, payment.total_amount,
                payment.telegram_payment_charge_id, payment.provider_payment_charge_id,
            )
        async with SessionLocal() as session:
            order, user = await fulfill_order(session, order.id)
        await message.answer(
            f"<b>Оплата получена — заказ {order.public_id} выполнен.</b>\n\n{key_text(user)}",
            reply_markup=main_keyboard(), disable_web_page_preview=True,
        )
    except Exception as exc:
        logger.exception("Fulfillment error for payload %s", payment.invoice_payload)
        await message.answer(
            "Оплата получена, но панель временно не ответила. Деньги не потеряны: "
            "заказ сохранён, администратор повторит выдачу. Напишите в поддержку и укажите номер "
            f"<code>{payment.invoice_payload}</code>."
        )
        await notify_admins(message.bot, f"⚠️ Оплаченный заказ {payment.invoice_payload} требует выдачи: {exc}")


@router.message(Command("stats"))
async def stats(message: Message) -> None:
    if message.from_user.id not in settings.admins:
        return
    async with SessionLocal() as session:
        data = await get_stats(session)
    await message.answer(
        f"<b>AID VPN · статистика</b>\nПользователей: {data['users']}\nАктивных: {data['active']}\n"
        f"Выполнено заказов: {data['orders']}\nОплачено: {data['stars']} ★\nОшибок выдачи: {data['failed']}"
    )


@router.message(Command("orders"))
async def orders(message: Message) -> None:
    if message.from_user.id not in settings.admins:
        return
    async with SessionLocal() as session:
        items = list(await session.scalars(select(Order).order_by(Order.id.desc()).limit(20)))
    lines = [f"{x.public_id} · {x.status} · {x.amount_stars}★ · user_id={x.user_id}" for x in items]
    await message.answer("<b>Последние заказы</b>\n" + ("\n".join(lines) if lines else "Пока пусто"))


@router.message(Command("retry"))
async def retry(message: Message) -> None:
    if message.from_user.id not in settings.admins:
        return
    parts = (message.text or "").split()
    if len(parts) != 2:
        await message.answer("Использование: /retry НОМЕР_ЗАКАЗА")
        return
    async with SessionLocal() as session:
        order = await session.scalar(select(Order).where(Order.public_id == parts[1]))
        if not order or not order.charge_id:
            await message.answer("Оплаченный заказ не найден")
            return
        order_id = order.id
    try:
        async with SessionLocal() as session:
            order, user = await fulfill_order(session, order_id, allow_retry=True)
        await message.answer(f"Заказ {order.public_id} выдан.")
        await message.bot.send_message(user.telegram_id, f"Ваш заказ {order.public_id} выполнен.\n\n{key_text(user)}")
    except Exception as exc:
        await message.answer(f"Не удалось выдать: {exc}")


def build_bot() -> tuple[Bot, Dispatcher]:
    if not settings.bot_token:
        raise RuntimeError("Заполните BOT_TOKEN в .env")
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp.include_router(router)
    return bot, dp
