import math
import time
from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.economy import heal_cat
from bot.engine.state import create_companion
from bot.engine.persistence import load_player_state, save_player_state

router = Router()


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
    if sd.get("fish", 0) < food.get("cost_fish", 0):
        return False
    if sd.get("scrap", 0) < food.get("cost_scrap", 0):
        return False
    if sd.get("catnip", 0) < food.get("cost_catnip", 0):
        return False
    return True


def _can_afford_companion(sd: dict, comp: dict) -> bool:
    if sd.get("fish", 0) < comp.get("cost_fish", 0):
        return False
    if sd.get("catnip", 0) < comp.get("cost_catnip", 0):
        return False
    return True


def _companion_price_label(comp: dict) -> str:
    if comp.get("cost_catnip"):
        return f"{comp['cost_catnip']} 🌿"
    return f"{comp.get('cost_fish', 0)} 🐟"


@router.callback_query(F.data == "screen_companions")
async def cb_companions(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    o = sd.get("owner_cat")
    cs = [c for c in sd.get("companions", []) if c.get("alive")]
    text = "Ваши коты:\n\n"
    if o:
        st = " РАНЕН" if o.get("wounded") else (" УСТАЛ" if o.get("fatigue", 0) >= 80 else "")
        text += f"{o.get('image', '🐱')} <b>{esc(o.get('name', ''))}</b> — Хозяин (неумирающий){st}\nHP {int(o.get('hp', 0))}/{o.get('max_hp', 0)} | Усталость {int(o.get('fatigue', 0))}%\n"
    for c in cs:
        st = " РАНЕН" if c.get("wounded") else (" УСТАЛ" if c.get("fatigue", 0) >= 80 else "")
        text += f"{c.get('image', '🐱')} <b>{esc(c.get('name', ''))}</b> [{esc(c.get('rarity', ''))}] Lvl {c.get('level', 1)}{st}\nHP {int(c.get('hp', 0))}/{c.get('max_hp', 0)} | Усталость {int(c.get('fatigue', 0))}%\n"
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="🛒 Нанять компаньона", callback_data="screen_buy_companion")],
        [InlineKeyboardButton(text="🩹 Лечить котов", callback_data="screen_heal")],
        [InlineKeyboardButton(text="🎒 Экипировка", callback_data="screen_gear")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="menu")],
    ]))


@router.callback_query(F.data == "screen_buy_companion")
async def cb_buy_companion(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    av = [
        c for c in balance.get("companions", [])
        if not any(x.get("template_id") == c["id"] for x in sd.get("companions", []))
        and c["id"] != (sd.get("owner_cat") or {}).get("template_id")
        and _can_afford_companion(sd, c)
    ]
    if not av:
        await send_screen(callback, "Нет доступных котов или недостаточно 🐟 / 🌿.", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")]
        ]))
        return
    text = "Найм:\n" + "\n".join(
        f"{c.get('image', '🐱')} <b>{esc(c.get('name', ''))}</b> [{esc(c.get('rarity', ''))}] — {_companion_price_label(c)}"
        for c in av
    )
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(
            text=f"{c.get('image', '🐱')} {c.get('name', '')} ({_companion_price_label(c)})",
            callback_data=f"buy_companion_{c.get('id')}",
        )]
        for c in av
    ] + [[InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")]]))


@router.callback_query(F.data.startswith("buy_companion_"))
async def cb_buy_companion_apply(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    cat_id = callback.data.split("_", 2)[2]
    tpl = next((c for c in balance.get("companions", []) if c["id"] == cat_id), None)
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    if not tpl or not _can_afford_companion(sd, tpl):
        await callback.answer("Недостаточно средств", show_alert=True)
        return
    if any(x.get("template_id") == cat_id for x in sd.get("companions", [])):
        await callback.answer("Этот кот уже в отряде", show_alert=True)
        return
    sd["fish"] -= tpl.get("cost_fish", 0)
    sd["catnip"] -= tpl.get("cost_catnip", 0)
    sd.setdefault("companions", []).append(create_companion(tpl))
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, f"{esc(tpl.get('name', ''))} присоединился к отряду!", keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")]
    ]))


@router.callback_query(F.data == "screen_heal")
async def cb_heal(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    cats = ([sd.get("owner_cat")] if sd.get("owner_cat") else []) + sd.get("companions", [])
    wounded = [c for c in cats if c and (c.get("wounded") or c.get("hp", 0) < c.get("max_hp", 0))]
    if not wounded:
        await save_player_state(db_session, callback.from_user.id, state, sd)
        await send_screen(callback, "Все коты здоровы!", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_companions")]
        ]))
        return
    text = (
        "Коты для лечения:\n\n"
        + "\n".join(f"{c.get('image', '🐱')} {esc(c.get('name', ''))} — HP {int(c.get('hp', 0))}/{c.get('max_hp', 0)}" for c in wounded)
        + f"\n\n✂️ Усы: {sd.get('whiskers', 0)}\nВыберите корм:"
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
    text = f"Лечение: <b>{esc(food.get('name', ''))}</b> (×{food.get('mult', 1)}). Выберите кота:"
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(
            text=f"{c.get('image', '🐱')} {c.get('name', '')} (HP {int(c.get('hp', 0))}/{c.get('max_hp', 0)})",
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
    await send_screen(callback, f"{esc(cat.get('name', ''))} исцелён (+{res.get('hpRestored', 0)} HP, потрачено {w} ✂️)!", keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_heal")]
    ]))


@router.callback_query(F.data == "screen_gear")
async def cb_gear(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    text = "Экипировка (1 слот на кота):\n\n"
    for g in balance.get("gear", []):
        text += f"{g.get('image', '')} {esc(g.get('name', ''))} — {g.get('cost_fish', 0)} 🐟"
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
