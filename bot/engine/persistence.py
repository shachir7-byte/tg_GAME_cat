import copy
import time
from datetime import datetime, timezone
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from aiogram.fsm.context import FSMContext

from bot.db.models import Player
from bot.engine.state import create_initial_state
from bot.engine.timers import sync_state


def _refresh_cat_templates(sd: dict, balance: dict) -> None:
    """Sync cat emojis/passive bonuses/protection flags from balance.json templates."""
    tpl_map = {
        c["id"]: c
        for c in balance.get("starter_cats", []) + balance.get("companions", [])
    }
    cats = ([sd.get("owner_cat")] if sd.get("owner_cat") else []) + sd.get("companions", [])
    for c in cats:
        if not c:
            continue
        tpl = tpl_map.get(c.get("template_id"))
        if not tpl:
            continue
        c["image"] = tpl.get("image", c.get("image", "🐱"))
        c["passive_fish_per_hour"] = tpl.get("passive_fish_per_hour", 0)
        c["cost_fish"] = tpl.get("cost_fish", c.get("cost_fish", 0))
        c["cost_catnip"] = tpl.get("cost_catnip", c.get("cost_catnip", 0))
        if tpl.get("indestructible"):
            c["indestructible"] = True
        if tpl.get("premium"):
            c["premium"] = True


async def load_player_state(
    db_session: AsyncSession,
    user_id: int,
    fsm_state: FSMContext,
    balance: dict,
) -> dict:
    """Load player state from FSM or SQLite, creating initial state if needed."""
    data = await fsm_state.get_data()
    sd = data.get("state_data")
    if not sd:
        res = await db_session.execute(select(Player).where(Player.user_id == user_id))
        player = res.scalar_one_or_none()
        if player and player.state_json:
            sd = copy.deepcopy(player.state_json)
        elif player and player.nickname:
            sd = create_initial_state()
            sd["nickname"] = player.nickname
            sd["player_level"] = player.player_level
            sd["player_xp"] = player.player_xp
            sd["fish"] = player.fish
            sd["catnip"] = player.catnip
            sd["whiskers"] = player.whiskers
            sd["scrap"] = player.scrap
            sd["energy"] = player.energy
            sd["energy_cap"] = player.energy_cap
            sd["wipe_count"] = player.wipe_count
            sd["total_raids"] = player.total_raids
            sd["has_seen_intro"] = player.has_seen_intro
            sd["starter_picked"] = player.starter_picked
            sd["easter_used"] = player.easter_used
        else:
            sd = create_initial_state()
        _refresh_cat_templates(sd, balance)
        await fsm_state.update_data(state_data=sd)

    _refresh_cat_templates(sd, balance)
    sync_state(sd, int(time.time() * 1000), balance)
    return sd


async def save_player_state(
    db_session: AsyncSession,
    user_id: int,
    fsm_state: FSMContext,
    sd: dict,
) -> None:
    """Persist player state to both FSMContext and SQLite Player table."""
    snapshot = copy.deepcopy(sd)
    await fsm_state.update_data(state_data=snapshot)

    res = await db_session.execute(select(Player).where(Player.user_id == user_id))
    player = res.scalar_one_or_none()
    if not player:
        player = Player(user_id=user_id)
        db_session.add(player)

    club = snapshot.get("club")
    nick = snapshot.get("nickname")
    player.nickname = nick
    player.nickname_lower = nick.lower() if isinstance(nick, str) and nick else None
    player.club = club.get("id") if isinstance(club, dict) else club
    player.player_level = int(snapshot.get("player_level", 1))
    player.player_xp = int(snapshot.get("player_xp", 0))
    player.fish = int(snapshot.get("fish", 0))
    player.catnip = int(snapshot.get("catnip", 0))
    player.whiskers = int(snapshot.get("whiskers", 0))
    player.scrap = int(snapshot.get("scrap", 0))
    player.energy = float(snapshot.get("energy", 100.0))
    player.energy_cap = int(snapshot.get("energy_cap", 100))
    player.wipe_count = int(snapshot.get("wipe_count", 0))
    player.total_raids = int(snapshot.get("total_raids", 0))
    player.has_seen_intro = bool(snapshot.get("has_seen_intro", False))
    player.starter_picked = bool(snapshot.get("starter_picked", False))
    player.easter_used = bool(snapshot.get("easter_used", False))
    player.state_json = snapshot
    player.last_updated = datetime.now(timezone.utc)

    await db_session.commit()
