from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext
from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen
from bot.engine.shop import buy_item

router = Router()


@router.callback_query(F.data.startswith("shop_buy_"))
async def cb_shop_buy(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    item_id = callback.data.split("_", 2)[2]
    data = await state.get_data()
    sd = data.get("state_data") or {}
    item = next((i for i in balance.get("shop_items", []) if i["id"] == item_id), None)
    if not item:
        await callback.answer("Товар не найден")
        return
    res = buy_item(sd, item)
    if not res.get("ok"):
        await send_screen(callback, res.get("error", "Ошибка покупки"), keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_shop")]
        ]))
        return
    await state.update_data(state_data=sd)
    await send_screen(callback, f"Куплено: {item.get('name', '')}", keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_shop")]
    ]))
