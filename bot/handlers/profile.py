from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext
from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen
from bot.handlers.menu import show_main_menu

router = Router()


@router.callback_query(F.data == "screen_profile")
async def cb_profile(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    data = await state.get_data()
    sd = data.get("state_data") or {}
    o = sd.get("owner_cat")
    text = "Профиль:\n\n"
    text += f"Ник: {sd.get('nickname', '—')}\n"
    club = sd.get("club") or {}
    text += f"Клуб: {club.get('name', '—')}\n"
    text += f"Уровень игрока: {sd.get('player_level', 1)}\n"
    text += f"Опыт: {sd.get('player_xp', 0)} / {balance.get('game', {}).get('leveling', {}).get('xp_per_level', 100) * sd.get('player_level', 1)}\n"
    if o:
        text += f"\nХозяин: {o.get('image', '🐱')} {o.get('name', '')} (Шрамы: {o.get('injuries', 0)})\n"
    text += f"\nВылазок: {sd.get('total_raids', 0)} | Вайпов: {sd.get('wipe_count', 0)}"
    await state.update_data(state_data=sd)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="menu")]
    ]))
