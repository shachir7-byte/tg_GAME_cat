from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.engine.persistence import load_player_state, save_player_state
from bot.handlers.base import send_screen

router = Router()


@router.callback_query(F.data == "screen_locations")
async def cb_locations(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    await save_player_state(db_session, callback.from_user.id, state, sd)
    avail = [l for l in balance.get("locations", []) if sd.get("player_level", 1) >= l.get("min_level", 1)]
    text = f"Выберите локацию для вылазки (⚡ {int(sd.get('energy', 0))}/{sd.get('energy_cap', 100)}):\n\n"
    for l in avail:
        text += f"{l.get('name')} — ур.{l.get('min_level')} {'⚠️' * l.get('danger', 0)}{' (вайп)' if l.get('wipe') else ''} ⚡{l.get('energy_cost')} ⏱{l.get('time_min')}мин\n"
    buttons = [
        [InlineKeyboardButton(text=f"{l.get('name')} (⚡{l.get('energy_cost')})", callback_data=f"raid_confirm_{l.get('id')}")]
        for l in avail
    ]
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="menu")])
    await send_screen(callback, text, keyboard=build_keyboard(buttons))
