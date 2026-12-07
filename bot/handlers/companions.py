import math
from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.economy import heal_cat
from bot.engine.state import create_companion
from bot.engine.timers import get_effective_stats
from bot.engine.persistence import load_player_state, save_player_state

router = Router()


def _wallet_line(sd: dict) -> str:
    return (
        f"💰 <b>Баланс:</b> 🐟 {sd.get('fish', 0)} | 🌿 {sd.get('catnip', 0)} | "
        f"✂️ {sd.get('whiskers', 0)} | 🧶 {sd.get('scrap', 0)}"
    )


def _cat_power(cat: dict, balance: dict) -> int:
    st = get_effective_stats(cat, balance)
    return int(st["str"] + st["agi"] + st["end"] + st["lck"] + st["ins"])


def _cat_status_badge(cat: dict) -> str:
    if cat.get("wounded"):
        return "🩹 Ранен (-20% силы)"
    if cat.get("fatigue", 0) >= 80:
        return "🥵 Устал (-20% силы)"
    return "🟢 Готов"


def _format_food_cost(food: dict) -> str:
    parts = []
    if food.get("cost_fish"):
        parts.append(f"{food['cost_fish']} 🐟")
    if food.get("cost_scrap"):
        parts.append(f"{food['cost_scrap']} 🧶")
    if food.get("cost_catnip"):
        parts.append(f"{food['cost_catnip']} 🌿")
    return " / ".join(parts) or "бесплатно"


def _can_afford_food(sd: dict, food: dict) -> bool:
    return (
        sd.get("fish", 0) >= food.get("cost_fish", 0)
        and sd.get("scrap", 0) >= food.get("cost_scrap", 0)
        and sd.get("catnip", 0) >= food.get("cost_catnip", 0)
    )


def _can_afford_companion(sd: dict, comp: dict, qty: int = 1) -> bool:
    return (
        sd.get("fish", 0) >= comp.get("cost_fish", 0) * qty
        and sd.get("catnip", 0) >= comp.get("cost_catnip", 0) * qty
    )


def _companion_price_label(comp: dict, qty: int = 1) -> str:
    if comp.get("cost_catnip"):
        return f"{comp['cost_catnip'] * qty} 🌿"
    return f"{comp.get('cost_fish', 0) * qty} 🐟"


def _owned_count(sd: dict, template_id: str) -> int:
    return sum(
        max(1, int(c.get("count", 1)))
        for c in sd.get("companions", [])
        if c.get("alive") and c.get("template_id") == template_id
    )


@router.callback_query(F.data == "screen_companions")
async def cb_companions(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    o = sd.get("owner_cat")
    cs = [c for c in sd.get("companions", []) if c.get("alive")]
    lines = ["🐱 <b>ВАШ ОТРЯД КОТОВ</b>", _wallet_line(sd), ""]
    if o:
        lines.append(
            f"{o.get('image', '🐱')} <b>{esc(o.get('name', ''))}</b> — 👑 Хозяин • {_cat_status_badge(o)}\n"
            f"   ❤️ Здоровье: {int(o.get('hp', 0))}/{o.get('max_hp', 0)} | "
            f"😴 Усталость: {int(o.get('fatigue', 0))}% | 💪 Сила: {_cat_power(o, balance)}"
        )
    for c in cs:
        cnt = max(1, int(c.get("count", 1)))
        lines.append(
            f"{c.get('image', '🐱')} <b>{esc(c.get('name', ''))}</b> ×{cnt} • {_cat_status_badge(c)}\n"
            f"   ❤️ Здоровье: {int(c.get('hp', 0))}/{c.get('max_hp', 0)} | "
            f"😴 Усталость: {int(c.get('fatigue', 0))}% | 💪 Сила: {_cat_power(c, balance)}"
        )
    lines.append("\n<i>💡 Чем больше одинаковых котов (×N), тем выше их суммарная сила в вылазке!</i>")
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard([
        [InlineKeyboardButton(text="🛒 Нанять компаньона", callback_data="screen_buy_companion")],
        [InlineKeyboardButton(text="🩹 Лечить котов", callback_data="screen_heal")],
        [InlineKeyboardButton(text="🎒 Экипировка", callback_data="screen_gear")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="menu")],
    ]))


