"""Запускается внутри контейнера/локально после заполнения .env."""
import asyncio
from aiogram import Bot
from app.config import settings


async def main():
    async with Bot(settings.bot_token) as bot:
        await bot.set_webhook(
            f"{settings.base_url}{settings.webhook_path}",
            secret_token=settings.webhook_secret,
            drop_pending_updates=False,
        )
        print(await bot.get_webhook_info())


if __name__ == "__main__":
    asyncio.run(main())
