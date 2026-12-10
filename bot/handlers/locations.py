from datetime import datetime, timezone
from aiogram import Router, F, Bot
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext
from sqlalchemy import select

from bot.db.models import ClanMemberContribution
from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.engine.persistence import load_player_state, save_player_state
from bot.engine.clans import (
    ensure_clan_state,
    toggle_clan_location,
    fortify_clan_location,
    start_clan_raid,
    get_user_active_clan_raids,
    get_or_spawn_boss,
    attack_clan_boss,
    calc_fort_defense_pct,
    is_clan_retarget_day,
)
from bot.engine.raid import calc_tier_max_loss_pct, get_location_tier
from bot.handlers.base import send_screen, esc

router = Router()


@router.callback_query(F.data == "screen_locations")
async def cb_locations(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    await save_player_state(db_session, callback.from_user.id, state, sd)
    lvl = sd.get("player_level", 1)
    lines = [
        f"📍 <b>ЛОКАЦИИ КОТОГРАДА</b> (Ур. {lvl} | ⚡ {int(sd.get('energy', 0))}/{sd.get('energy_cap', 100)})",
        "",
    ]
    buttons = [
        [InlineKeyboardButton(text="🏴 Локации группировок", callback_data="screen_clan_locs")],
        [InlineKeyboardButton(text="🐉 Босс-файты", callback_data="screen_boss")],
    ]
    for l in balance.get("locations", []):
        req = l.get("min_level", 1)
        unlocked = lvl >= req
        max_cap = int(calc_tier_max_loss_pct(get_location_tier(l)) * 100)
        loss_tag = f" 🛡до {max_cap}%" if max_cap > 0 else ""
        feats = ", ".join(l.get("features", []))
        prefix = "" if unlocked else f"🔒 <i>Ур.{req}</i> "
        lines.append(
            f"{prefix}<b>{esc(l.get('name'))}</b> — {'⚠️' * l.get('danger', 0)}{loss_tag} | ⚡{l.get('energy_cost')}\n"
            f"   <i>({esc(feats)})</i>"
        )
        if unlocked:
            buttons.append([InlineKeyboardButton(
                text=f"{l.get('name')} (⚡{l.get('energy_cost')})",
                callback_data=f"raid_confirm_{l.get('id')}",
            )])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="menu")])
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard(buttons))


@router.callback_query(F.data == "screen_clan_locs")
async def cb_clan_locs(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    club = sd.get("club") or {}
    clan_id = club.get("id")
    if not clan_id:
        await send_screen(callback, "Сначала выберите клан в /start.", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_locations")]
        ]))
        return
    clan = await ensure_clan_state(db_session, clan_id, balance)
    selected = set(clan.selected_locations or [])
    is_leader = clan.leader_id == callback.from_user.id

    c_id = f"{clan_id}:{callback.from_user.id}"
    c_res = await db_session.execute(select(ClanMemberContribution).where(ClanMemberContribution.id == c_id))
    contrib = c_res.scalar_one_or_none()
    my_score = contrib.score if contrib else 0

    active_jobs, used_pct, rem_pct = await get_user_active_clan_raids(db_session, callback.from_user.id)
    active_by_loc = {j.location_id: j for j in active_jobs}

    retarget_status = "🟢 Сегодня можно менять цели!" if is_clan_retarget_day() else "📅 Смена целей: пн и ср"
    lines = [
        f"🏴 <b>[КВ] ЛОКАЦИИ ГРУППИРОВКИ: {esc(club.get('name', clan_id))}</b>",
        f"👑 Глава: <code>{clan.leader_id or '—'}</code>{' (Вы)' if is_leader else ''} | {retarget_status}",
        f"⭐ Очки клана: <b>{clan.weekly_score}</b> | Ваш вклад: <b>{my_score}</b> | 🧶 Скрап: <b>{sd.get('scrap', 0)}</b>",
        f"💪 Силы для КВ: свободно <b>{rem_pct}%</b> / занято {used_pct}% (можно дробить по разным целям клана)",
        "",
        "<i>Отправка КВ возможна только в зелёные 🟢 цели вашего клана (длительность: 1 ч):</i>",
    ]
    buttons = []
    if is_leader:
        buttons.append([InlineKeyboardButton(text="👑 Выбрать цели клана (Глава)", callback_data="clan_leader_pick")])

    for l in balance.get("clan_locations", []):
        is_sel = l["id"] in selected
        fort = int((clan.fortifications or {}).get(l["id"], 0))
        mark = "🟢" if is_sel else "🔒"
        fort_tag = f" [🛡{fort}]" if fort else ""
        job = active_by_loc.get(l["id"])
        job_tag = f" [⏳{job.sent_pct}%]" if job else ""
        lines.append(f"{mark} <b>{esc(l['name'])}</b>{fort_tag}{job_tag} — <i>{esc(l['desc'])}</i>")
        buttons.append([InlineKeyboardButton(
            text=f"{mark} {l['name']}{fort_tag}{job_tag}",
            callback_data=f"clan_loc_{l['id']}",
        )])

    buttons.append([InlineKeyboardButton(text="◀️ К локациям", callback_data="screen_locations")])
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard(buttons))


