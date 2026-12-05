from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext
from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen
from bot.handlers.menu import show_main_menu

router = Router()


@router.callback_query(F.data == "screen_inventory")
async def cb_inventory(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    data = await state.get_data()
    sd = data.get("state_data") or {}
    arts = [it for it in sd.get("inventory", []) if it.get("type") == "artefact"]
    finds = [it for it in sd.get("inventory", []) if it.get("type") == "find"]
    text = "Инвентарь:\n\n"
    text += "Артефакты: " + (", ".join(f"{a.get('image', '')} {a.get('name', '')}" for a in arts) or "—") + "\n"
    text += "Находки: " + (", ".join(f"{f.get('image', '')} {f.get('name', '')}" for f in finds) or "—")
    await state.update_data(state_data=sd)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="menu")]
    ]))
