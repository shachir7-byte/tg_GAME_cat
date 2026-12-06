from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.persistence import load_player_state, save_player_state

router = Router()


@router.callback_query(F.data == "screen_inventory")
async def cb_inventory(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    inv = sd.get("inventory", [])
    arts = [it for it in inv if it.get("type") == "artefact"]
    finds = [it for it in inv if it.get("type") == "find"]
    other = [it for it in inv if it.get("type") not in ("artefact", "find")]
    text = "Инвентарь:\n\n"
    text += "Артефакты: " + (", ".join(f"{a.get('image', '')} {esc(a.get('name', ''))}" for a in arts) or "—") + "\n"
    text += "Находки: " + (", ".join(f"{f.get('image', '')} {esc(f.get('name', ''))}" for f in finds) or "—") + "\n"
    if other:
        text += "Предметы: " + ", ".join(esc(o.get("name", "")) for o in other)
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="menu")]
    ]))
