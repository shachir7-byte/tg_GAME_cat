from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.timers import calc_npc_capacity, calc_energy_cap
from bot.engine.economy import hire_npc
from bot.engine.persistence import load_player_state, save_player_state

router = Router()


@router.callback_query(F.data == "screen_npc")
async def cb_npc(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    text = "Нанятые НПС:\n\n"
    if sd.get("npc_hired"):
        for n in sd["npc_hired"]:
            st = f" (отгул, долг {n.get('debt', 0)} 🐟)" if n.get("on_leave") else ""
            text += f"{n.get('image', '🐱')} <b>{esc(n.get('name', ''))}</b> — зарплата {n.get('salary_per_day', 0)} 🐟/день{st}\n"
    else:
        text += "Никто не нанят.\n"
    cap = calc_npc_capacity(sd, balance)
    cur = len([n for n in sd.get("npc_hired", []) if not n.get("on_leave")])
    text += f"\nСлоты: {cur}/{cap}"
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, text, keyboard=build_keyboard([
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
    text = "Нанять НПС:\n\n" + "\n".join(
        f"{n.get('image', '🐱')} <b>{esc(n.get('name', ''))}</b> — найм {n.get('hire_cost', 0)} 🐟, зарплата {n.get('salary_per_day', 0)} 🐟/день"
        for n in balance.get("npc_types", [])
    )
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text=f"{n.get('image', '🐱')} {n.get('name', '')} ({n.get('hire_cost', 0)} 🐟)", callback_data=f"hire_npc_{n.get('id')}")]
        for n in balance.get("npc_types", [])
    ] + [[InlineKeyboardButton(text="◀️ Назад", callback_data="screen_npc")]]))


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
        await send_screen(callback, res.get("error", "Ошибка"), keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_hire_npc")]
        ]))
        return
    sd["energy_cap"] = calc_energy_cap(sd, balance)
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, f"Нанят {esc(tpl.get('name', ''))}!", keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_npc")]
    ]))
