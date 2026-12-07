from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.timers import calc_npc_capacity, calc_energy_cap
from bot.engine.economy import hire_npc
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
    if npc.get("secret_room_chance"):
        parts.append(f"{int(npc['secret_room_chance'] * 100)}% шанс тайной комнаты")
    if npc.get("temp_npc_chance"):
        parts.append(f"{int(npc['temp_npc_chance'] * 100)}% шанс временного НПС")
    return ", ".join(parts) or "Помощник города"


@router.callback_query(F.data == "screen_npc")
async def cb_npc(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    total_salary = sum(n.get("salary_per_day", 0) for n in sd.get("npc_hired", []) if not n.get("on_leave"))
    per_hour = balance.get("game", {}).get("passive_income_per_hour", 24)
    lines = [
        "👥 <b>НПС-КОТЫ ГОРОДА</b>",
        f"💰 <b>Баланс:</b> 🐟 {sd.get('fish', 0)} | 📈 Пассив города: +{per_hour * 24} 🐟/день",
        "",
    ]
    if sd.get("npc_hired"):
        lines.append("<b>Нанятые работники:</b>")
        for n in sd["npc_hired"]:
            st = f" (😴 отгул, долг {n.get('debt', 0)} 🐟)" if n.get("on_leave") else ""
            lines.append(
                f"{n.get('image', '🐱')} <b>{esc(n.get('name', ''))}</b> — зарплата {n.get('salary_per_day', 0)} 🐟/день{st}\n"
                f"   <i>({esc(_npc_effect_text(n))})</i>"
            )
    else:
        lines.append("Никто не нанят.")
    cap = calc_npc_capacity(sd, balance)
    cur = len([n for n in sd.get("npc_hired", []) if not n.get("on_leave")])
    lines.append(f"\n📌 Слоты: {cur}/{cap} | Суммарная зарплата: {total_salary} 🐟/день")
    lines.append("<i>💡 Зарплата списывается раз в 24 ч из пассивного дохода города; если 🐟 не хватает — НПС уходит в отгул.</i>")
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard([
        [InlineKeyboardButton(text="👷 Нанять НПС", callback_data="screen_hire_npc")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="menu")],
    ]))


@router.callback_query(F.data == "screen_hire_npc")
async def cb_hire_npc(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    cap = calc_npc_capacity(sd, balance)
    cur = len([n for n in sd.get("npc_hired", []) if not n.get("on_leave")])
    if cur >= cap:
        await send_screen(callback, f"Нет свободных слотов НПС ({cur}/{cap}).", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_npc")]
        ]))
        return
    lines = [
        "👷 <b>НАЙМ НПС</b>",
        f"💰 <b>Баланс:</b> 🐟 {sd.get('fish', 0)} | Слоты: {cur}/{cap}",
        "",
    ]
    buttons = []
    for n in balance.get("npc_types", []):
        mark = "✅" if sd.get("fish", 0) >= n.get("hire_cost", 0) else "❌"
        lines.append(
            f"{n.get('image', '🐱')} <b>{esc(n.get('name', ''))}</b> — найм {n.get('hire_cost', 0)} 🐟, з/п {n.get('salary_per_day', 0)} 🐟/день\n"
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
        await callback.answer("НПС не найден")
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
        f"✅ Нанят {tpl.get('image', '🐱')} <b>{esc(tpl.get('name', ''))}</b>!\n<i>({esc(_npc_effect_text(tpl))})</i>\n\n💰 Баланс: 🐟 {sd.get('fish', 0)}",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_npc")]
        ]),
    )
