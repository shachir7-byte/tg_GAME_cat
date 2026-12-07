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
        f"🩹 {sd.get('whiskers', 0)} | 🧶 {sd.get('scrap', 0)}"
    )


def _cat_power(cat: dict, balance: dict) -> int:
    st = get_effective_stats(cat, balance)
    return int(st["str"] + st["agi"] + st["end"] + st["lck"] + st["ins"])


def _cat_status_badge(cat: dict) -> str:
    if cat.get("hp", 100) <= 0:
        return "💤 В нокауте (нужен хил)"
    if cat.get("wounded") or cat.get("hp", 100) < cat.get("max_hp", 100):
        return "🩹 Ранен (-20% силы)"
    return "🟢 Готов"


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


def _min_whiskers_for_cat(cat: dict, foods: list) -> int:
    need = max(0, int(cat.get("max_hp", 100)) - int(cat.get("hp", 0)))
    if need == 0:
        return 1 if cat.get("wounded") else 0
    # Оптимальный расчёт: пробуем большие -> средние -> малые пакеты 💊
    sorted_tiers = sorted(foods, key=lambda x: x.get("heal_hp", 20), reverse=True)
    rem = need
    cost = 0
    for idx, t in enumerate(sorted_tiers):
        hp_val = max(1, int(t.get("heal_hp", 20)))
        w_cost = max(1, int(t.get("cost_whiskers", 1)))
        if idx == len(sorted_tiers) - 1:
            cnt = (rem + hp_val - 1) // hp_val
            cost += cnt * w_cost
            rem = 0
        else:
            cnt = rem // hp_val
            if cnt > 0:
                cost += cnt * w_cost
                rem -= cnt * hp_val
            # Если остаток перекрывается следующим тиром дороже, чем 1 текущий
            next_tier = sorted_tiers[idx + 1]
            next_cnt = (rem + next_tier.get("heal_hp", 20) - 1) // max(1, next_tier.get("heal_hp", 20))
            if rem > 0 and w_cost <= next_cnt * next_tier.get("cost_whiskers", 1):
                cost += w_cost
                rem = 0
    return max(1, cost)


@router.callback_query(F.data == "screen_companions")
async def cb_companions(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    o = sd.get("owner_cat")
    cs = sorted(
        [c for c in sd.get("companions", []) if c.get("alive")],
        key=lambda c: _cat_power(c, balance),
        reverse=True,
    )
    lines = ["🐱 <b>ОТРЯД КОТОВ</b>", _wallet_line(sd), "━━━━━━━━━━━━━━"]
    if o:
        lines.append(
            f"{o.get('image', '🐈')} <b>{esc(o.get('name', ''))}</b> — 👑 Хозяин\n"
            f"<code>❤️ {int(o.get('hp', 0)):>3}/{o.get('max_hp', 0):<3} | 💪 {_cat_power(o, balance):<4}</code> • {_cat_status_badge(o)}"
        )
    for c in cs:
        cnt = max(1, int(c.get("count", 1)))
        lines.append(
            f"{c.get('image', '🐱')} <b>{esc(c.get('name', ''))}</b> ×{cnt}\n"
            f"<code>❤️ {int(c.get('hp', 0)):>3}/{c.get('max_hp', 0):<3} | 💪 {_cat_power(c, balance):<4}</code> • {_cat_status_badge(c)}"
        )
    lines.append("━━━━━━━━━━━━━━")
    lines.append(f"👑 Активных вожаков: <b>{len(sd.get('npc_hired', []))}</b>")
    lines.append("<i>💡 Дубликаты (×N) умножают силу. Дорогие (от 1000 🐟 / 🌿) не сгорают при вайпе.</i>")
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard([
        [InlineKeyboardButton(text="🛒 Нанять котов", callback_data="screen_buy_companion")],
        [InlineKeyboardButton(text="💊 Лечение (хил)", callback_data="screen_heal")],
        [InlineKeyboardButton(text="👑 Вожаки", callback_data="screen_npc")],
        [InlineKeyboardButton(text="🛡 Экипировка", callback_data="inv_gear_menu")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="menu")],
    ], cols=2))


@router.callback_query(F.data == "screen_buy_companion")
async def cb_buy_companion(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    comps = balance.get("companions", [])
    lines = ["🛒 <b>НАЙМ БОЕВЫХ КОТОВ</b>", _wallet_line(sd), ""]
    buttons = []
    for c in comps:
        owned = _owned_count(sd, c["id"])
        owned_tag = f" (×{owned})" if owned else ""
        base_power = sum(c.get("stats", {}).values())
        price = _companion_price_label(c)
        mark = "✅" if _can_afford_companion(sd, c, 1) else "❌"
        passive = c.get("passive_fish_per_hour", 0)
        passive_tag = f" | 📈 +{passive} 🐟/ч" if passive else ""
        desc = c.get("desc", "")
        lines.append(
            f"{c.get('image', '🐱')} <b>{esc(c.get('name', ''))}</b>{owned_tag} — <b>{price}</b> | 💪 +{base_power}{passive_tag}\n"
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
    passive = tpl.get("passive_fish_per_hour", 0)
    passive_line = f" | 📈 Пассив: +{passive} 🐟/ч за шт." if passive else ""
    text = (
        f"{tpl.get('image', '🐱')} <b>{esc(tpl.get('name', ''))}</b>\n"
        f"<i>{esc(tpl.get('desc', ''))}</i>\n"
        f"💪 Сила за 1: +{base_power}{passive_line} | В отряде: ×{owned}\n\n"
        f"{_wallet_line(sd)}\n\nВыберите количество:"
    )
    buttons = []
    for qty in (1, 3, 5, 10):
        mark = "✅" if _can_afford_companion(sd, tpl, qty) else "❌"
        buttons.append([InlineKeyboardButton(
            text=f"{mark} ×{qty} (+{base_power * qty} 💪 • {_companion_price_label(tpl, qty)})",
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
        f"✅ Нанято: {tpl.get('image', '🐱')} <b>{esc(tpl.get('name', ''))}</b> ×{qty} (в отряде ×{new_cnt})\n\n{_wallet_line(sd)}",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="🛒 Нанять ещё", callback_data=f"buy_companion_pick_{cat_id}")],
            [InlineKeyboardButton(text="🐱 К отряду", callback_data="screen_companions")],
        ]),
    )


