from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext
from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen
from bot.engine.shop import get_shop_inventory, buy_item
from bot.handlers.menu import show_main_menu

router = Router()


@router.callback_query(F.data == "screen_shop")
async def cb_shop(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    data = await state.get_data()
    sd = data.get("state_data") or {}
    inv = get_shop_inventory(sd, balance, balance.get("shop_items", []))
    text = "Лавка NPC (ассортимент обновляется раз в 24 ч):\n\n"
    for it in inv:
        price = f"{it.get('cost_fish', 0)} 🐟" if it.get("cost_fish") is not None else f"{it.get('cost_catnip', 0)} 🌿"
        text += f"{it.get('name', '')} — {price}\n{it.get('desc', '')}\n"
    await state.update_data(state_data=sd)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text=f"Купить {it.get('name', '')}", callback_data=f"shop_buy_{it.get('id')}")]
        for it in inv
    ] + [[InlineKeyboardButton(text="◀️ Назад", callback_data="menu")]]))