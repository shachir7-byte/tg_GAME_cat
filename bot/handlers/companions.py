from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext
from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen
from bot.engine.timers import sync_state, get_effective_stats
from bot.engine.economy import heal_cat
from bot.engine.state import create_companion
from bot.handlers.menu import show_main_menu

router = Router()


@router.callback_query(F.data == "screen_companions")
async def cb_companions(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    data = await state.get_data()
    sd = data.get("state_data") or {}
    sync_state(sd, __import__("time").time() * 1000, balance)
    o = sd.get("owner_cat")
    cs = [c for c in sd.get("companions", []) if c.get("alive")]
    text = "Ваши коты:\n\n"
    if o:
        text += f"{o.get('image', '🐱')} <b>{o.get('name', '')}</b> — Хозяин (неумирающий)\nHP {o.get('hp', 0)}/{o.get('max_hp', 0)} | Усталость {o.get('fatigue', 0)}%\n"
    for c in cs:
        st = " РАНЕН" if c.get("wounded") else (" УСТАЛ" if c.get("fatigue", 0) >= 80 else "")
        text += f"{c.get('image', '🐱')} <b>{c.get('name', '')}</b> [{c.get('rarity', '')}] Lvl {c.get('level', 1)}{st}\nHP {c.get('hp', 0)}/{c.get('max_hp', 0)} | Усталость {c.get('fatigue', 0)}%\n"
    await state.update_data(state_data=sd)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="🛒 Нанять компаньона", callback_data="screen_buy_companion")],
        [InlineKeyboardButton(text="🩹 Лечить котов", callback_data="screen_heal")],
        [InlineKeyboardButton(text="🎒 Экипировка", callback_data="screen_gear")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="menu")],
    ]))


@router.callback_query(F.data == "screen_buy_companion")
async def cb_buy_companion(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    data = await state.get_data()
    sd = data.get("state_data") or {}
    av = [c for c in balance.get("companions", [])
          if not any(x.get("template_id") == c["id"] for x in sd.get("companions", []))
          and c["id"] != (sd.get("owner_cat") or {}).get("template_id")
          and sd.get("fish", 0) >= c.get("cost_fish", 0)]
    if not av:
        await send_screen(callback, "Нет доступных котов или недостаточно 🐟.", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")]
        ]))
        return
    text = "Найм:\n" + "\n".join(f"{c.get('image', '🐱')} <b>{c.get('name', '')}</b> [{c.get('rarity', '')}] — {c.get('cost_fish', 0)} 🐟" for c in av)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text=f"{c.get('image', '🐱')} {c.get('name', '')} ({c.get('cost_fish', 0)} 🐟)", callback_data=f"buy_companion_{c.get('id')}")]
        for c in av
    ] + [[InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")]]))
    await state.update_data(state_data=sd)


@router.callback_query(F.data.startswith("buy_companion_"))
async def cb_buy_companion_apply(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    cat_id = callback.data.split("_", 2)[2]
    tpl = next((c for c in balance.get("companions", []) if c["id"] == cat_id), None)
    data = await state.get_data()
    sd = data.get("state_data") or {}
    if not tpl or sd.get("fish", 0) < tpl.get("cost_fish", 0):
        await callback.answer("Недостаточно средств")
        return
    sd["fish"] -= tpl.get("cost_fish", 0)
    sd.setdefault("companions", []).append(create_companion(tpl))
    await state.update_data(state_data=sd)
    await send_screen(callback, f"{tpl.get('name', '')} присоединился к отряду!", keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")]
    ]))


@router.callback_query(F.data == "screen_heal")
async def cb_heal(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    data = await state.get_data()
    sd = data.get("state_data") or {}
    sync_state(sd, __import__("time").time() * 1000, balance)
    wounded = [c for c in ([sd.get("owner_cat")] if sd.get("owner_cat") else []) + sd.get("companions", []) if c and (c.get("wounded") or c.get("hp", 0) < c.get("max_hp", 0))]
    if not wounded:
        await send_screen(callback, "Все коты здоровы!", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")]
        ]))
        return
    text = "Коты для лечения:\n\n" + "\n".join(f"{c.get('image', '🐱')} {c.get('name', '')} — HP {c.get('hp', 0)}/{c.get('max_hp', 0)}" for c in wounded)
    await send_screen(callback, text + "\n\nВыберите корм:", keyboard=build_keyboard([
        [InlineKeyboardButton(text=f"{f.get('name', '')} ({f.get('cost_fish', 0)} 🐟 / {f.get('cost_scrap', 0)} 🧶) ×{f.get('mult', 1)}", callback_data=f"heal_food_{f.get('id')}", disabled=sd.get("fish", 0) < f.get("cost_fish", 0) or sd.get("scrap", 0) < f.get("cost_scrap", 0))]
        for f in balance.get("foods", [])
    ] + [[InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")]]))
    await state.update_data(state_data=sd)


@router.callback_query(F.data.startswith("heal_food_"))
async def cb_heal_food(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    food_id = callback.data.split("_", 2)[2]
    food = next((f for f in balance.get("foods", []) if f["id"] == food_id), None)
    data = await state.get_data()
    sd = data.get("state_data") or {}
    wounded = [c for c in ([sd.get("owner_cat")] if sd.get("owner_cat") else []) + sd.get("companions", []) if c and c.get("hp", 0) < c.get("max_hp", 0)]
    if not food or not wounded:
        await callback.answer("Неверные данные")
        return
    text = f"Лечение {food.get('name', '')} (×{food.get('mult', 1)}). Выберите кота:"
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text=f"{c.get('image', '🐱')} {c.get('name', '')} (HP {c.get('hp', 0)}/{c.get('max_hp', 0)})", callback_data=f"heal_apply_{food_id}:{c.get('id')}")]
        for c in wounded
    ] + [[InlineKeyboardButton(text="◀️ Назад", callback_data="screen_heal")]]))
    await state.update_data(state_data=sd)