@router.callback_query(F.data == "screen_heal")
async def cb_heal(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    cats = ([sd.get("owner_cat")] if sd.get("owner_cat") else []) + sd.get("companions", [])
    wounded = [c for c in cats if c and (c.get("wounded") or c.get("hp", 0) < c.get("max_hp", 0))]
    if not wounded:
        await save_player_state(db_session, callback.from_user.id, state, sd)
        await send_screen(callback, "🟢 Все коты в отряде здоровы!", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")]
        ]))
        return
    foods = balance.get("foods", [])
    total_whiskers = sum(_min_whiskers_for_cat(c, foods) for c in wounded)
    text = (
        "💊 <b>ЛЕЧЕНИЕ КОТОВ</b> (за 🩹 Хилки)\n"
        + _wallet_line(sd)
        + "\n\n"
        + "\n".join(
            f"{c.get('image', '🐱')} {esc(c.get('name', ''))}{'' if c.get('is_owner') else ' ×' + str(max(1, int(c.get('count', 1))))} — ❤️ {int(c.get('hp', 0))}/{c.get('max_hp', 0)}"
            for c in wounded
        )
        + "\n\nВыберите лечение:"
    )
    buttons = [
        [InlineKeyboardButton(
            text=f"{'✅' if sd.get('whiskers', 0) >= total_whiskers else '❌'} 🩹 Вылечить всех ({total_whiskers} 🩹)",
            callback_data="heal_all_apply",
        )]
    ]
    for f in foods:
        w_cost = int(f.get("cost_whiskers", 1))
        hp_val = int(f.get("heal_hp", 20))
        mark = "✅" if sd.get("whiskers", 0) >= w_cost else "❌"
        buttons.append([InlineKeyboardButton(
            text=f"{mark} {f.get('name', '')} ({w_cost} 🩹 → +{hp_val} ❤️)",
            callback_data=f"heal_food_{f.get('id')}",
        )])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")])
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, text, keyboard=build_keyboard(buttons))


@router.callback_query(F.data == "heal_all_apply")
async def cb_heal_all(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    cats = ([sd.get("owner_cat")] if sd.get("owner_cat") else []) + sd.get("companions", [])
    wounded = [c for c in cats if c and (c.get("wounded") or c.get("hp", 0) < c.get("max_hp", 0))]
    if not wounded:
        await cb_heal(callback, state, balance, db_session)
        return
    foods = balance.get("foods", [])
    total_cost = sum(_min_whiskers_for_cat(c, foods) for c in wounded)
    if sd.get("whiskers", 0) < total_cost:
        await callback.answer(f"Недостаточно 🩹 Хилок! Нужно {total_cost}, у вас {sd.get('whiskers', 0)}.", show_alert=True)
        return
    for c in wounded:
        c["hp"] = int(c.get("max_hp", 100))
        c["wounded"] = False
        c["wound_ends_at"] = None
    sd["whiskers"] = max(0, sd.get("whiskers", 0) - total_cost)
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(
        callback,
        f"✅ Вылечено котов: <b>{len(wounded)}</b> за <b>{total_cost} 🩹</b>!\n\n{_wallet_line(sd)}",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="🐱 К отряду", callback_data="screen_companions")],
        ]),
    )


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
    w_cost = int(food.get("cost_whiskers", 1))
    if sd.get("whiskers", 0) < w_cost:
        await callback.answer(f"Недостаточно 🩹 Хилок! Нужно {w_cost}.", show_alert=True)
        return
    text = f"💊 <b>{esc(food.get('name', ''))}</b> ({w_cost} 🩹 → +{food.get('heal_hp', 20)} ❤️)\n{_wallet_line(sd)}\n\nВыберите кота:"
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
    w_cost = int(food.get("cost_whiskers", 1))
    if sd.get("whiskers", 0) < w_cost:
        await send_screen(callback, f"Недостаточно 🩹 Хилок (нужно {w_cost}, есть {sd.get('whiskers', 0)}).", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_heal")]
        ]))
        return
    res = heal_cat(sd, cat, food, w_cost)
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(
        callback,
        f"✅ {esc(cat.get('name', ''))}: +{res.get('hpRestored', 0)} ❤️ (теперь {res.get('newHp')}/{cat.get('max_hp', 100)}, потрачено {w_cost} 🩹)\n\n{_wallet_line(sd)}",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="💊 Лечить ещё", callback_data="screen_heal")],
            [InlineKeyboardButton(text="🐱 К отряду", callback_data="screen_companions")],
        ]),
    )


@router.callback_query(F.data == "screen_gear")
async def cb_gear(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    text = f"🎒 <b>ЭКИПИРОВКА</b> (в разработке — см. лор DECISIONS.md)\n{_wallet_line(sd)}\n\n"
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