@router.callback_query(F.data == "screen_buy_companion")
async def cb_buy_companion(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    comps = balance.get("companions", [])
    lines = ["🛒 <b>НАЙМ КОМПАНЬОНОВ</b>", _wallet_line(sd), ""]
    buttons = []
    for c in comps:
        owned = _owned_count(sd, c["id"])
        owned_tag = f" (в отряде ×{owned})" if owned else ""
        base_power = sum(c.get("stats", {}).values())
        price = _companion_price_label(c)
        mark = "✅" if _can_afford_companion(sd, c, 1) else "❌"
        desc = c.get("desc", "")
        lines.append(
            f"{c.get('image', '🐱')} <b>{esc(c.get('name', ''))}</b>{owned_tag} — <b>{price}</b> | 💪 +{base_power}\n"
            f"   <i>({esc(desc)})</i>"
        )
        buttons.append([InlineKeyboardButton(
            text=f"{mark} {c.get('image', '🐱')} {c.get('name', '')} ({price})",
            callback_data=f"buy_companion_pick_{c.get('id')}",
        )])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")])
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard(buttons))


@router.callback_query(F.data.startswith("buy_companion_pick_"))
async def cb_buy_companion_pick(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    cat_id = callback.data.split("_", 3)[3]
    tpl = next((c for c in balance.get("companions", []) if c["id"] == cat_id), None)
    if not tpl:
        await callback.answer("Кот не найден")
        return
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    owned = _owned_count(sd, cat_id)
    base_power = sum(tpl.get("stats", {}).values())
    text = (
        f"{tpl.get('image', '🐱')} <b>{esc(tpl.get('name', ''))}</b>\n"
        f"<i>{esc(tpl.get('desc', ''))}</i>\n"
        f"💪 Сила за 1 кота: +{base_power} | В отряде сейчас: ×{owned}\n"
        f"Цена за 1: {_companion_price_label(tpl, 1)}\n\n"
        f"{_wallet_line(sd)}\n\nВыберите количество:"
    )
    buttons = []
    for qty in (1, 3, 5, 10):
        mark = "✅" if _can_afford_companion(sd, tpl, qty) else "❌"
        buttons.append([InlineKeyboardButton(
            text=f"{mark} Купить ×{qty} ({_companion_price_label(tpl, qty)})",
            callback_data=f"buy_companion_qty_{cat_id}:{qty}",
        )])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="screen_buy_companion")])
    await send_screen(callback, text, keyboard=build_keyboard(buttons, cols=2))


@router.callback_query(F.data.startswith("buy_companion_qty_"))
async def cb_buy_companion_qty(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    payload = callback.data.split("_", 3)[3]
    if ":" not in payload:
        await callback.answer("Неверные данные")
        return
    cat_id, qty_s = payload.split(":", 1)
    qty = max(1, int(qty_s)) if qty_s.isdigit() else 1
    await _apply_buy_companion(callback, state, balance, db_session, cat_id, qty)


@router.callback_query(F.data.startswith("buy_companion_"))
async def cb_buy_companion_apply(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    cat_id = callback.data.split("_", 2)[2]
    await _apply_buy_companion(callback, state, balance, db_session, cat_id, 1)


async def _apply_buy_companion(callback: CallbackQuery, state: FSMContext, balance: dict, db_session, cat_id: str, qty: int):
    tpl = next((c for c in balance.get("companions", []) if c["id"] == cat_id), None)
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    if not tpl or not _can_afford_companion(sd, tpl, qty):
        await callback.answer("Недостаточно средств!", show_alert=True)
        return
    sd["fish"] -= tpl.get("cost_fish", 0) * qty
    sd["catnip"] -= tpl.get("cost_catnip", 0) * qty

    existing = next(
        (c for c in sd.get("companions", []) if c.get("alive") and c.get("template_id") == cat_id),
        None,
    )
    if existing:
        existing["count"] = max(1, int(existing.get("count", 1))) + qty
        new_cnt = existing["count"]
    else:
        sd.setdefault("companions", []).append(create_companion(tpl, {"count": qty}))
        new_cnt = qty

    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(
        callback,
        f"✅ Нанято: {tpl.get('image', '🐱')} <b>{esc(tpl.get('name', ''))}</b> ×{qty} (теперь в отряде ×{new_cnt})!\n\n{_wallet_line(sd)}",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="🛒 Нанять ещё", callback_data=f"buy_companion_pick_{cat_id}")],
            [InlineKeyboardButton(text="🐱 К моим котам", callback_data="screen_companions")],
        ]),
    )


