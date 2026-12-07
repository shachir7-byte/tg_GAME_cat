import math
from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.shop import buy_item
from bot.engine.persistence import load_player_state, save_player_state

router = Router()


def _item_price_label(item: dict, qty: int = 1) -> str:
    if item.get("cost_fish") is not None:
        return f"{item['cost_fish'] * qty} 🐟"
    return f"{item.get('cost_catnip', 0) * qty} 🌿"


def _can_afford_item(sd: dict, item: dict, qty: int = 1) -> bool:
    if item.get("cost_fish") is not None and sd.get("fish", 0) < item["cost_fish"] * qty:
        return False
    if item.get("cost_catnip") is not None and sd.get("catnip", 0) < item["cost_catnip"] * qty:
        return False
    return True


def _wallet(sd: dict) -> str:
    return (
        f"💰 <b>Баланс:</b> 🐟 {sd.get('fish', 0)} | 🌿 {sd.get('catnip', 0)} | "
        f"✂️ {sd.get('whiskers', 0)} | ⚡ {int(sd.get('energy', 0))}/{sd.get('energy_cap', 100)}"
    )


@router.callback_query(F.data.startswith("shop_pick_"))
async def cb_shop_pick(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    item_id = callback.data.split("_", 2)[2]
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    item = next((i for i in balance.get("shop_items", []) if i["id"] == item_id), None)
    if not item:
        await callback.answer("Товар не найден")
        return
    text = (
        f"🛍 <b>Покупка: {esc(item.get('name', ''))}</b>\n"
        f"<i>({esc(item.get('desc', ''))})</i>\n"
        f"Цена за 1 шт.: {_item_price_label(item, 1)}\n\n"
        f"{_wallet(sd)}\n\nВыберите нужное количество:"
    )
    buttons = []
    if item_id == "energy_milk":
        per_unit = int(item.get("amount", 50))
        cap = int(sd.get("energy_cap", 100))
        cur = int(sd.get("energy", 0))
        need = max(0, cap - cur)
        qty_max = max(1, math.ceil(need / per_unit)) if need > 0 else 1
        options = [1, 2]
        if qty_max not in options:
            options.append(qty_max)
        for qty in options:
            mark = "✅" if _can_afford_item(sd, item, qty) else "❌"
            gain = per_unit * qty
            label = (
                f"{mark} До макс. (+{need} ⚡ • {_item_price_label(item, qty)})"
                if qty == qty_max and need > 0 and qty not in (1, 2)
                else f"{mark} +{gain} ⚡ ({_item_price_label(item, qty)})"
            )
            buttons.append([InlineKeyboardButton(text=label, callback_data=f"shop_buy_qty_{item_id}:{qty}")])
    else:
        amount = int(item.get("amount", 1))
        unit = "✂️" if item_id == "whiskers_pack" else "🗝"
        for qty in (1, 3, 5, 10):
            mark = "✅" if _can_afford_item(sd, item, qty) else "❌"
            buttons.append([InlineKeyboardButton(
                text=f"{mark} ×{qty} (+{amount * qty} {unit} • {_item_price_label(item, qty)})",
                callback_data=f"shop_buy_qty_{item_id}:{qty}",
            )])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="screen_shop")])
    await send_screen(callback, text, keyboard=build_keyboard(buttons, cols=2 if item_id != "energy_milk" else 1))


@router.callback_query(F.data.startswith("shop_buy_qty_"))
async def cb_shop_buy_qty(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    payload = callback.data.split("_", 3)[3]
    if ":" not in payload:
        await callback.answer("Неверные данные")
        return
    item_id, qty_s = payload.split(":", 1)
    qty = max(1, int(qty_s)) if qty_s.isdigit() else 1
    await _apply_shop_buy(callback, state, balance, db_session, item_id, qty)


@router.callback_query(F.data.startswith("shop_buy_"))
async def cb_shop_buy(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    item_id = callback.data.split("_", 2)[2]
    await _apply_shop_buy(callback, state, balance, db_session, item_id, 1)


async def _apply_shop_buy(callback: CallbackQuery, state: FSMContext, balance: dict, db_session, item_id: str, qty: int):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    item = next((i for i in balance.get("shop_items", []) if i["id"] == item_id), None)
    if not item:
        await callback.answer("Товар не найден")
        return
    res = buy_item(sd, item, balance, qty=qty)
    if not res.get("ok"):
        await send_screen(callback, f"❌ {esc(res.get('error', 'Ошибка покупки'))}\n\n{_wallet(sd)}", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data=f"shop_pick_{item_id}")]
        ]))
        return
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(
        callback,
        f"✅ Куплено: <b>{esc(item.get('name', ''))}</b> ×{qty}\n\n{_wallet(sd)}",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="🛍 Купить ещё", callback_data=f"shop_pick_{item_id}")],
            [InlineKeyboardButton(text="◀️ В лавку", callback_data="screen_shop")],
        ]),
    )
