from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.shop import get_shop_inventory
from bot.engine.persistence import load_player_state, save_player_state

router = Router()


@router.callback_query(F.data == "screen_shop")
async def cb_shop(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    inv = get_shop_inventory(sd, balance, balance.get("shop_items", []))
    wallet = (
        f"💰 <b>Баланс:</b> 🐟 {sd.get('fish', 0)} | 🌿 {sd.get('catnip', 0)} | "
        f"✂️ {sd.get('whiskers', 0)} | 🧶 {sd.get('scrap', 0)} | ⚡ {int(sd.get('energy', 0))}/{sd.get('energy_cap', 100)}"
    )
    text = f"🛒 <b>ЛАВКА NPC</b> (обновление раз в 24ч)\n{wallet}\n\n"
    for it in inv:
        price = f"{it.get('cost_fish', 0)} 🐟" if it.get("cost_fish") is not None else f"{it.get('cost_catnip', 0)} 🌿"
        text += f"• <b>{esc(it.get('name', ''))}</b> — {price}\n  <i>({esc(it.get('desc', ''))})</i>\n"
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text=f"🛍 {it.get('name', '')}", callback_data=f"shop_pick_{it.get('id')}")]
        for it in inv
    ] + [[InlineKeyboardButton(text="◀️ Назад", callback_data="menu")]]))
