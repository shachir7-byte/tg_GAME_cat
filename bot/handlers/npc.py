from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.timers import calc_npc_capacity, calc_energy_cap
from bot.engine.economy import hire_npc, fire_npc
from bot.engine.persistence import load_player_state, save_player_state

router = Router()


def _npc_effect_text(npc: dict) -> str:
    if npc.get("desc"):
        return npc["desc"]
    parts = []
    if npc.get("bonus_str"):
        parts.append(f"+{npc['bonus_str']} к силе отряда")
    if npc.get("bonus_loot_pct"):
        parts.append(f"+{npc['bonus_loot_pct']}% к луту")
    if npc.get("bonus_energy_cap"):
        parts.append(f"+{npc['bonus_energy_cap']} макс. ⚡")
    if npc.get("bonus_sell_pct"):
        parts.append(f"+{npc['bonus_sell_pct']}% к продаже лута")
    if npc.get("bonus_xp_pct"):
        parts.append(f"+{npc['bonus_xp_pct']}% XP в вылазках")
    if npc.get("bonus_passive_fish"):
        parts.append(f"+{npc['bonus_passive_fish']} 🐟/ч пассивно")
    if npc.get("bonus_luck_flat"):
        parts.append(f"+{npc['bonus_luck_flat']} к удаче отряда")
    if npc.get("secret_room_chance"):
        parts.append(f"{int(npc['secret_room_chance'] * 100)}% шанс тайной комнаты")
    if npc.get("temp_npc_chance"):
        parts.append(f"{int(npc['temp_npc_chance'] * 100)}% шанс временного вожака")
    return ", ".join(parts) or "Постоянный бафф города"


@router.callback_query(F.data == "screen_npc")
async def cb_npc(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    cap = calc_npc_capacity(sd, balance)
    hired = sd.get("npc_hired", [])
    lines = [
        "👑 <b>ВОЖАКИ ГОРОДА</b>",
        f"💰 <b>Баланс:</b> 🐟 {sd.get('fish', 0)} | Слоты (по уровню): {len(hired)}/{cap}",
        "",
    ]
    if hired:
        lines.append("<b>Активные вожаки:</b>")
        for n in hired:
            lines.append(
                f"{n.get('image', '🐱')} <b>{esc(n.get('name', ''))}</b>\n"
                f"   <i>({esc(_npc_effect_text(n))})</i>"
            )
    else:
        lines.append("Вожаки пока не выбраны.")
    lines.append("\n<i>💡 Вожаки без зарплаты — дают постоянные бонусы до месячного вайпа. Новые слоты открываются с уровнем.</i>")
    buttons = [[InlineKeyboardButton(text="➕ Выбрать вожака", callback_data="screen_hire_npc")]]
    if hired:
        buttons.append([InlineKeyboardButton(text="🔄 Убрать / сменить вожака", callback_data="screen_fire_npc")])
    buttons.append([InlineKeyboardButton(text="◀️ К котам", callback_data="screen_companions")])
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard(buttons))


@router.callback_query(F.data == "screen_hire_npc")
async def cb_hire_npc(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    cap = calc_npc_capacity(sd, balance)
    hired = sd.get("npc_hired", [])
    if len(hired) >= cap:
        await send_screen(callback, f"Все слоты вожаков заняты ({len(hired)}/{cap}). Можно убрать одного и выбрать другого.", keyboard=build_keyboard([
            [InlineKeyboardButton(text="🔄 Убрать вожака", callback_data="screen_fire_npc")],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_npc")],
        ]))
        return
    taken_ids = {n.get("template_id") for n in hired}
    avail = [n for n in balance.get("npc_types", []) if n["id"] not in taken_ids]
    if not avail:
        await send_screen(callback, "Все доступные вожаки уже в вашей команде!", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_npc")]
        ]))
        return
    lines = [
        "👑 <b>ВЫБОР ВОЖАКА</b>",
        f"💰 <b>Баланс:</b> 🐟 {sd.get('fish', 0)} | Слоты: {len(hired)}/{cap}",
        "",
    ]
    buttons = []
    for n in avail:
        mark = "✅" if sd.get("fish", 0) >= n.get("hire_cost", 0) else "❌"
        lines.append(
            f"{n.get('image', '🐱')} <b>{esc(n.get('name', ''))}</b> — {n.get('hire_cost', 0)} 🐟\n"
            f"   <i>({esc(_npc_effect_text(n))})</i>"
        )
        buttons.append([InlineKeyboardButton(
            text=f"{mark} {n.get('image', '🐱')} {n.get('name', '')} ({n.get('hire_cost', 0)} 🐟)",
            callback_data=f"hire_npc_{n.get('id')}",
        )])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="screen_npc")])
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard(buttons))


@router.callback_query(F.data.startswith("hire_npc_"))
async def cb_hire_npc_apply(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    npc_id = callback.data.split("_", 2)[2]
    tpl = next((n for n in balance.get("npc_types", []) if n["id"] == npc_id), None)
    if not tpl:
        await callback.answer("Вожак не найден")
        return
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    res = hire_npc(sd, npc_id, tpl, balance)
    if not res.get("ok"):
        await send_screen(callback, f"❌ {esc(res.get('error', 'Ошибка'))}\n\n💰 Баланс: 🐟 {sd.get('fish', 0)}", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_hire_npc")]
        ]))
        return
    sd["energy_cap"] = calc_energy_cap(sd, balance)
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(
        callback,
        f"✅ Выбран вожак {tpl.get('image', '🐱')} <b>{esc(tpl.get('name', ''))}</b>!\n<i>({esc(_npc_effect_text(tpl))})</i>\n\n💰 Баланс: 🐟 {sd.get('fish', 0)}",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ К вожакам", callback_data="screen_npc")]
        ]),
    )


@router.callback_query(F.data == "screen_fire_npc")
async def cb_fire_npc(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    hired = sd.get("npc_hired", [])
    if not hired:
        await cb_npc(callback, state, balance, db_session)
        return
    await send_screen(
        callback,
        "🔄 Выберите вожака, которого хотите убрать (слот освободится):",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text=f"🗑 {n.get('image', '🐱')} {n.get('name', '')}", callback_data=f"fire_npc_{n.get('id')}")]
            for n in hired
        ] + [[InlineKeyboardButton(text="◀️ Назад", callback_data="screen_npc")]]),
    )


@router.callback_query(F.data.startswith("fire_npc_"))
async def cb_fire_npc_apply(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    npc_id = callback.data.split("_", 2)[2]
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    res = fire_npc(sd, npc_id)
    if res.get("ok"):
        sd["energy_cap"] = calc_energy_cap(sd, balance)
        sd["energy"] = min(sd.get("energy", 0), sd["energy_cap"])
        await save_player_state(db_session, callback.from_user.id, state, sd)
    await cb_npc(callback, state, balance, db_session)
