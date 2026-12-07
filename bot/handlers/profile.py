from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.handlers.menu import _squad_power
from bot.engine.persistence import load_player_state, save_player_state

router = Router()


@router.callback_query(F.data == "screen_profile")
async def cb_profile(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    o = sd.get("owner_cat")
    club = sd.get("club") or {}
    total_cats = (1 if o else 0) + sum(
        max(1, int(c.get("count", 1))) for c in sd.get("companions", []) if c.get("alive")
    )
    per_hour = balance.get("game", {}).get("passive_income_per_hour", 24)
    if club.get("bonus_type") == "resources":
        per_hour = round(per_hour * (1 + club.get("bonus_value", 0) / 100), 1)

    lines = [
        "⚙️ <b>ПРОФИЛЬ ИГРОКА</b>",
        "",
        f"👤 Никнейм: <b>{esc(sd.get('nickname') or '—')}</b>",
        f"🏛 Клуб: <b>{esc(club.get('name', '—'))}</b> ({esc(club.get('desc', '—'))})",
        f"📈 Пассивный доход: <b>+{per_hour} 🐟/ч</b> (~{int(per_hour * 24)} 🐟/день)",
        f"🐱 Котов в отряде: <b>{total_cats}</b> | 💪 Сила отряда: <b>{_squad_power(sd, balance)}</b>",
        f"⚔️ Вылазок: <b>{sd.get('total_raids', 0)}</b> | ☠️ Вайпов: <b>{sd.get('wipe_count', 0)}</b>",
    ]
    if o:
        lines.append(f"👑 Хозяин: {o.get('image', '🐱')} {esc(o.get('name', ''))} (Шрамы: {o.get('injuries', 0)})")
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="menu")]
    ]))
