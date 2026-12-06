import asyncio
from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.timers import get_effective_stats
from bot.engine.raid import run_raid
from bot.engine.economy import pay_salaries
from bot.engine.persistence import load_player_state, save_player_state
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


@router.callback_query(F.data.startswith("raid_confirm_"))
async def cb_raid_confirm_loc(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    loc_id = callback.data.split("_", 2)[2]
    loc = next((l for l in balance.get("locations", []) if l.get("id") == loc_id), None)
    if not loc:
        await show_main_menu(callback, state, balance, db_session)
        return
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    team = []
    if sd.get("owner_cat"):
        team.append(sd["owner_cat"])
    for c in sd.get("companions", []):
        if c.get("alive"):
            team.append(c)
    tp = _team_power(team, sd, balance)
    text = (
        f"<b>{esc(loc.get('name', ''))}</b>\n"
        f"{'⚠️' * loc.get('danger', 0)}{' ВАЙП' if loc.get('wipe') else ''}\n"
        f"⏱ {loc.get('time_min')} мин | ⚡ {loc.get('energy_cost')}\n"
        f"Добыча: {loc.get('fish_min')}–{loc.get('fish_max')} 🐟\n"
        f"Команда: {esc(', '.join(c.get('name', '') for c in team)) or '—'}\n"
        f"Сила: {int(tp)} | Энергия: {int(sd.get('energy', 0))}/{sd.get('energy_cap', 100)}"
    )
    if sd.get("energy", 0) < loc.get("energy_cost", 0):
        text += "\n❌ Нет энергии"
    buttons = []
    if team and sd.get("energy", 0) >= loc.get("energy_cost", 0):
        buttons.append([InlineKeyboardButton(text="▶️ Начать вылазку", callback_data=f"raid_start_{loc_id}")])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="screen_locations")])
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, text, keyboard=build_keyboard(buttons))


@router.callback_query(F.data.startswith("raid_start_"))
async def cb_raid_start(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    loc_id = callback.data.split("_", 2)[2]
    loc = next((l for l in balance.get("locations", []) if l.get("id") == loc_id), None)
    if not loc:
        await show_main_menu(callback, state, balance, db_session)
        return
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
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
        await send_screen(callback, "В отряде нет котов!", keyboard=build_keyboard([
            [InlineKeyboardButton(text="🏠 Меню", callback_data="menu")]
        ]))
        return
    pay_salaries(sd, balance)
    result = run_raid(sd, loc, team, balance)
    await save_player_state(db_session, callback.from_user.id, state, sd)
    if not result.get("wiped"):
        await send_screen(callback, "🐾 Вылазка началась...", keyboard=None)
        await asyncio.sleep(1.5)
    await _show_result(callback, result, balance)


async def _show_result(callback: CallbackQuery, result: dict, balance: dict):
    if result.get("wiped"):
        text = (
            f"☠️ <b>ВАЙП!</b>\n{esc(result.get('wipeReason', ''))}\n"
            f"Хозяин выжил{' (оберег сработал)' if result.get('usedNineLives') else ''}.\n"
            f"Лут и XP потеряны.\n"
            f"Компенсация {balance.get('game', {}).get('wipe_compensation_percent', 20)}% в 🌿"
        )
        if result.get("lostCompanions"):
            text += f"\nПотеряны: {esc(', '.join(c.get('name', '') for c in result['lostCompanions']))}"
    else:
        log_lines = "\n".join(esc(line) for line in result.get("log", []))
        loot_str = ", ".join(f"{l.get('image', '')} {esc(l.get('name', ''))}" for l in result.get("loot", [])) or "пусто"
        text = (
            f"✅ <b>Вылазка завершена!</b>\n\n"
            f"{log_lines}\n\n"
            f"🐟 +{result.get('fishGained', 0)} | ⭐ +{result.get('xpGained', 0)} XP\n"
            f"Лут: {loot_str}"
        )
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_locations")],
        [InlineKeyboardButton(text="🏠 Меню", callback_data="menu")],
    ]))
