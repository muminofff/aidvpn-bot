"""Локальный запуск только бота: BOT_TOKEN в .env, затем python -m scripts.polling."""
import asyncio
from aiogram import Bot
from app.bot import build_bot
from app.config import settings
from app.db import init_db


async def main():
    await init_db()
    bot, dp = build_bot()
    await bot.delete_webhook(drop_pending_updates=False)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
