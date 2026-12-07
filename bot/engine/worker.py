import asyncio
import copy
import logging
import random
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter, TelegramForbiddenError
from sqlalchemy import select

from bot.db.models import Player, ClanRaidJob, SystemMeta
from bot.db.session import AsyncSessionLocal
from bot.engine.clans import resolve_clan_raid_job, settle_weekly_clan_war, run_monthly_wipe

logger = logging.getLogger(__name__)
MSK = ZoneInfo("Europe/Moscow")

LURE_TEMPLATES = [
    "🐾 Локация «{loc}» сейчас пустует — самое время отправить отряд за добычей! /start",
    "🐟 В «{loc}» замечен богатый улов — заходи в КОТОГРАД, пока другие коты не разобрали! /start",
    "🐉 Не забудь заглянуть в Клановые бои и ударить босса — награды ждут в Инвентаре! /start",
]


async def send_batched_messages(bot: Bot, messages: list[tuple[int, str]], batch_size: int = 25) -> int:
    """Send Telegram messages in safe async batches with RetryAfter handling."""
    sent = 0
    for idx, (user_id, text) in enumerate(messages):
        try:
            await bot.send_message(user_id, text)
            sent += 1
        except TelegramRetryAfter as e:
            await asyncio.sleep(float(e.retry_after) + 0.2)
            try:
                await bot.send_message(user_id, text)
                sent += 1
            except Exception:
                pass
        except TelegramForbiddenError:
            pass
        except Exception as e:
            logger.warning("Ошибка отправки уведомления %s: %s", user_id, e)
        if (idx + 1) % batch_size == 0:
            await asyncio.sleep(0.05)
    return sent


async def trigger_rain_event(bot: Bot, balance: dict) -> int:
    ev_cfg = balance.get("global_event", {})
    if not ev_cfg:
        return 0
    now_ms = int(time.time() * 1000)
    dur_ms = ev_cfg.get("duration_min", 60) * 60 * 1000
    ev_payload = {
        "id": ev_cfg.get("id", "rain_with_tails"),
        "name": ev_cfg.get("name", "Дождь с хвостами"),
        "started_at": now_ms,
        "expires_at": now_ms + dur_ms,
    }
    msgs: list[tuple[int, str]] = []
    async with AsyncSessionLocal() as session:
        res = await session.execute(select(Player).where(Player.starter_picked.is_(True)))
        players = res.scalars().all()
        for p in players:
            if p.state_json:
                sd = copy.deepcopy(p.state_json)
                sd["global_event"] = dict(ev_payload)
                p.state_json = sd
            msgs.append((
                p.user_id,
                f"🐾 Начался «{ev_payload['name']}»! ×{ev_cfg.get('fish_multiplier', 2)} к добыче 🐟 в течение {ev_cfg.get('duration_min', 60)} мин.",
            ))
        await session.commit()
    return await send_batched_messages(bot, msgs)


async def trigger_evening_lure(bot: Bot, balance: dict) -> int:
    locs = balance.get("locations", [])
    loc_name = random.choice(locs)["name"] if locs else "Двор"
    text = random.choice(LURE_TEMPLATES).format(loc=loc_name)
    async with AsyncSessionLocal() as session:
        res = await session.execute(select(Player.user_id).where(Player.starter_picked.is_(True)))
        uids = [row[0] for row in res.all()]
    return await send_batched_messages(bot, [(uid, text) for uid in uids])


async def _get_meta(session, key: str) -> str | None:
    res = await session.execute(select(SystemMeta).where(SystemMeta.key == key))
    row = res.scalar_one_or_none()
    return (row.value or {}).get("v") if row and row.value else None


async def _set_meta(session, key: str, val: str) -> None:
    res = await session.execute(select(SystemMeta).where(SystemMeta.key == key))
    row = res.scalar_one_or_none()
    if not row:
        session.add(SystemMeta(key=key, value={"v": val}))
    else:
        row.value = {"v": val}


async def worker_tick(bot: Bot, balance: dict) -> None:
    """Periodic non-blocking worker for 1h clan raids, weekly clan settlement, and monthly wipe."""
    now_utc = datetime.now(timezone.utc)
    now_msk = now_utc.astimezone(MSK)
    msgs: list[tuple[int, str]] = []

    async with AsyncSessionLocal() as session:
        # 1. Завершение 1-часовых клановых вылазок
        j_res = await session.execute(
            select(ClanRaidJob).where(ClanRaidJob.status == "active", ClanRaidJob.finishes_at <= now_utc)
        )
        due_jobs = j_res.scalars().all()
        for job in due_jobs:
            out = await resolve_clan_raid_job(session, job, balance)
            msgs.append((out["user_id"], out["text"]))

        # 2. Еженедельные итоги кланов по понедельникам (после 00:05 МСК)
        iso_year, iso_week, iso_day = now_msk.isocalendar()
        week_tag = f"{iso_year}-W{iso_week:02d}"
        if iso_day == 1 and now_msk.hour == 0 and now_msk.minute >= 5:
            if await _get_meta(session, "last_weekly_settle") != week_tag:
                notifs = await settle_weekly_clan_war(session, balance)
                for n in notifs:
                    msgs.append((n["user_id"], n["text"]))
                await _set_meta(session, "last_weekly_settle", week_tag)

        # 3. Ежемесячный вайп 1-го числа (после 00:10 МСК)
        month_tag = f"{now_msk.year}-{now_msk.month:02d}"
        if now_msk.day == 1 and now_msk.hour == 0 and now_msk.minute >= 10:
            if await _get_meta(session, "last_monthly_wipe") != month_tag:
                cnt = await run_monthly_wipe(session, balance)
                await _set_meta(session, "last_monthly_wipe", month_tag)
                logger.info("Выполнен плановый месячный вайп для %d игроков", cnt)

        await session.commit()

    if msgs:
        await send_batched_messages(bot, msgs)
