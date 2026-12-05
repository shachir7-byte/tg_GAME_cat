import asyncio
import random
from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext
from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen
from bot.engine.timers import sync_state, get_effective_stats
from bot.engine.raid import run_raid, generate_rooms
from bot.engine.economy import pay_salaries
from bot.handlers.menu import show_main_menu

router = Router()


def _team_power(team, state, balance):
    p = 0.0
    for c in team:
        st = get_effective_stats(c, balance)
        p += st["str"] + st["agi"] + st["end"] + st["lck"] + st["ins"]
    club = state.get("club")
    if club and club.get("bonus_type") == "str":
        p *= 1 + club.get("bonus_value", 0) / 100
    for n in state.get("npc_hired", []):
        if not n.get("on_leave"):
            p += n.get("bonus_str", 0)
    return p


@router.callback_query(F.data == "raid_confirm")
async def cb_raid_confirm(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    await callback.answer("Выберите локацию")
    return


@router.callback_query(F.data.startswith("raid_confirm_"))
async def cb_raid_confirm_loc(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    loc_id = callback.data.split("_", 2)[2]
    loc = next((l for l in balance.get("locations", []) if l.get("id") == loc_id), None)
    if not loc:
        await show_main_menu(callback, state, balance, db_session)
        return
    data = await state.get_data()
    sd = data.get("state_data") or {}
    sync_state(sd, __import__("time").time() * 1000, balance)
    team = []
    if sd.get("owner_cat"):
        team.append(sd["owner_cat"])
    for c in sd.get("companions", []):
        if c.get("alive"):
            team.append(c)
    tp = _team_power(team, sd, balance)
    text = (
        f"{loc.get('name')}\n"
        f"{'⚠️' * loc.get('danger', 0)}{' ВАЙП' if loc.get('wipe') else ''}\n"
        f"⏱{loc.get('time_min')}мин ⚡{loc.get('energy_cost')}\n"
        f"{loc.get('fish_min')}–{loc.get('fish_max')} 🐟\n"
        f"Команда: {', '.join(c.get('name', '') for c in team)}\n"
        f"Сила: {int(tp)}"
    )
    if sd.get("energy", 0) < loc.get("energy_cost", 0):
        text += "\n❌ Нет энергии"
    buttons = []
    if sd.get("energy", 0) >= loc.get("energy_cost", 0):
        buttons.append([InlineKeyboardButton(text="▶️ Начать вылазку", callback_data=f"raid_start_{loc_id}")])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="screen_locations")])
    await send_screen(callback, text, keyboard=build_keyboard(buttons))
    await state.update_data(state_data=sd)


@router.callback_query(F.data.startswith("raid_start_"))
async def cb_raid_start(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    loc_id = callback.data.split("_", 2)[2]
    loc = next((l for l in balance.get("locations", []) if l.get("id") == loc_id), None)
    if not loc:
        await show_main_menu(callback, state, balance, db_session)
        return
    data = await state.get_data()
    sd = data.get("state_data") or {}
    sync_state(sd, __import__("time").time() * 1000, balance)
    if sd.get("energy", 0) < loc.get("energy_cost", 0):
        await send_screen(callback, "Недостаточно энергии!", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_locations")]
        ]))
        return
    team = []
    if sd.get("owner_cat"):
        team.append(sd["owner_cat"])
    for c in sd.get("companions", []):
        if c.get("alive"):
            team.append(c)
    if not team:
        await send_screen(callback, "В отряде нет котов!")
        return
    pay_salaries(sd, balance)
    result = run_raid(sd, loc, team, balance)
    await state.update_data(state_data=sd)
    if not result.get("wiped"):
        await send_screen(callback, "🐾 Вылазка началась...", keyboard=None)
        await asyncio.sleep(1.5)
    await _show_result(callback, state, balance, db_session, result)


async def _show_result(callback: CallbackQuery, state: FSMContext, balance: dict, db_session, result: dict):
    if result.get("wiped"):
        text = f"☠️ ВАЙП!\n{result.get('wipeReason', '')}\nХозяин выжил{' (оберег сработал)' if result.get('usedNineLives') else ''}.\nЛут и XP потеряны.\nКомпенсация {balance.get('game', {}).get('wipe_compensation_percent', 20)}% в 🌿"
        if result.get("lostCompanions"):
            text += f"\nПотеряны: {', '.join(c.get('name', '') for c in result['lostCompanions'])}"
    else:
        text = f"✅ Завершено!\n" + "\n".join(result.get("log", [])) + f"\n🐟 {result.get('fishGained', 0)}\n⭐ {result.get('xpGained', 0)}\nЛут: " + (
            ", ".join(f"{l.get('image', '')} {l.get('name', '')}" for l in result.get("loot", [])) or "пусто"
        )
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_locations")],
        [InlineKeyboardButton(text="🏠 Меню", callback_data="menu")],
    ]))
    await state.update_data(state_data=result.get("_state", {}))
