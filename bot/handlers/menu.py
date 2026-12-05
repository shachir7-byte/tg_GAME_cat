from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen

router = Router()


async def show_main_menu(target, state: FSMContext, balance: dict, db_session, text: str = None):
    from bot.engine.timers import sync_state
    data = await state.get_data()
    sd = data.get("state_data") or {}
    sync_state(sd, __import__("time").time() * 1000, balance)
    await state.update_data(state_data=sd)
    o = sd.get("owner_cat")
    o_line = f"{o.get('image', '🐱')} <b>{o.get('name', '')}</b> (Lvl {o.get('level', 1)}) HP {o.get('hp', 0)}/{o.get('max_hp', 0)}" if o else "Хозяин не выбран"
    if not text:
        text = f"{o_line}\n\n🐟 {sd.get('fish', 0)} | 🌿 {sd.get('catnip', 0)} | ⚡ {sd.get('energy', 0)}/{sd.get('energy_cap', 100)}"
        ge = sd.get("global_event")
        if ge:
            text += f"\n\n🐾 {balance.get('global_event', {}).get('name', '')} активен"
    keyboard = build_keyboard([
        [InlineKeyboardButton(text="📍 Локации и вылазки", callback_data="screen_locations")],
        [InlineKeyboardButton(text="🐱 Мои коты", callback_data="screen_companions")],
        [InlineKeyboardButton(text="🛒 Лавка NPC", callback_data="screen_shop")],
        [InlineKeyboardButton(text="👥 НПС-коты", callback_data="screen_npc")],
        [InlineKeyboardButton(text="🎒 Инвентарь", callback_data="screen_inventory")],
        [InlineKeyboardButton(text="⚙️ Профиль", callback_data="screen_profile")],
    ], cols=2)
    await send_screen(target, text, keyboard=keyboard)