@router.callback_query(F.data == "clan_leader_pick")
async def cb_clan_leader_pick(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    clan_id = (sd.get("club") or {}).get("id")
    if not clan_id:
        return
    clan = await ensure_clan_state(db_session, clan_id, balance)
    if clan.leader_id != callback.from_user.id:
        await callback.answer("Только глава клана может менять цели.", show_alert=True)
        return
    selected = set(clan.selected_locations or [])
    buttons = [
        [InlineKeyboardButton(
            text=f"{'✅' if l['id'] in selected else '⬜'} {l['name']}",
            callback_data=f"clan_toggle_{l['id']}",
        )]
        for l in balance.get("clan_locations", [])
    ]
    buttons.append([InlineKeyboardButton(text="◀️ Готово", callback_data="screen_clan_locs")])
    await send_screen(
        callback,
        f"👑 <b>Выбор целей клана</b> (выбрано {len(selected)}/3):\nНажимайте, чтобы выбрать или снять локацию:",
        keyboard=build_keyboard(buttons),
    )


@router.callback_query(F.data.startswith("clan_toggle_"))
async def cb_clan_toggle(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    loc_id = callback.data.split("_", 2)[2]
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    clan_id = (sd.get("club") or {}).get("id")
    ok, msg = await toggle_clan_location(db_session, clan_id, callback.from_user.id, loc_id, balance)
    await callback.answer(msg, show_alert=not ok)
    await cb_clan_leader_pick(callback, state, balance, db_session)


@router.callback_query(F.data.startswith("clan_loc_"))
async def cb_clan_loc_detail(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    loc_id = callback.data.split("_", 2)[2]
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    clan_id = (sd.get("club") or {}).get("id")
    clan = await ensure_clan_state(db_session, clan_id, balance)
    if loc_id not in (clan.selected_locations or []):
        await callback.answer("⛔ Эта локация не выбрана вашим кланом!", show_alert=True)
        return
    loc = next((l for l in balance.get("clan_locations", []) if l["id"] == loc_id), None)
    if not loc:
        return
    fort = int((clan.fortifications or {}).get(loc_id, 0))
    def_pct = calc_fort_defense_pct(fort)
    active_jobs, used_pct, rem_pct = await get_user_active_clan_raids(db_session, callback.from_user.id)
    cur_job = next((j for j in active_jobs if j.location_id == loc_id), None)
    status_line = f"💪 Свободные силы КВ: <b>{rem_pct}%</b> (занято {used_pct}%)"
    if cur_job:
        status_line += f"\n⏳ На этой точке уже в пути: <b>{cur_job.sent_pct}%</b> ({cur_job.sent_power} 💪)"
    text = (
        f"🏴 <b>[КВ] {esc(loc['name'])}</b>\n"
        f"<i>{esc(loc['desc'])}</i>\n\n"
        f"🛡 Укрепление скрапом: <b>{fort}</b> (-{def_pct}% к шансу потерь)\n"
        f"🧶 Ваш скрап: <b>{sd.get('scrap', 0)}</b>\n"
        f"{status_line}\n\n"
        "Отправить отряд КВ на 1 час (можно распределить % по разным точкам) или укрепить точку:"
    )
    buttons = []
    if not cur_job and rem_pct > 0:
        pcts = [p for p in (25, 50, 75, 100) if p <= rem_pct]
        if rem_pct not in pcts:
            pcts.append(rem_pct)
        for p in pcts:
            label = f"⚔️ Остаток ({p}%)" if (p == rem_pct and rem_pct < 100 and p not in (25, 50, 75)) else f"⚔️ Отправить {p}%"
            buttons.append([InlineKeyboardButton(text=label, callback_data=f"clan_send_{loc_id}:{p}")])
    buttons.append([InlineKeyboardButton(text="🧶 Укрепить +10", callback_data=f"clan_fortify_{loc_id}:10")])
    buttons.append([InlineKeyboardButton(text="🧶 Укрепить +50", callback_data=f"clan_fortify_{loc_id}:50")])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="screen_clan_locs")])
    await send_screen(callback, text, keyboard=build_keyboard(buttons, cols=2))


@router.callback_query(F.data.startswith("clan_send_"))
async def cb_clan_send(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    payload = callback.data.split("_", 2)[2]
    loc_id, pct_s = payload.split(":", 1)
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    clan_id = (sd.get("club") or {}).get("id")
    ok, msg = await start_clan_raid(db_session, callback.from_user.id, sd, clan_id, loc_id, int(pct_s), balance)
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, ("✅ " if ok else "❌ ") + esc(msg), keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ К локациям клана", callback_data="screen_clan_locs")]
    ]))