@router.callback_query(F.data.startswith("heal_apply_"))
async def cb_heal_apply(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    payload = callback.data.split("_", 2)[2]
    food_id, cat_id = payload.split(":", 1)
    food = next((f for f in balance.get("foods", []) if f["id"] == food_id), None)
    data = await state.get_data()
    sd = data.get("state_data") or {}
    cat = next((c for c in ([sd.get("owner_cat")] if sd.get("owner_cat") else []) + sd.get("companions", []) if c and c.get("id") == cat_id), None)
    if not cat or not food:
        await callback.answer("Неверные данные")
        return
    need = cat.get("max_hp", 0) - cat.get("hp", 0)
    hp_per = balance.get("heal_formula", {}).get("hp_per_whisker", 10) * food.get("mult", 1)
    w = max(1, int(__import__("math").ceil(need / hp_per)))
    if sd.get("whiskers", 0) < w:
        await send_screen(callback, "Недостаточно ✂️ Усов.", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_heal")]
        ]))
        return
    res = heal_cat(sd, cat, food, w)
    await state.update_data(state_data=sd)
    await send_screen(callback, f"{cat.get('name', '')} исцелён на {res.get('hpRestored', 0)} HP!", keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_heal")]
    ]))


@router.callback_query(F.data == "screen_gear")
async def cb_gear(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    data = await state.get_data()
    sd = data.get("state_data") or {}
    text = "Экипировка (1 слот на кота):\n\n"
    for g in balance.get("gear", []):
        text += f"{g.get('image', '')} {g.get('name', '')} — {g.get('cost_fish', 0)} 🐟"
        b = []
        if g.get("bonus_str"): b.append(f"+{g['bonus_str']} СИЛ")
        if g.get("bonus_lck"): b.append(f"+{g['bonus_lck']} УДЧ")
        if g.get("bonus_agi"): b.append(f"+{g['bonus_agi']} ЛОВ")
        if g.get("bonus_end"): b.append(f"+{g['bonus_end']} ВЫН")
        if g.get("bonus_ins"): b.append(f"+{g['bonus_ins']} ИНТ")
        if b:
            text += f" ({', '.join(b)})"
        text += "\n"
    await state.update_data(state_data=sd)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")]
    ]))