@router.callback_query(F.data == "screen_heal")
async def cb_heal(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    cats = ([sd.get("owner_cat")] if sd.get("owner_cat") else []) + sd.get("companions", [])
    wounded = [c for c in cats if c and (c.get("wounded") or c.get("hp", 0) < c.get("max_hp", 0))]
    if not wounded:
        await save_player_state(db_session, callback.from_user.id, state, sd)
        await send_screen(callback, "🟢 Все коты здоровы!", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")]
        ]))
        return
    text = (
        "🩹 <b>ЛЕЧЕНИЕ КОТОВ</b>\n"
        + _wallet_line(sd)
        + "\n\n"
        + "\n".join(
            f"{c.get('image', '🐱')} {esc(c.get('name', ''))}{'' if c.get('is_owner') else ' ×' + str(max(1, int(c.get('count', 1))))} — ❤️ {int(c.get('hp', 0))}/{c.get('max_hp', 0)}"
            for c in wounded
        )
        + "\n\nВыберите корм:"
    )
    buttons = []
    for f in balance.get("foods", []):
        mark = "✅" if _can_afford_food(sd, f) else "❌"
        buttons.append([InlineKeyboardButton(
            text=f"{mark} {f.get('name', '')} ({_format_food_cost(f)}) ×{f.get('mult', 1)}",
            callback_data=f"heal_food_{f.get('id')}",
        )])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")])
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, text, keyboard=build_keyboard(buttons))


@router.callback_query(F.data.startswith("heal_food_"))
async def cb_heal_food(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    food_id = callback.data.split("_", 2)[2]
    food = next((f for f in balance.get("foods", []) if f["id"] == food_id), None)
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    cats = ([sd.get("owner_cat")] if sd.get("owner_cat") else []) + sd.get("companions", [])
    wounded = [c for c in cats if c and (c.get("wounded") or c.get("hp", 0) < c.get("max_hp", 0))]
    if not food or not wounded:
        await callback.answer("Неверные данные")
        return
    if not _can_afford_food(sd, food):
        await callback.answer("Недостаточно ресурсов для этого корма!", show_alert=True)
        return
    text = f"🩹 Лечение: <b>{esc(food.get('name', ''))}</b> (×{food.get('mult', 1)})\n{_wallet_line(sd)}\n\nВыберите кота:"
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(
            text=f"{c.get('image', '🐱')} {c.get('name', '')} (❤️ {int(c.get('hp', 0))}/{c.get('max_hp', 0)})",
            callback_data=f"heal_apply_{food_id}:{c.get('id')}",
        )]
        for c in wounded
    ] + [[InlineKeyboardButton(text="◀️ Назад", callback_data="screen_heal")]]))


@router.callback_query(F.data.startswith("heal_apply_"))
async def cb_heal_apply(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    payload = callback.data.split("_", 2)[2]
    if ":" not in payload:
        await callback.answer("Неверные данные")
        return
    food_id, cat_id = payload.split(":", 1)
    food = next((f for f in balance.get("foods", []) if f["id"] == food_id), None)
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    cats = ([sd.get("owner_cat")] if sd.get("owner_cat") else []) + sd.get("companions", [])
    cat = next((c for c in cats if c and c.get("id") == cat_id), None)
    if not cat or not food:
        await callback.answer("Неверные данные")
        return
    if not _can_afford_food(sd, food):
        await send_screen(callback, "Недостаточно ресурсов для этого корма.", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_heal")]
        ]))
        return
    need = max(0, cat.get("max_hp", 100) - cat.get("hp", 0))
    hp_per = balance.get("heal_formula", {}).get("hp_per_whisker", 10) * food.get("mult", 1)
    w = max(1, int(math.ceil(need / hp_per))) if need > 0 else 1
    if sd.get("whiskers", 0) < w:
        await send_screen(callback, f"Недостаточно ✂️ Усов (нужно {w}, есть {sd.get('whiskers', 0)}).", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_heal")]
        ]))
        return
    sd["fish"] -= food.get("cost_fish", 0)
    sd["scrap"] -= food.get("cost_scrap", 0)
    sd["catnip"] -= food.get("cost_catnip", 0)
    res = heal_cat(sd, cat, food, w)
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(
        callback,
        f"✅ {esc(cat.get('name', ''))} исцелён (+{res.get('hpRestored', 0)} ❤️, потрачено {w} ✂️)!\n\n{_wallet_line(sd)}",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_heal")]
        ]),
    )


@router.callback_query(F.data == "screen_gear")
async def cb_gear(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    text = f"🎒 <b>ЭКИПИРОВКА</b> (1 слот на кота)\n{_wallet_line(sd)}\n\n"
    for g in balance.get("gear", []):
        text += f"{g.get('image', '')} <b>{esc(g.get('name', ''))}</b> — {g.get('cost_fish', 0)} 🐟"
        b = []
        if g.get("bonus_str"): b.append(f"+{g['bonus_str']} СИЛ")
        if g.get("bonus_lck"): b.append(f"+{g['bonus_lck']} УДЧ")
        if g.get("bonus_agi"): b.append(f"+{g['bonus_agi']} ЛОВ")
        if g.get("bonus_end"): b.append(f"+{g['bonus_end']} ВЫН")
        if g.get("bonus_ins"): b.append(f"+{g['bonus_ins']} ИНТ")
        if b:
            text += f" ({', '.join(b)})"
        text += "\n"
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")]
    ]))
