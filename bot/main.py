import asyncio
import logging
import json
import os
from datetime import timezone, timedelta

from aiogram import Bot, Dispatcher
from aiogram.types import TelegramObject
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from zoneinfo import ZoneInfo

from bot.config import BOT_TOKEN, DATABASE_URL
from bot.db.session import engine, AsyncSessionLocal, init_db
from bot.engine.state import load_balance, create_initial_state, sync_state

from bot.handlers import start, menu, locations, raid, companions, shop, npc, inventory, profile, shop_buy

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BALANCE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "balance.json")


class ContextMiddleware(BaseMiddleware):
    def __init__(self, balance: dict):
        super().__init__()
        self.balance = balance

    async def __call__(self, handler, event: TelegramObject, data: dict):
        data["balance"] = self.balance
        async with AsyncSessionLocal() as session:
            data["db_session"] = session
            return await handler(event, data)


scheduler = AsyncIOScheduler()


def msk_tz():
    return ZoneInfo("Europe/Moscow")


async def trigger_rain_event(bot: Bot):
    from bot.db.models import Player
    from sqlalchemy import select
    async with AsyncSessionLocal() as session:
        res = await session.execute(select(Player))
        players = res.scalars().all()
        now_ms = int(__import__("time").time() * 1000)
        dur_ms = BALANCE.get("global_event", {}).get("duration_min", 60) * 60 * 1000
        for p in players:
            # загружаем состояние игрока из БД (упрощённо через JSON в памяти не хранится, ставим флаг)
            pass
        # Для прототипа рассылаем уведомление всем игрокам
        for p in players:
            try:
                await bot.send_message(p.user_id, "🐾 Начался «Дождь с хвостами»! ×2 к добыче 🐟 в течение 60 мин.")
            except Exception:
                pass


async def on_startup(bot: Bot):
    await init_db()
    balance = load_balance(BALANCE_PATH)
    # расписание дождя с хвостами 13:00 и 19:00 МСК
    tz = msk_tz()
    scheduler.add_job(trigger_rain_event, "cron", hour=13, minute=0, timezone=tz, args=[bot])
    scheduler.add_job(trigger_rain_event, "cron", hour=19, minute=0, timezone=tz, args=[bot])
    scheduler.start()
    logger.info("Бот запущен. APScheduler активен.")


async def main():
    balance = load_balance(BALANCE_PATH)
    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher()
    dp.message.middleware(ContextMiddleware(balance))
    dp.callback_query.middleware(ContextMiddleware(balance))

    dp.include_router(start.router)
    dp.include_router(menu.router)
    dp.include_router(locations.router)
    dp.include_router(raid.router)
    dp.include_router(companions.router)
    dp.include_router(shop.router)
    dp.include_router(shop_buy.router)
    dp.include_router(npc.router)
    dp.include_router(inventory.router)
    dp.include_router(profile.router)

    await on_startup(bot)
    await dp.start_polling(bot, balance=balance)


if __name__ == "__main__":
    asyncio.run(main())
