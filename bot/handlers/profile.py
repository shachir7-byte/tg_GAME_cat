from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.persistence import load_player_state, save_player_state

router = Router()


@router.callback_query(F.data == "screen_profile")
async def cb_profile(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    o = sd.get("owner_cat")
    text = "Профиль:\n\n"
    text += f"Ник: {esc(sd.get('nickname') or '—')}\n"
    club = sd.get("club") or {}
    text += f"Клуб: {esc(club.get('name', '—'))}\n"
    text += f"Уровень игрока: {sd.get('player_level', 1)}\n"
    xp_need = balance.get("game", {}).get("leveling", {}).get("xp_per_level", 100) * sd.get("player_level", 1)
    text += f"Опыт: {sd.get('player_xp', 0)} / {xp_need}\n"
    if o:
        text += f"\nХозяин: {o.get('image', '🐱')} {esc(o.get('name', ''))} (Шрамы: {o.get('injuries', 0)})\n"
    text += f"\nВылазок: {sd.get('total_raids', 0)} | Вайпов: {sd.get('wipe_count', 0)}"
    text += "\n\nДля сброса прогресса отправьте /reset"
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="menu")]
    ]))
