import asyncio
from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.timers import get_effective_stats
from bot.engine.raid import run_raid, calc_tier_max_loss_pct, get_location_tier
from bot.engine.persistence import load_player_state, save_player_state
from bot.handlers.menu import show_main_menu

router = Router()


def _active_team(sd: dict) -> list:
    team = []
    if sd.get("owner_cat"):
        team.append(sd["owner_cat"])
    for c in sd.get("companions", []):
        if c.get("alive") and c.get("hp", 100) > 0:
            team.append(c)
    return team


def _team_power(team, state, balance):
    p = 0.0
    for c in team:
        st = get_effective_stats(c, balance)
        p += st["str"] + st["agi"] + st["end"] + st["lck"] + st["ins"]
    club = state.get("club")
    if club and club.get("bonus_type") == "str":
        p *= 1 + club.get("bonus_value", 0) / 100
    for n in state.get("npc_hired", []):
        p += n.get("bonus_str", 0)
    return p


def _compact_team_text(team: list) -> str:
    if not team:
        return "—"
    parts = []
    for c in team[:6]:
        img = c.get("image", "🐱")
        name = esc(c.get("name", ""))
        cnt = max(1, int(c.get("count", 1)))
        tag = f" ×{cnt}" if (not c.get("is_owner") and cnt > 1) else ""
        parts.append(f"{img} {name}{tag}")
    if len(team) > 6:
        parts.append(f"+ ещё {len(team) - 6}")
    return ", ".join(parts)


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
    team = _active_team(sd)
    tp = _team_power(team, sd, balance)
    cost = loc.get("energy_cost", 1)
    energy = int(sd.get("energy", 0))
    runs = energy // cost if cost > 0 else 0
    tier = get_location_tier(loc)
    max_cap = int(calc_tier_max_loss_pct(tier) * 100)
    risk_badge = f" (до {max_cap}% потерь)" if max_cap > 0 else " (без потерь при поражении)"
    text = (
        f"⚔️ <b>Обычная вылазка: {esc(loc.get('name', ''))}</b>\n"
        f"{'⚠️' * loc.get('danger', 0)}{risk_badge}\n"
        f"⏱ {loc.get('time_min')} мин | ⚡ {cost}\n"
        f"Добыча: {loc.get('fish_min')}–{loc.get('fish_max')} 🐟\n"
        f"Отряд: {_compact_team_text(team)}\n"
        f"💪 Сила: {int(tp)} | ⚡ Энергия: {energy}/{sd.get('energy_cap', 100)}"
    )
    if energy < cost:
        text += "\n❌ Нет энергии"
    buttons = []
    if team and runs >= 1:
        buttons.append([InlineKeyboardButton(text="▶️ Начать вылазку (×1)", callback_data=f"raid_start_{loc_id}")])
        if runs >= 2:
            buttons.append([InlineKeyboardButton(text=f"⚡ Отбегать всю энергию (×{runs})", callback_data=f"raid_burn_all_{loc_id}")])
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
    team = _active_team(sd)
    if not team:
        await send_screen(callback, "В отряде нет боеспособных котов!", keyboard=build_keyboard([
            [InlineKeyboardButton(text="🏠 Меню", callback_data="menu")]
        ]))
        return
    result = run_raid(sd, loc, team, balance)
    await save_player_state(db_session, callback.from_user.id, state, sd)
    if not result.get("wiped"):
        await send_screen(callback, "🐾 Вылазка началась...", keyboard=None)
        await asyncio.sleep(0.8)
    await _show_result(callback, result, balance, sd)