@router.callback_query(F.data.startswith("clan_fortify_"))
async def cb_clan_fortify(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    payload = callback.data.split("_", 2)[2]
    loc_id, amt_s = payload.split(":", 1)
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    clan_id = (sd.get("club") or {}).get("id")
    ok, msg = await fortify_clan_location(db_session, sd, clan_id, loc_id, int(amt_s), balance)
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await callback.answer(msg, show_alert=not ok)
    await cb_clan_loc_detail(callback, state, balance, db_session)


@router.callback_query(F.data == "screen_boss")
async def cb_boss(callback: CallbackQuery, state: FSMContext, balance: dict, db_session, bot: Bot):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    club = sd.get("club") or {}
    clan_id = club.get("id")
    if not clan_id:
        await send_screen(callback, "Сначала выберите клан в /start.", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_locations")]
        ]))
        return
    boss, notifs = await get_or_spawn_boss(db_session, clan_id, balance)
    for n in notifs:
        try:
            await bot.send_message(n["user_id"], n["text"])
        except Exception:
            pass

    cfg = balance.get("bosses", [])[min(boss.boss_level - 1, len(balance.get("bosses", [])) - 1)]
    now = datetime.now(timezone.utc)
    exp = boss.expires_at if boss.expires_at and boss.expires_at.tzinfo else (boss.expires_at.replace(tzinfo=timezone.utc) if boss.expires_at else now)
    rem_h = max(0, int((exp - now).total_seconds() // 3600))
    my_dmg = (boss.damage_log or {}).get(str(callback.from_user.id), 0)

    cd_line = "🟢 Ваш личный удар готов! (КД 5 ч включается только у того, кто ударил)"
    last_s = (boss.last_hit_at or {}).get(str(callback.from_user.id))
    if last_s:
        last_dt = datetime.fromisoformat(last_s)
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        elapsed = (now - last_dt).total_seconds()
        if elapsed < 5 * 3600:
            rem_m = int((5 * 3600 - elapsed) // 60)
            cd_line = f"⏳ Ваш личный КД удара: {rem_m // 60} ч {rem_m % 60} мин (остальные игроки клана без КД могут бить)"

    if boss.hp <= 0:
        nsp = boss.next_spawn_at if boss.next_spawn_at and boss.next_spawn_at.tzinfo else (
            boss.next_spawn_at.replace(tzinfo=timezone.utc) if boss.next_spawn_at else now
        )
        next_min = max(1, int((nsp - now).total_seconds() // 60))
        timer_line = f"💀 Босс побеждён! Следующий появится через ~<b>{next_min} мин</b>"
        if boss.cooldown_reset_at:
            cdr = boss.cooldown_reset_at if boss.cooldown_reset_at.tzinfo else boss.cooldown_reset_at.replace(tzinfo=timezone.utc)
            if cdr > now:
                timer_line += f"\n🔄 Сброс личных КД клана через ~{max(1, int((cdr - now).total_seconds() // 60))} мин"
        atk_label = f"⏳ Респавн через ~{next_min} мин"
    else:
        timer_line = f"⏱ До ухода босса: ~{rem_h} ч"
        atk_label = "⚔️ Ударить босса"

    text = (
        f"🐉 <b>КЛАНОВЫЙ БОСС: {esc(cfg['name'])}</b>\n"
        f"🏛 Клан: {esc(club.get('name', clan_id))}\n\n"
        f"❤️ HP: <b>{boss.hp} / {boss.max_hp}</b>\n"
        f"{timer_line}\n"
        f"⚔️ Ваш урон по боссу: <b>{my_dmg}</b>\n"
        f"{cd_line}\n\n"
        f"🎁 Награда за победу: <b>{cfg['reward_fish']} 🐟 | {cfg['reward_catnip']} 🌿 | {cfg['cat_count']} котов | 40% ключ</b>\n"
        "<i>(Если не успеть за 24ч — награда делится наполовину и уходит в Инвентарь)</i>"
    )
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text=atk_label, callback_data="boss_attack")],
        [InlineKeyboardButton(text="🔄 Обновить", callback_data="screen_boss")],
        [InlineKeyboardButton(text="◀️ К локациям", callback_data="screen_locations")],
    ]))


@router.callback_query(F.data == "boss_attack")
async def cb_boss_attack(callback: CallbackQuery, state: FSMContext, balance: dict, db_session, bot: Bot):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    clan_id = (sd.get("club") or {}).get("id")
    ok, msg, notifs = await attack_clan_boss(db_session, callback.from_user.id, sd, clan_id, balance)
    await save_player_state(db_session, callback.from_user.id, state, sd)
    for n in notifs:
        try:
            await bot.send_message(n["user_id"], n["text"])
        except Exception:
            pass
    await send_screen(callback, msg, keyboard=build_keyboard([
        [InlineKeyboardButton(text="🐉 К боссу", callback_data="screen_boss")],
        [InlineKeyboardButton(text="🎒 Инвентарь", callback_data="screen_inventory")],
    ]))
