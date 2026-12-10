import copy
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import Player, ClanState, ClanMemberContribution, ClanBoss, ClanRaidJob
from bot.engine.state import create_companion
from bot.engine.economy import KEY_META_FALLBACK, roll_location_key_id, roll_boss_key_id
from bot.engine.timers import calc_squad_power, sync_state
from bot.engine.raid import (
    _is_protected_cat,
    calc_tier_max_loss_pct,
    calc_luck_mitigation,
    calc_win_with_loss_chance,
    apply_account_cat_losses,
)

MSK = ZoneInfo("Europe/Moscow")
MIN_CLAN_WIN_SCORE = 500


def calc_fort_defense_pct(fort_lvl: int) -> int:
    """1% loss reduction per 10 scrap invested, capped at 25%."""
    return min(25, max(0, int(fort_lvl) // 10))


def is_clan_retarget_day(now_msk: Optional[datetime] = None) -> bool:
    """Перехват и смена целей клана доступны в понедельник (старт) и среду (передел)."""
    dt = now_msk or datetime.now(MSK)
    return dt.isoweekday() in (1, 3)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def make_reward_pack(
    title: str,
    fish: int = 0,
    catnip: int = 0,
    scrap: int = 0,
    cat_tpl_id: Optional[str] = None,
    cat_count: int = 1,
    indestructible_cat: bool = False,
    key_item_id: Optional[str] = None,
    key_count: int = 0,
    source: str = "clan",
) -> dict:
    return {
        "id": f"pack_{source}_{int(time.time() * 1000)}_{random.randint(100, 999)}",
        "item_id": f"reward_{source}",
        "name": title,
        "image": "🎁",
        "type": "reward_pack",
        "amount": 1,
        "reward": {
            "fish": int(fish),
            "catnip": int(catnip),
            "scrap": int(scrap),
            "cat_tpl_id": cat_tpl_id,
            "cat_count": int(cat_count),
            "indestructible_cat": bool(indestructible_cat),
            "key_item_id": key_item_id,
            "key_count": int(key_count),
        },
    }


async def deliver_reward_pack_to_player(
    db_session: AsyncSession,
    user_id: int,
    pack: dict,
) -> bool:
    """Put a clan/boss reward pack directly into player's SQLite inventory."""
    res = await db_session.execute(select(Player).where(Player.user_id == user_id))
    player = res.scalar_one_or_none()
    if not player:
        return False
    sd = copy.deepcopy(player.state_json) if player.state_json else {}
    sd.setdefault("inventory", []).append(pack)
    player.state_json = sd
    return True


async def ensure_clan_state(db_session: AsyncSession, clan_id: str, balance: dict) -> ClanState:
    res = await db_session.execute(select(ClanState).where(ClanState.clan_id == clan_id))
    clan = res.scalar_one_or_none()
    default_locs = [l["id"] for l in balance.get("clan_locations", [])[:3]]
    if not clan:
        clan = ClanState(
            clan_id=clan_id,
            leader_id=None,
            selected_locations=default_locs,
            fortifications={},
            weekly_score=0,
        )
        db_session.add(clan)
        await db_session.flush()
    elif not clan.selected_locations:
        clan.selected_locations = default_locs

    # Вычисляем главу: приоритет игрокам >= 10 ур., иначе самый сильный в клане
    p_res = await db_session.execute(select(Player).where(Player.club == clan_id, Player.starter_picked.is_(True)))
    members = p_res.scalars().all()
    if members:
        lv10 = [m for m in members if m.player_level >= 10]
        pool = lv10 if lv10 else members
        best = max(
            pool,
            key=lambda m: (calc_squad_power(m.state_json or {}, balance), m.player_level, -m.user_id),
        )
        clan.leader_id = best.user_id

    await db_session.commit()
    return clan


async def toggle_clan_location(
    db_session: AsyncSession,
    clan_id: str,
    user_id: int,
    loc_id: str,
    balance: dict,
    force: bool = False,
) -> tuple[bool, str]:
    clan = await ensure_clan_state(db_session, clan_id, balance)
    if clan.leader_id != user_id:
        return False, "Только глава группировки может выбирать клановые локации."

    sel = list(clan.selected_locations or [])
    if not force and not is_clan_retarget_day() and len(sel) >= 3:
        return (
            False,
            "📅 Перехват и смена целей клана доступны только по средам (и в понедельник на старте недели).",
        )

    valid_ids = {l["id"] for l in balance.get("clan_locations", [])}
    if loc_id not in valid_ids:
        return False, "Клановая локация не найдена."

    if loc_id in sel:
        if len(sel) <= 1:
            return False, "У клана должна быть выбрана хотя бы 1 локация."
        sel.remove(loc_id)
        clan.selected_locations = sel
        await db_session.commit()
        return True, "Локация снята с целей клана."

    if len(sel) >= 3:
        return False, "Клан может выбрать максимум 3 локации одновременно. Сначала снимите одну."
    sel.append(loc_id)
    clan.selected_locations = sel
    await db_session.commit()
    return True, "Локация выбрана целью вашего клана!"


async def fortify_clan_location(
    db_session: AsyncSession,
    sd: dict,
    clan_id: str,
    loc_id: str,
    scrap_amount: int,
    balance: dict,
) -> tuple[bool, str]:
    if scrap_amount <= 0:
        return False, "Некорректное количество скрапа."
    if sd.get("scrap", 0) < scrap_amount:
        return False, f"Недостаточно 🧶 Скрапа (нужно {scrap_amount}, есть {sd.get('scrap', 0)})."

    clan = await ensure_clan_state(db_session, clan_id, balance)
    if loc_id not in (clan.selected_locations or []):
        return False, "Укреплять можно только локации, выбранные вашим кланом."

    sd["scrap"] = sd.get("scrap", 0) - scrap_amount
    forts = dict(clan.fortifications or {})
    forts[loc_id] = int(forts.get(loc_id, 0)) + scrap_amount
    clan.fortifications = forts
    clan.weekly_score = int(clan.weekly_score or 0) + scrap_amount
    await db_session.commit()
    lvl = forts[loc_id]
    def_pct = calc_fort_defense_pct(lvl)
    return True, f"🧶 Локация укреплена на +{scrap_amount} (уровень защиты: {lvl}, -{def_pct}% к шансу потерь)!"


async def get_user_active_clan_raids(db_session: AsyncSession, user_id: int) -> tuple[list[ClanRaidJob], int, int]:
    """Возвращает активные КВ-выезды игрока, занятый % и свободный остаток %."""
    active_res = await db_session.execute(
        select(ClanRaidJob).where(ClanRaidJob.user_id == user_id, ClanRaidJob.status == "active")
    )
    jobs = active_res.scalars().all()
    used_pct = sum(int(j.sent_pct or 0) for j in jobs)
    return jobs, used_pct, max(0, 100 - used_pct)


async def start_clan_raid(
    db_session: AsyncSession,
    user_id: int,
    sd: dict,
    clan_id: str,
    loc_id: str,
    pct: int,
    balance: dict,
    duration_seconds: int = 3600,
) -> tuple[bool, str]:
    clan = await ensure_clan_state(db_session, clan_id, balance)
    if loc_id not in (clan.selected_locations or []):
        return False, "Эта локация не выбрана вашим кланом! Отправлять отряд можно только в подсвеченные цели клана."

    active_jobs, used_pct, remaining_pct = await get_user_active_clan_raids(db_session, user_id)
    if remaining_pct <= 0:
        return False, "Все 100% силы отряда уже заняты в клановых выездах (КВ)!"
    if any(j.location_id == loc_id for j in active_jobs):
        existing = next(j for j in active_jobs if j.location_id == loc_id)
        rem = max(0, int((_ensure_utc(existing.finishes_at) - _now_utc()).total_seconds() // 60))
        return False, (
            f"[КВ] Отряд уже направлен на эту локацию (возврат через ~{rem} мин). "
            f"Свободные {remaining_pct}% можно отправить на другую активную локацию клана."
        )

    power = calc_squad_power(sd, balance)
    if power <= 0:
        return False, "В отряде нет боеспособных котов!"

    pct = max(1, min(100, int(pct)))
    if pct > remaining_pct:
        return False, f"Доступно только {remaining_pct}% свободной силы для КВ (уже занято {used_pct}%)."

    loc = next((l for l in balance.get("clan_locations", []) if l["id"] == loc_id), {})
    loc_name = loc.get("name", loc_id)
    sent_power = max(1, int(power * pct / 100))
    team_luck = sum(
        c.get("stats", {}).get("lck", 0) * max(1, int(c.get("count", 1)))
        for c in ([sd.get("owner_cat")] if sd.get("owner_cat") else []) + sd.get("companions", [])
        if c and c.get("alive")
    )
    now = _now_utc()
    job = ClanRaidJob(
        id=f"craid_{user_id}_{int(time.time() * 1000)}_{len(active_jobs)}",
        user_id=user_id,
        clan_id=clan_id,
        location_id=loc_id,
        sent_power=sent_power,
        sent_pct=pct,
        team_luck=team_luck,
        started_at=now,
        finishes_at=now + timedelta(seconds=duration_seconds),
        status="active",
    )
    db_session.add(job)
    await db_session.commit()
    new_rem = max(0, remaining_pct - pct)
    rem_note = f" Осталось свободных сил для КВ: {new_rem}% (можно отправить в другую точку)." if new_rem > 0 else " Задействованы все 100% сил."
    return True, f"🏴 [КВ / Клановый выезд] Отряд ({pct}% силы = {sent_power} 💪) отправлен в «{loc_name}» на 1 ч!{rem_note}"


async def resolve_clan_raid_job(db_session: AsyncSession, job: ClanRaidJob, balance: dict) -> dict:
    loc = next((l for l in balance.get("clan_locations", []) if l["id"] == job.location_id), None)
    if not loc:
        job.status = "done"
        return {"user_id": job.user_id, "text": "🏴 [КВ] Клановый отряд вернулся."}

    clan_res = await db_session.execute(select(ClanState).where(ClanState.clan_id == job.clan_id))
    clan = clan_res.scalar_one_or_none()
    fort_lvl = int((clan.fortifications or {}).get(job.location_id, 0)) if clan else 0
    fort_def = calc_fort_defense_pct(fort_lvl) / 100.0
    mitigation = calc_luck_mitigation(job.team_luck, fort_def_pct=fort_def)

    fish_reward = int(loc["base_fish"] * (job.sent_pct / 100) * (1 + min(1.5, job.sent_power / 500)))
    catnip_reward = int(loc["base_catnip"] * (job.sent_pct / 100) * (1 + min(1.0, job.sent_power / 800)))
    if loc["spec"] == "fish":
        fish_reward = int(fish_reward * 1.75)
    elif loc["spec"] == "catnip":
        catnip_reward = int(catnip_reward * 1.40)

    cat_tpl_id = None
    cat_count = 0
    if loc["spec"] == "cats":
        comps = balance.get("companions", [])[:5]
        if comps:
            cat_tpl_id = random.choice(comps)["id"]
            cat_count = max(1, min(5, int(job.sent_power // 150) or 1))

    tier = int(loc.get("tier", 1))
    tier_max_loss = calc_tier_max_loss_pct(tier)
    loss_chance = max(0.0, loc["loss_chance"] - mitigation["chance_reduction"])
    loss_msg = ""
    outcome_tag = "✅ Успешный клановый выезд"

    p_res = await db_session.execute(select(Player).where(Player.user_id == job.user_id))
    player = p_res.scalar_one_or_none()

    if loc["loss_chance"] > 0 and tier_max_loss > 0 and random.random() < loss_chance:
        # Потери при тяжёлой стычке: строго не выше шкалы локации и не более 50% котов аккаунта
        effective_pct = min(tier_max_loss, loc["loss_pct"] * (job.sent_pct / 100) * mitigation["loss_pct_mult"])
        lost_names = []
        if player and player.state_json:
            sd = copy.deepcopy(player.state_json)
            lost_list = apply_account_cat_losses(
                sd,
                target_cats=None,
                raw_loss_pct=effective_pct,
                max_account_ratio=0.50,
                wound_protected=False,
                balance=balance,
            )
            player.state_json = sd
            lost_names = [l.get("name", "") for l in lost_list if l.get("name")]
        if lost_names:
            outcome_tag = "🛡️ Тяжёлый бой КВ (частичные потери)"
            loss_msg = f"\n⚠️ Потери отряда в КВ: {', '.join(lost_names[:4])}"
        else:
            outcome_tag = "🛡️ Стычка в КВ (удача/защита уберегли отряд)"
        if tier == 10:
            fish_reward = int(fish_reward * 0.95)
            loss_msg += "\n💰 Компенсация 95% в 🐟 за 10-ю локацию КВ!"
    elif 5 <= tier <= 10 and random.random() < calc_win_with_loss_chance(tier, job.team_luck):
        # Победа с риском (5–15% шанс на 5–10 ур.) с потерей до 15% и компенсацией в мяте 🌿
        risk_pct = min(0.15, max(0.03, 0.15 * (job.sent_pct / 100) * mitigation["loss_pct_mult"]))
        lost_names = []
        if player and player.state_json:
            sd = copy.deepcopy(player.state_json)
            lost_list = apply_account_cat_losses(
                sd,
                target_cats=None,
                raw_loss_pct=risk_pct,
                max_account_ratio=0.50,
                wound_protected=False,
                balance=balance,
            )
            player.state_json = sd
            lost_names = [l.get("name", "") for l in lost_list if l.get("name")]
        comp_catnip = max(5, int((5 + tier * 2) * mitigation["comp_bonus_mult"]))
        catnip_reward += comp_catnip
        outcome_tag = "⚠️ Победа в КВ с частичным риском"
        loss_msg = f"\n🌿 Компенсация в мяте за риск: +{comp_catnip} 🌿"
        if lost_names:
            loss_msg += f" | Потери: {', '.join(lost_names[:3])}"

    # Начисляем очки вклада
    c_id = f"{job.clan_id}:{job.user_id}"
    contrib_res = await db_session.execute(select(ClanMemberContribution).where(ClanMemberContribution.id == c_id))
    contrib = contrib_res.scalar_one_or_none()
    if not contrib:
        contrib = ClanMemberContribution(id=c_id, clan_id=job.clan_id, user_id=job.user_id, score=0)
        db_session.add(contrib)
    contrib.score = int(contrib.score or 0) + job.sent_power
    if clan:
        clan.weekly_score = int(clan.weekly_score or 0) + job.sent_power

    raid_key_id = roll_location_key_id() if 8 <= tier <= 10 else None
    key_note = ""
    if raid_key_id:
        k_meta = KEY_META_FALLBACK.get(raid_key_id, (raid_key_id, "🗝️"))
        key_note = f"\n🔑 Найден ключ: {k_meta[0]}!"

    pack = make_reward_pack(
        title=f"[КВ] Награда кланового выезда ({loc['name']})",
        fish=fish_reward,
        catnip=catnip_reward,
        cat_tpl_id=cat_tpl_id,
        cat_count=cat_count,
        key_item_id=raid_key_id,
        key_count=1 if raid_key_id else 0,
        source="clan_raid",
    )
    await deliver_reward_pack_to_player(db_session, job.user_id, pack)
    job.status = "done"

    msg = (
        f"🏴 <b>[КВ / Клановый выезд] Отряд вернулся!</b> ({loc['name']}, {job.sent_pct}% сил)\n"
        f"{outcome_tag}\n"
        f"⭐ Вклад в клан: +{job.sent_power} очков"
        f"{loss_msg}{key_note}\n"
        "🎁 Награда КВ отправлена в ваш <b>🎒 Инвентарь</b> — зайдите и активируйте!"
    )
    return {"user_id": job.user_id, "text": msg}


async def settle_weekly_clan_war(db_session: AsyncSession, balance: dict) -> list[dict]:
    """Подведение недельных итогов: топ-награда топ-1 игроку, при поражении — деление наполовину."""
    c_res = await db_session.execute(select(ClanState))
    clans = c_res.scalars().all()
    if not clans:
        return []
    max_score = max(c.weekly_score or 0 for c in clans)
    notifications = []

    for clan in clans:
        m_res = await db_session.execute(
            select(ClanMemberContribution)
            .where(ClanMemberContribution.clan_id == clan.clan_id)
            .order_by(ClanMemberContribution.score.desc())
        )
        contribs = m_res.scalars().all()
        if not contribs:
            clan.weekly_score = 0
            clan.fortifications = {}
            continue
        active_members = sum(1 for c in contribs if (c.score or 0) > 0)
        is_winner = (
            active_members >= 1
            and (clan.weekly_score or 0) >= MIN_CLAN_WIN_SCORE
            and (clan.weekly_score or 0) >= max_score
        )
        mult = 1.0 if is_winner else 0.5
        status_label = "🏆 Победа клана" if is_winner else "📉 Поражение / недобор очков (награда 50%)"
        rare_cat = next((c["id"] for c in balance.get("companions", []) if c["id"] == "sphinx_oracle"), None)

        for rank, contrib in enumerate(contribs, start=1):
            if contrib.score <= 0:
                fish, catnip, scrap, cat_id = max(1, int(3 * mult)), 0, 0, None
            elif rank == 1:
                fish, catnip, scrap, cat_id = int(10000 * mult), int(500 * mult), int(100 * mult), rare_cat
            elif rank == 2:
                fish, catnip, scrap, cat_id = int(5000 * mult), int(250 * mult), 0, rare_cat
            elif rank == 3:
                fish, catnip, scrap, cat_id = int(2500 * mult), int(150 * mult), 0, rare_cat
            elif rank <= 10:
                fish, catnip, scrap, cat_id = int(1000 * mult), 0, 0, rare_cat
            else:
                fish, catnip, scrap, cat_id = max(1, int(5 * mult)), 0, 0, None

            pack = make_reward_pack(
                title=f"{status_label} • Место #{rank}",
                fish=fish,
                catnip=catnip,
                scrap=scrap,
                cat_tpl_id=cat_id,
                cat_count=1 if cat_id else 0,
                indestructible_cat=bool(cat_id),
                source="clan_war",
            )
            await deliver_reward_pack_to_player(db_session, contrib.user_id, pack)
            notifications.append({
                "user_id": contrib.user_id,
                "text": (
                    f"🏁 <b>Итоги недели клана!</b> ({status_label}, ваш ранг #{rank})\n"
                    "🎁 Награда отправлена в <b>🎒 Инвентарь</b> — зайдите и активируйте!"
                ),
            })
            contrib.score = 0
        clan.weekly_score = 0
        clan.fortifications = {}

    await db_session.commit()
    return notifications


async def get_or_spawn_boss(db_session: AsyncSession, clan_id: str, balance: dict) -> tuple[ClanBoss, list[dict]]:
    now = _now_utc()
    bosses_cfg = balance.get("bosses", [])
    res = await db_session.execute(select(ClanBoss).where(ClanBoss.clan_id == clan_id))
    boss = res.scalar_one_or_none()
    notifs = []

    if not boss:
        cfg = bosses_cfg[0]
        boss = ClanBoss(
            clan_id=clan_id,
            boss_level=1,
            hp=cfg["max_hp"],
            max_hp=cfg["max_hp"],
            spawned_at=now,
            expires_at=now + timedelta(hours=24),
            damage_log={},
            last_hit_at={},
        )
        db_session.add(boss)
        await db_session.commit()
        return boss, notifs

    # Проверка сброса КД через 30м после убийства босса 1 ур.
    cd_reset = _ensure_utc(boss.cooldown_reset_at)
    if cd_reset and now >= cd_reset:
        boss.last_hit_at = {}
        boss.cooldown_reset_at = None

    # Проверка истечения 24ч -> невыполнение (деление награды наполовину)
    exp = _ensure_utc(boss.expires_at)
    next_sp = _ensure_utc(boss.next_spawn_at)
    if boss.hp > 0 and exp and now >= exp:
        cfg = bosses_cfg[min(boss.boss_level - 1, len(bosses_cfg) - 1)]
        dmg_log = boss.damage_log or {}
        for uid_s in dmg_log.keys():
            uid = int(uid_s)
            cats_pool = balance.get("companions", [])[cfg["cat_tier_min"]:cfg["cat_tier_max"]]
            cat_id = random.choice(cats_pool)["id"] if cats_pool else None
            pack = make_reward_pack(
                title=f"Босс ушёл: {cfg['name']} (50% награды)",
                fish=cfg["reward_fish"] // 2,
                catnip=cfg["reward_catnip"] // 2,
                cat_tpl_id=cat_id,
                cat_count=max(1, cfg["cat_count"] // 2) if cat_id else 0,
                source="boss_half",
            )
            await deliver_reward_pack_to_player(db_session, uid, pack)
            notifs.append({
                "user_id": uid,
                "text": f"⏳ <b>{cfg['name']}</b> ушёл — половина награды за урон доставлена в <b>🎒 Инвентарь</b>!",
            })
        cfg1 = bosses_cfg[0]
        boss.boss_level = 1
        boss.hp = cfg1["max_hp"]
        boss.max_hp = cfg1["max_hp"]
        boss.spawned_at = now
        boss.expires_at = now + timedelta(hours=24)
        boss.next_spawn_at = None
        boss.damage_log = {}
        boss.last_hit_at = {}
    elif boss.hp <= 0 and next_sp and now >= next_sp:
        next_lvl = min(len(bosses_cfg), boss.boss_level + 1)
        cfg = bosses_cfg[next_lvl - 1]
        boss.boss_level = next_lvl
        boss.hp = cfg["max_hp"]
        boss.max_hp = cfg["max_hp"]
        boss.spawned_at = now
        boss.expires_at = now + timedelta(hours=24)
        boss.next_spawn_at = None
        boss.damage_log = {}
        boss.last_hit_at = {}

    await db_session.commit()
    return boss, notifs


async def attack_clan_boss(
    db_session: AsyncSession,
    user_id: int,
    sd: dict,
    clan_id: str,
    balance: dict,
) -> tuple[bool, str, list[dict]]:
    boss, notifs = await get_or_spawn_boss(db_session, clan_id, balance)
    now = _now_utc()
    if boss.hp <= 0:
        next_sp = _ensure_utc(boss.next_spawn_at)
        mins = max(1, int((next_sp - now).total_seconds() // 60)) if next_sp else 60
        return False, f"Босс уже побеждён! Следующий появится через ~{mins} мин.", notifs

    last_hits = dict(boss.last_hit_at or {})
    uid_key = str(user_id)
    if uid_key in last_hits:
        last_dt = datetime.fromisoformat(last_hits[uid_key])
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        elapsed = (now - last_dt).total_seconds()
        if elapsed < 5 * 3600:
            rem_min = int((5 * 3600 - elapsed) // 60)
            return False, f"⏳ Ваш личный КД удара! Осталось {rem_min // 60} ч {rem_min % 60} мин (действует только на атакующего).", notifs

    dmg = max(1, calc_squad_power(sd, balance))
    boss.hp = max(0, boss.hp - dmg)
    dmg_log = dict(boss.damage_log or {})
    dmg_log[uid_key] = int(dmg_log.get(uid_key, 0)) + dmg
    boss.damage_log = dmg_log
    last_hits[uid_key] = now.isoformat()
    boss.last_hit_at = last_hits

    bosses_cfg = balance.get("bosses", [])
    cfg = bosses_cfg[min(boss.boss_level - 1, len(bosses_cfg) - 1)]

    if boss.hp == 0:
        boss.next_spawn_at = now + timedelta(hours=1)
        if boss.boss_level == 1:
            boss.cooldown_reset_at = now + timedelta(minutes=30)
        cats_pool = balance.get("companions", [])[cfg["cat_tier_min"]:cfg["cat_tier_max"]]
        killer_key_note = ""
        for p_uid_s in dmg_log.keys():
            p_uid = int(p_uid_s)
            cat_id = random.choice(cats_pool)["id"] if cats_pool else None
            boss_key_id = roll_boss_key_id()
            pack = make_reward_pack(
                title=f"Победа над боссом: {cfg['name']}",
                fish=cfg["reward_fish"],
                catnip=cfg["reward_catnip"],
                cat_tpl_id=cat_id,
                cat_count=cfg["cat_count"] if cat_id else 0,
                key_item_id=boss_key_id,
                key_count=1 if boss_key_id else 0,
                source="boss_win",
            )
            await deliver_reward_pack_to_player(db_session, p_uid, pack)
            key_line = ""
            if boss_key_id:
                k_name = KEY_META_FALLBACK.get(boss_key_id, (boss_key_id, "🗝️"))[0]
                key_line = f"\n🔑 Выпал ключ: <b>{k_name}</b>!"
                if p_uid == user_id:
                    killer_key_note = key_line
            notifs.append({
                "user_id": p_uid,
                "text": (
                    f"🏆 Клановый босс <b>{cfg['name']}</b> повержен!\n"
                    f"🎁 Полная награда отправлена в <b>🎒 Инвентарь</b> — зайдите и активируйте!{key_line}"
                ),
            })
        await db_session.commit()
        return True, f"💥 Вы нанесли <b>{dmg}</b> урона и добили <b>{cfg['name']}</b>!\n🎁 Награда отправлена в Инвентарь!{killer_key_note}", notifs

    await db_session.commit()
    return True, f"⚔️ Вы нанесли <b>{dmg}</b> урона боссу <b>{cfg['name']}</b>!\n❤️ Осталось HP: {boss.hp}/{boss.max_hp}", notifs


async def run_monthly_wipe(db_session: AsyncSession, balance: dict) -> int:
    """Месячный вайп: сброс 🐟, скрапа, уровня, вожаков и обычных котов; сохраняем 🌿, ✂️, ник, клан и премиум/несгораемых котов."""
    res = await db_session.execute(select(Player).where(Player.starter_picked.is_(True)))
    players = res.scalars().all()
    count = 0
    for p in players:
        sd = copy.deepcopy(p.state_json) if p.state_json else {}
        sd["fish"] = 200
        sd["scrap"] = 0
        sd["player_level"] = 1
        sd["player_xp"] = 0
        sd["npc_hired"] = []
        sd["energy_cap"] = balance.get("energy", {}).get("cap", 100)
        sd["energy"] = sd["energy_cap"]
        sd["wipe_count"] = int(sd.get("wipe_count", 0)) + 1
        if sd.get("owner_cat"):
            sd["owner_cat"]["hp"] = sd["owner_cat"].get("max_hp", 100)
            sd["owner_cat"]["wounded"] = False
            sd["owner_cat"]["injuries"] = 0
        kept = []
        for c in sd.get("companions", []):
            if c.get("premium") or c.get("indestructible") or c.get("cost_catnip", 0) > 0:
                c["hp"] = c.get("max_hp", 100)
                c["wounded"] = False
                kept.append(c)
        sd["companions"] = kept
        p.fish = 200
        p.scrap = 0
        p.player_level = 1
        p.player_xp = 0
        p.wipe_count = sd["wipe_count"]
        p.state_json = sd
        count += 1

    # Сброс недельных очков кланов и укреплений
    c_res = await db_session.execute(select(ClanState))
    for c in c_res.scalars().all():
        c.weekly_score = 0
        c.fortifications = {}
    m_res = await db_session.execute(select(ClanMemberContribution))
    for m in m_res.scalars().all():
        m.score = 0

    await db_session.commit()
    return count
