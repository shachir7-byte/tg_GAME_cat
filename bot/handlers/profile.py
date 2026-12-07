from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.timers import calc_squad_power
from bot.engine.clans import ensure_clan_state
from bot.engine.persistence import load_player_state, save_player_state

router = Router()


@router.callback_query(F.data == "screen_profile")
async def cb_profile(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    o = sd.get("owner_cat")
    club = sd.get("club") or {}
    clan_id = club.get("id")
    is_leader = False
    if clan_id:
        clan = await ensure_clan_state(db_session, clan_id, balance)
        is_leader = clan.leader_id == callback.from_user.id

    total_cats = (1 if o else 0) + sum(
        max(1, int(c.get("count", 1))) for c in sd.get("companions", []) if c.get("alive")
    )
    per_hour = balance.get("game", {}).get("passive_income_per_hour", 24)
    if club.get("bonus_type") == "resources":
        per_hour = round(per_hour * (1 + club.get("bonus_value", 0) / 100), 1)
    xp_need = balance.get("game", {}).get("leveling", {}).get("xp_per_level", 100) * sd.get("player_level", 1)

    lines = [
        "👤 <b>ПРОФИЛЬ ИГРОКА</b>",
        "━━━━━━━━━━━━━━",
        f"🏷 Никнейм: <b>{esc(sd.get('nickname') or '—')}</b>",
        f"🏛 Клан: <b>{esc(club.get('name', '—'))}</b>{' 👑 (Глава)' if is_leader else ''}",
        f"   <i>({esc(club.get('desc', '—'))})</i>",
        f"⭐ Уровень: <b>{sd.get('player_level', 1)}</b> (XP: {sd.get('player_xp', 0)}/{xp_need})",
        f"💪 Сила отряда: <b>{calc_squad_power(sd, balance)}</b> | 🐱 Котов: <b>{total_cats}</b>",
        f"👑 Вожаков: <b>{len(sd.get('npc_hired', []))}</b> | 🎒 Предметов: <b>{len(sd.get('inventory', []))}</b>",
        "━━━━━━━━━━━━━━",
        f"🐟 Рыба: <b>{sd.get('fish', 0)}</b> | 🌿 Мята: <b>{sd.get('catnip', 0)}</b>",
        f"✂️ Усы: <b>{sd.get('whiskers', 0)}</b> | 🧶 Скрап: <b>{sd.get('scrap', 0)}</b>",
        f"⚡ Энергия: <b>{int(sd.get('energy', 0))}/{sd.get('energy_cap', 100)}</b>",
        f"📈 Пассив города: <b>+{per_hour} 🐟/ч</b> (~{int(per_hour * 24)} 🐟/день)",
        f"⚔️ Вылазок: <b>{sd.get('total_raids', 0)}</b> | ☠️ Вайпов: <b>{sd.get('wipe_count', 0)}</b>",
    ]
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="menu")]
    ]))