@router.callback_query(F.data.startswith("raid_burn_all_"))
async def cb_raid_burn_all(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    loc_id = callback.data.split("_", 3)[3]
    loc = next((l for l in balance.get("locations", []) if l.get("id") == loc_id), None)
    if not loc:
        await show_main_menu(callback, state, balance, db_session)
        return
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    cost = max(1, int(loc.get("energy_cost", 20)))
    runs_possible = int(sd.get("energy", 0) // cost)
    if runs_possible < 1:
        await send_screen(callback, "Недостаточно энергии!", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_locations")]
        ]))
        return

    total_fish = 0
    total_xp = 0
    total_comp = 0
    all_loot = []
    all_lost = []
    completed = 0
    wiped_res = None

    for _ in range(runs_possible):
        team = _active_team(sd)
        if not team:
            break
        res = run_raid(sd, loc, team, balance)
        completed += 1
        total_comp += int(res.get("catnipComp", 0))
        if res.get("wiped"):
            wiped_res = res
            all_lost.extend(res.get("lostCompanions", []))
            break
        total_fish += res.get("fishGained", 0)
        total_xp += res.get("xpGained", 0)
        all_loot.extend(res.get("loot", []))
        all_lost.extend(res.get("lostCompanions", []))

    await save_player_state(db_session, callback.from_user.id, state, sd)
    from bot.engine.economy import format_stacked_items
    loot_str = format_stacked_items(all_loot, limit=12) if all_loot else "пусто"
    comp_line = f" | 🌿 +{total_comp}" if total_comp > 0 else ""
    lines = [
        f"⚡ <b>Серия обычных вылазок ({completed} из {runs_possible}): {esc(loc.get('name', ''))}</b>",
        f"🐟 +{total_fish} | ⭐ +{total_xp} XP{comp_line}",
        f"🎒 Лут: {loot_str}",
    ]
    if wiped_res:
        reason = wiped_res.get("defeatReason") or wiped_res.get("wipeReason") or "Отряд отступил"
        lines.append(f"\n🛡️ <b>Вылазка #{completed} остановлена поражением!</b> ({esc(reason)})")
    if all_lost:
        lines.append(f"Потери в обычной вылазке: {esc(', '.join(c.get('name', '') for c in all_lost))}")
    lines.append(f"\n⚡ Осталось энергии: <b>{int(sd.get('energy', 0))}/{sd.get('energy_cap', 100)}</b>")
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ К локациям", callback_data="screen_locations")],
        [InlineKeyboardButton(text="🏠 Меню", callback_data="menu")],
    ]))


async def _show_result(callback: CallbackQuery, result: dict, balance: dict, sd: dict):
    energy_line = f"⚡ Энергия: <b>{int(sd.get('energy', 0))}/{sd.get('energy_cap', 100)}</b>"
    outcome = result.get("outcome", "clean_win")
    comp = int(result.get("catnipComp", 0))
    if result.get("wiped"):
        reason = result.get("defeatReason") or result.get("wipeReason") or "Отряд отступил"
        title = "🛡️ <b>Обычная вылазка: отступление</b>" if outcome == "retreat" else "🛡️ <b>Обычная вылазка: поражение</b>"
        text = (
            f"{title}\n{esc(reason)}\n"
            f"Хозяин выжил{' (оберег сработал)' if result.get('usedNineLives') else ''}.\n"
        )
        if comp > 0:
            text += f"🌿 Компенсация: +{comp} 🌿\n"
        if result.get("lostCompanions"):
            text += f"⚠️ Потери в обычной вылазке: {esc(', '.join(c.get('name', '') for c in result['lostCompanions']))}\n"
        text += f"\n{energy_line}"
    else:
        log_lines = "\n".join(esc(line) for line in result.get("log", []))
        from bot.engine.economy import format_stacked_items
        loot_items = result.get("loot", [])
        loot_str = format_stacked_items(loot_items, limit=12) if loot_items else "пусто"
        header = "⚠️ <b>Обычная вылазка завершена с потерями!</b>" if outcome == "win_with_losses" else "✅ <b>Обычная вылазка завершена!</b>"
        comp_tag = f" | 🌿 +{comp}" if comp > 0 else ""
        loss_line = (
            f"\n⚠️ Потери в обычной вылазке: {esc(', '.join(c.get('name', '') for c in result['lostCompanions']))}"
            if result.get("lostCompanions") else ""
        )
        text = (
            f"{header}\n\n"
            f"{log_lines}\n\n"
            f"🐟 +{result.get('fishGained', 0)} | ⭐ +{result.get('xpGained', 0)} XP{comp_tag}\n"
            f"🎒 Лут: {loot_str}{loss_line}\n"
            f"{energy_line}"
        )
    loc_id = (result.get("location") or {}).get("id")
    buttons = []
    if loc_id and sd.get("energy", 0) >= (result.get("location") or {}).get("energy_cost", 9999):
        buttons.append([InlineKeyboardButton(text="🔁 Ещё раз туда же", callback_data=f"raid_start_{loc_id}")])
    buttons.append([InlineKeyboardButton(text="◀️ К локациям", callback_data="screen_locations")])
    buttons.append([InlineKeyboardButton(text="🏠 Меню", callback_data="menu")])
    await send_screen(callback, text, keyboard=build_keyboard(buttons))
