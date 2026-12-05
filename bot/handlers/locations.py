from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext
from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen
from bot.handlers.menu import show_main_menu

router = Router()


@router.callback_query(F.data == "screen_locations")
async def cb_locations(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    data = await state.get_data()
    sd = data.get("state_data") or {}
    avail = [l for l in balance.get("locations", []) if sd.get("player_level", 1) >= l.get("min_level", 1)]
    text = "Выберите локацию для вылазки (⚡ тратится энергия):\n\n"
    for l in avail:
        text += f"{l.get('name')} — ур.{l.get('min_level')} {'⚠️' * l.get('danger', 0)}{' (вайп)' if l.get('wipe') else ''} ⚡{l.get('energy_cost')} ⏱{l.get('time_min')}мин\n"
    buttons = [
        [InlineKeyboardButton(text=f"{l.get('name')} (⚡{l.get('energy_cost')})", callback_data=f"raid_confirm_{l.get('id')}")]
        for l in avail
    ]
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="menu")])
    await send_screen(callback, text, keyboard=build_keyboard(buttons))
