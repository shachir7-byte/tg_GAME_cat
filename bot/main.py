import asyncio
import logging
from logging.handlers import RotatingFileHandler
import os
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from aiogram.enums import ParseMode
from aiogram.types import TelegramObject, CallbackQuery
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from bot.config import BOT_TOKEN, PROXY_URL
from bot.db.session import AsyncSessionLocal, init_db
from bot.engine.state import load_balance
from bot.engine.worker import trigger_rain_event, trigger_evening_lure, worker_tick
from bot.handlers import (
    admin, start, menu, locations, raid, companions,
    shop, npc, inventory, profile, shop_buy, promo, community, fallback,
)

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BALANCE_PATH = os.path.join(ROOT_DIR, "data", "balance.json")
LOG_DIR = os.path.join(ROOT_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        RotatingFileHandler(
            os.path.join(LOG_DIR, "bot.log"),
            maxBytes=10 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        ),
    ],
)
logger = logging.getLogger(__name__)


class ContextMiddleware(BaseMiddleware):
    def __init__(self, balance: dict):
        super().__init__()
        self.balance = balance

    async def __call__(self, handler, event: TelegramObject, data: dict):
        data["balance"] = self.balance
        # Сбрасываем зависшие текстовые FSM-состояния при нажатии любых навигационных кнопок
        if isinstance(event, CallbackQuery) and event.data:
            nav_prefixes = (
                "menu", "screen_", "admin_", "raid_", "shop_",
                "inv_", "clan_", "boss_", "buy_companion_", "heal_",
            )
            fsm = data.get("state")
            if fsm and event.data.startswith(nav_prefixes):
                cur = await fsm.get_state()
                if cur and not cur.startswith("OnboardingStates:"):
                    await fsm.set_state(None)

        async with AsyncSessionLocal() as session:
            data["db_session"] = session
            return await handler(event, data)


scheduler = AsyncIOScheduler()


def msk_tz():
    return ZoneInfo("Europe/Moscow")


async def on_startup(bot: Bot, balance: dict):
    await init_db()
    tz = msk_tz()
    if not scheduler.running:
        scheduler.add_job(
            trigger_rain_event, "cron", hour=13, minute=0, timezone=tz,
            args=[bot, balance], id="rain_13", replace_existing=True, misfire_grace_time=300,
        )
        scheduler.add_job(
            trigger_rain_event, "cron", hour=19, minute=0, timezone=tz,
            args=[bot, balance], id="rain_19", replace_existing=True, misfire_grace_time=300,
        )
        scheduler.add_job(
            trigger_evening_lure, "cron", hour=19, minute=5, timezone=tz,
            args=[bot, balance], id="lure_19", replace_existing=True, misfire_grace_time=300,
        )
        scheduler.add_job(
            worker_tick, "interval", seconds=60, max_instances=1, coalesce=True,
            args=[bot, balance], id="worker_tick", replace_existing=True, misfire_grace_time=60,
        )
        scheduler.start()
    logger.info("Бот КОТОГРАД запущен. APScheduler активен (задач: %d).", len(scheduler.get_jobs()))


def build_dispatcher(balance: dict) -> Dispatcher:
    dp = Dispatcher()
    dp.message.middleware(ContextMiddleware(balance))
    dp.callback_query.middleware(ContextMiddleware(balance))

    dp.include_router(admin.router)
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
    dp.include_router(promo.router)
    dp.include_router(community.router)
    dp.include_router(fallback.router)
    return dp


async def main():
    balance = load_balance(BALANCE_PATH)
    if PROXY_URL:
        logger.info("Используем прокси: %s", PROXY_URL)
        session = AiohttpSession(proxy=PROXY_URL)
    else:
        logger.info("Прямое подключение к Telegram API (PROXY_URL не задан).")
        session = AiohttpSession()
    session.timeout = 60.0
    bot = Bot(
        token=BOT_TOKEN,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = build_dispatcher(balance)
    try:
        await on_startup(bot, balance)
        await dp.start_polling(bot, polling_timeout=30, request_timeout=60)
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
