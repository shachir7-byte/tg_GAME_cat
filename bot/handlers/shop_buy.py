from datetime import datetime
import math
import time
from zoneinfo import ZoneInfo
from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.shop import buy_item
from bot.engine.persistence import load_player_state, save_player_state

router = Router()
MSK = ZoneInfo("Europe/Moscow")


def _item_price_label(item: dict, qty: int = 1, currency: str = "default") -> str:
    if currency == "catnip_alt" and item.get("cost_catnip_alt") is not None:
        return f"{item['cost_catnip_alt'] * qty} 🌿"
    if item.get("cost_fish") is not None:
        return f"{item['cost_fish'] * qty} 🐟"
    return f"{item.get('cost_catnip', 0) * qty} 🌿"


def _can_afford_item(sd: dict, item: dict, qty: int = 1, currency: str = "default") -> bool:
    if currency == "catnip_alt" and item.get("cost_catnip_alt") is not None:
        return sd.get("catnip", 0) >= item["cost_catnip_alt"] * qty
    if item.get("cost_fish") is not None and sd.get("fish", 0) < item["cost_fish"] * qty:
        return False
    if item.get("cost_catnip") is not None and sd.get("catnip", 0) < item["cost_catnip"] * qty:
        return False
    return True


def _wallet(sd: dict) -> str:
    return (
        f"💰 <b>Баланс:</b> 🐟 {sd.get('fish', 0)} | 🌿 {sd.get('catnip', 0)} | "
        f"🩹 {sd.get('whiskers', 0)} | ⚡ {int(sd.get('energy', 0))}/{sd.get('energy_cap', 100)}"
    )


def _daily_remaining(sd: dict, item: dict) -> int | None:
    limit = item.get("daily_limit")
    if not limit:
        return None
    today = datetime.now(MSK).strftime("%Y-%m-%d")
    bought = int(sd.get("daily_key_buys", {}).get(today, {}).get(item["id"], 0))
    return max(0, limit - bought)


@router.callback_query(F.data.startswith("shop_pick_"))
async def cb_shop_pick(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    item_id = callback.data.split("_", 2)[2]
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    item = next((i for i in balance.get("shop_items", []) if i["id"] == item_id), None)
    if not item:
        await callback.answer("Товар не найден")
        return
    rem_today = _daily_remaining(sd, item)
    has_alt = item.get("cost_catnip_alt") is not None
    limit_line = f"\n⏳ Лимит за 🐟 на сегодня: <b>осталось {rem_today}/{item['daily_limit']}</b>" if rem_today is not None else ""
    alt_line = f" (или <b>{item['cost_catnip_alt']} 🌿 без лимита</b>)" if has_alt else ""
    text = (
        f"🛍 <b>Покупка: {esc(item.get('name', ''))}</b>\n"
        f"<i>({esc(item.get('desc', ''))})</i>\n"
        f"Цена за 1 шт.: {_item_price_label(item, 1)}{alt_line}{limit_line}\n\n"
        f"{_wallet(sd)}\n\nВыберите нужное количество и валюту:"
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
        unit = "🩹" if item_id == "whiskers_pack" else "🗝️"
        lim = int(item.get("daily_limit") or 0)
        qtys = (1, 2, 3) if lim and lim < 5 else ((1, 2, 5) if lim else (1, 3, 5, 10))
        for qty in qtys:
            within_lim = rem_today is None or qty <= rem_today
            mark = "✅" if (_can_afford_item(sd, item, qty) and within_lim) else "❌"
            buttons.append([InlineKeyboardButton(
                text=f"{mark} ×{qty} (+{amount * qty} {unit} • {_item_price_label(item, qty)})",
                callback_data=f"shop_buy_qty_{item_id}:{qty}",
            )])
        if has_alt:
            for qty in (1, 3, 5, 10):
                mark = "✅" if _can_afford_item(sd, item, qty, currency="catnip_alt") else "❌"
                buttons.append([InlineKeyboardButton(
                    text=f"{mark} ×{qty} за 🌿 ({_item_price_label(item, qty, currency='catnip_alt')})",
                    callback_data=f"shop_buy_alt_{item_id}:{qty}",
                )])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="screen_shop")])
    await send_screen(callback, text, keyboard=build_keyboard(buttons, cols=2 if item_id != "energy_milk" else 1))


@router.callback_query(F.data.startswith("shop_buy_alt_"))
async def cb_shop_buy_alt(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    payload = callback.data.split("_", 3)[3]
    if ":" not in payload:
        await callback.answer("Неверные данные")
        return
    item_id, qty_s = payload.split(":", 1)
    qty = max(1, int(qty_s)) if qty_s.isdigit() else 1
    await _apply_shop_buy(callback, state, balance, db_session, item_id, qty, currency="catnip_alt")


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


async def _apply_shop_buy(callback: CallbackQuery, state: FSMContext, balance: dict, db_session, item_id: str, qty: int, currency: str = "default"):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    item = next((i for i in balance.get("shop_items", []) if i["id"] == item_id), None)
    if not item:
        await callback.answer("Товар не найден")
        return
    res = buy_item(sd, item, balance, qty=qty, currency=currency)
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


def _gear_price_label(g: dict) -> str:
    if g.get("cost_catnip"):
        return f"{g['cost_catnip']} 🌿"
    return f"{g.get('cost_fish', 0)} 🐟"


def _can_afford_gear(sd: dict, g: dict) -> bool:
    if g.get("cost_catnip") and sd.get("catnip", 0) < g["cost_catnip"]:
        return False
    if g.get("cost_fish") and sd.get("fish", 0) < g["cost_fish"]:
        return False
    return True


@router.callback_query(F.data == "shop_gear_list")
async def cb_shop_gear_list(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    lines = [
        "🛡 <b>МАГАЗИН ЭКИПИРОВКИ</b>",
        f"{_wallet(sd)}",
        "<i>Покупается в Инвентарь. На отряд можно надеть по 1 копии каждого предмета!</i>",
        "",
    ]
    buttons = []
    for g in balance.get("gear", []):
        b = []
        if g.get("bonus_str"): b.append(f"+{g['bonus_str']} СИЛ")
        if g.get("bonus_lck"): b.append(f"+{g['bonus_lck']} УДЧ")
        if g.get("bonus_agi"): b.append(f"+{g['bonus_agi']} ЛОВ")
        if g.get("bonus_end"): b.append(f"+{g['bonus_end']} ВЫН")
        if g.get("bonus_ins"): b.append(f"+{g['bonus_ins']} ИНТ")
        mark = "✅" if _can_afford_gear(sd, g) else "❌"
        price = _gear_price_label(g)
        lines.append(f"{g['image']} <b>{esc(g['name'])}</b> — {price} ({', '.join(b)})")
        buttons.append([InlineKeyboardButton(
            text=f"{mark} {g['image']} {g['name']} ({price})",
            callback_data=f"shop_gear_buy_{g['id']}",
        )])
    buttons.append([InlineKeyboardButton(text="◀️ В лавку", callback_data="screen_shop")])
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard(buttons))


@router.callback_query(F.data.startswith("shop_gear_buy_"))
async def cb_shop_gear_buy(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    gid = callback.data.split("_", 3)[3]
    g = next((x for x in balance.get("gear", []) if x["id"] == gid), None)
    if not g:
        await callback.answer("Предмет не найден")
        return
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    if not _can_afford_gear(sd, g):
        await callback.answer(f"Недостаточно средств! Нужно {_gear_price_label(g)}.", show_alert=True)
        return
    sd["fish"] -= int(g.get("cost_fish", 0))
    sd["catnip"] -= int(g.get("cost_catnip", 0))
    sd.setdefault("inventory", []).append({
        "id": f"gear_{gid}_{int(time.time() * 1000)}",
        "item_id": gid,
        "name": g["name"],
        "image": g["image"],
        "type": "gear",
        "amount": 1,
    })
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(
        callback,
        f"✅ Куплено в 🎒 Инвентарь: {g['image']} <b>{esc(g['name'])}</b>!\n\n{_wallet(sd)}",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="🛡 Надеть в Инвентаре", callback_data="inv_gear_menu")],
            [InlineKeyboardButton(text="◀️ К экипировке", callback_data="shop_gear_list")],
        ]),
    )


@router.callback_query(F.data == "shop_market_soon")
async def cb_shop_market_soon(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    await send_screen(
        callback,
        "🏛 <b>ТОРГОВАЯ ПЛОЩАДКА ИГРОКОВ</b>\n\n"
        "Раздел зарезервирован для будущей P2P-торговли предметами и редкими котами между игроками за 🐟 и 🌿.",
        keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ В лавку", callback_data="screen_shop")]], show_nav=False),
    )
