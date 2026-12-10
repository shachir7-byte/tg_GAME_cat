import random
import time
from typing import Dict, Any, List, Tuple

from bot.engine.timers import sync_state, get_effective_stats, calc_gear_bonuses, HOUR
from bot.engine.economy import create_key_item, roll_location_key_id

ROOM_TYPES = ["battle", "stash", "trap", "event", "altar", "miniboss"]

EVENTS = [
    {"id": "cat_in_trash", "name": "Кот в мусорке", "desc": "Вы нашли голодного котёнка в мусорке. покормить?"},
    {"id": "catnip_smell", "name": "Запах мяты", "desc": "Сюда тянет запахом кошачьей мяты."},
    {"id": "ghost", "name": "Призрак", "desc": "На крыше зашевелился призрачный кот."},
]


def _rand_int(a: int, b: int) -> int:
    return random.randint(a, b)


def _choice(arr: list):
    return arr[_rand_int(0, len(arr) - 1)]


def get_location_tier(location: dict) -> int:
    return max(1, int(location.get("tier") or location.get("min_level") or 1))


def calc_tier_max_loss_pct(tier: int) -> float:
    """Шкала максимальных потерь при поражении по уровню локации/дока:
    <=5 ур.: 0% (без потерь), 6: 10%, 7: 20%, 8: 30%, 9: 40%, 10: 50%."""
    if tier <= 5:
        return 0.0
    if tier >= 10:
        return 0.50
    return round((tier - 5) * 0.10, 2)


def calc_luck_mitigation(luck: int, fort_def_pct: float = 0.0) -> dict:
    """Коты удачи (lck) и укрепления снижают риск/объём потерь и повышают компенсацию."""
    lck = max(0, int(luck))
    fort = max(0.0, float(fort_def_pct))
    return {
        "chance_reduction": min(0.25, lck * 0.002) + fort,
        "loss_pct_mult": max(0.35, 1.0 - min(0.50, lck * 0.004) - fort * 0.5),
        "comp_bonus_mult": 1.0 + min(0.50, lck * 0.005),
        "retreat_bonus": min(0.35, lck * 0.003),
    }


def calc_win_with_loss_chance(tier: int, luck: int) -> float:
    """На уровнях 5–10 есть 5–15% шанс победы с частичными потерями (снижается удачей)."""
    if tier < 5 or tier > 10:
        return 0.0
    base = 0.05 + (tier - 5) * 0.02
    reduced = base - min(base * 0.45, max(0, int(luck)) * 0.001)
    return round(max(0.03, min(0.15, reduced)), 4)


def count_account_cats(state: dict) -> int:
    total = 1 if state.get("owner_cat") else 0
    for c in state.get("companions", []):
        if c.get("alive", True):
            total += max(1, int(c.get("count", 1)))
    return total


def generate_rooms(location: dict, team_power: float, state: dict) -> list:
    count = _rand_int(2, 4)
    rooms = [{"type": "battle", "name": "Вход", "enemy_name": "Страж входа", "enemy_hp": int(team_power * 1.5)}]
    used = {"battle"}
    names = {
        "battle": "Бой",
        "stash": "Тайник",
        "trap": "Ловушка",
        "event": "Событие",
        "altar": "Алтарь",
        "miniboss": "Мини-босс",
    }
    for _ in range(1, count):
        t = _choice(ROOM_TYPES)
        while t in used and len(used) < len(ROOM_TYPES):
            t = _choice(ROOM_TYPES)
        used.add(t)
        room: dict = {"type": t, "name": names[t]}
        if t == "battle":
            room["enemy_hp"] = int(team_power * _rand_int(15, 60) / 10)
            room["enemy_name"] = "Дикий кот"
        elif t == "miniboss":
            room["enemy_hp"] = int(team_power * _rand_int(30, 90) / 10)
            room["enemy_name"] = "Мини-босс"
        elif t == "event":
            ev = _choice(EVENTS)
            room["event_id"] = ev["id"]
            room["event_name"] = ev["name"]
            room["event_desc"] = ev["desc"]
        rooms.append(room)
    return rooms


def calc_wipe_chance(danger: int, team_luck: int, team_instinct: int, food_wipe_reduce: float = 0.0) -> float:
    if danger < 3:
        return 0.0
    chance = danger * 0.08 - team_luck * 0.004 - team_instinct * 0.003 - food_wipe_reduce
    if chance < 0.02:
        chance = 0.02
    if chance > 0.95:
        chance = 0.95
    return chance


def _calc_team_power(team: list, state: dict, balance: dict) -> float:
    power = 0.0
    for cat in team:
        st = get_effective_stats(cat, balance)
        power += st["str"] + st["agi"] + st["end"] + st["lck"] + st["ins"]
    gb = calc_gear_bonuses(state, balance)
    power += gb["str"] + gb["agi"] + gb["end"] + gb["lck"] + gb["ins"]
    club = state.get("club")
    if club and club.get("bonus_type") == "str":
        power *= 1 + club.get("bonus_value", 0) / 100
    for n in state.get("npc_hired", []):
        power += n.get("bonus_str", 0)
    return power


def _has_dorado(state: dict, balance: dict) -> bool:
    idx = next((i for i, it in enumerate(state.get("inventory", [])) if it.get("item_id") == "dorado"), None)
    if idx is not None:
        state["inventory"].pop(idx)
        return True
    return False


def _is_protected_cat(cat: dict) -> bool:
    """Дорогие, премиум, ивентовые и несгораемые коты не сгорают при вайпе, а уходят в нокаут до лечения."""
    return bool(
        cat.get("is_owner")
        or cat.get("premium")
        or cat.get("indestructible")
        or cat.get("cost_catnip", 0) > 0
        or cat.get("cost_fish", 0) >= 1000
    )


def apply_account_cat_losses(
    state: dict,
    target_cats: list | None,
    raw_loss_pct: float,
    max_account_ratio: float = 0.50,
    wound_protected: bool = False,
    balance: dict | None = None,
) -> List[dict]:
    """Списывает недорогих котов в пределах raw_loss_pct и общего порога <=50% всех котов аккаунта."""
    total_account = count_account_cats(state)
    max_account_kills = int(total_account * max_account_ratio)
    target_ids = {c.get("id") for c in target_cats if c.get("id")} if target_cats is not None else None

    if wound_protected:
        now_ms = int(time.time() * 1000)
        debuff_ms = (balance or {}).get("premium", {}).get("debuff_hours", 24) * HOUR
        if state.get("owner_cat"):
            state["owner_cat"]["injuries"] = min(3, state["owner_cat"].get("injuries", 0) + 1)
        for c in state.get("companions", []):
            if target_ids is not None and c.get("id") not in target_ids:
                continue
            if _is_protected_cat(c):
                c["hp"] = 0
                c["wounded"] = True
                if c.get("premium"):
                    c["premium_debuff_ends_at"] = now_ms + debuff_ms

    capped_pct = max(0.0, min(max_account_ratio, float(raw_loss_pct)))
    if capped_pct <= 0 or max_account_kills <= 0:
        return []

    eligible = [
        c for c in state.get("companions", [])
        if c.get("alive", True)
        and not _is_protected_cat(c)
        and (target_ids is None or c.get("id") in target_ids)
    ]
    eligible_total = sum(max(1, int(c.get("count", 1))) for c in eligible)
    if eligible_total <= 0:
        return []

    raw_kills = eligible_total * capped_pct
    desired = int(raw_kills + 1e-9)
    if desired == 0 and raw_kills >= 0.5 and max_account_kills >= 1:
        desired = 1
    kills_left = min(max_account_kills, eligible_total, desired)
    if kills_left <= 0:
        return []

    lost: List[dict] = []
    # Распределяем потери пропорционально по отряду
    for c in sorted(eligible, key=lambda x: max(1, int(x.get("count", 1))), reverse=True):
        if kills_left <= 0:
            break
        cnt = max(1, int(c.get("count", 1)))
        share = max(1, int(cnt * capped_pct))
        take = min(cnt, share, kills_left)
        if take <= 0:
            continue
        rem = cnt - take
        c["count"] = rem
        if rem <= 0:
            c["alive"] = False
        lost.append({**c, "lost_count": take, "name": f"{c.get('name', '')} ×{take}" if take > 1 else c.get("name", "")})
        kills_left -= take

    # Добор при округлении долей
    for c in sorted(eligible, key=lambda x: max(0, int(x.get("count", 0))), reverse=True):
        if kills_left <= 0:
            break
        cnt = max(0, int(c.get("count", 0)))
        if cnt <= 0:
            continue
        take = min(cnt, kills_left)
        c["count"] = cnt - take
        if c["count"] <= 0:
            c["alive"] = False
        existing_lost = next((l for l in lost if l.get("id") == c.get("id")), None)
        if existing_lost:
            existing_lost["lost_count"] += take
            tc = existing_lost["lost_count"]
            existing_lost["name"] = f"{c.get('name', '')} ×{tc}" if tc > 1 else c.get("name", "")
        else:
            lost.append({**c, "lost_count": take, "name": f"{c.get('name', '')} ×{take}" if take > 1 else c.get("name", "")})
        kills_left -= take

    state["companions"] = [c for c in state.get("companions", []) if c.get("alive", True) and int(c.get("count", 1)) > 0]
    return lost


def _handle_defeat(
    state: dict,
    team: list,
    fish_gained: int,
    tier: int,
    mitigation: dict,
    balance: dict,
    used_nine_lives: bool,
) -> tuple[List[dict], int]:
    state["wipe_count"] = state.get("wipe_count", 0) + 1
    if used_nine_lives:
        idx = next((i for i, it in enumerate(state.get("inventory", [])) if it.get("item_id") == "nine_lives_charm"), None)
        if idx is not None:
            state["inventory"].pop(idx)
        return [], 0

    tier_cap = calc_tier_max_loss_pct(tier)
    effective_loss_pct = tier_cap * mitigation["loss_pct_mult"]
    lost = apply_account_cat_losses(
        state,
        team,
        raw_loss_pct=effective_loss_pct,
        max_account_ratio=0.50,
        wound_protected=(tier_cap > 0),
        balance=balance,
    )
    comp_pct = balance.get("game", {}).get("wipe_compensation_percent", 20)
    base_comp = max(3, int(max(fish_gained, 25) * 0.01 * comp_pct * mitigation["comp_bonus_mult"])) if (lost or tier >= 5) else 0
    if base_comp > 0:
        state["catnip"] = state.get("catnip", 0) + base_comp
    return lost, base_comp


def run_raid(state: dict, location: dict, team: list, balance: dict) -> dict:
    sync_state(state, int(time.time() * 1000), balance)
    if state.get("energy", 0) < location.get("energy_cost", 0):
        return {"ok": False, "error": "Недостаточно ⚡"}
    if state.get("player_level", 1) < location.get("min_level", 1):
        return {"ok": False, "error": f"Нужен ур. {location.get('min_level')}"}
    state["energy"] -= location.get("energy_cost", 0)

    tp = _calc_team_power(team, state, balance)
    tier = get_location_tier(location)
    rooms = generate_rooms(location, tp, state)

    log: List[str] = []
    wiped = False
    wipe_reason = ""
    outcome = "clean_win"
    fish_gained = 0
    xp_gained = 0
    catnip_comp = 0
    loot: List[dict] = []

    rain = state.get("global_event") and state.get("global_event", {}).get("id") == "rain_with_tails"
    fm = balance.get("global_event", {}).get("fish_multiplier", 1.0) if rain else 1.0
    if state.get("lucky_rod_active"):
        fm *= 2.0
        state["lucky_rod_active"] = False
    club = state.get("club") or {}
    if club.get("bonus_type") == "resources":
        fm *= 1 + club.get("bonus_value", 0) / 100

    loot_bonus = (club.get("bonus_value", 0) / 100) if club.get("bonus_type") == "loot" else 0.0
    for n in state.get("npc_hired", []):
        loot_bonus += n.get("bonus_loot_pct", 0) / 100

    gb = calc_gear_bonuses(state, balance)
    npc_luck = sum(n.get("bonus_luck_flat", 0) for n in state.get("npc_hired", []))
    xp_bonus = sum(n.get("bonus_xp_pct", 0) for n in state.get("npc_hired", [])) / 100
    tl = sum(c.get("stats", {}).get("lck", 0) * max(1, int(c.get("count", 1))) for c in team) + gb["lck"] + npc_luck
    ti = sum(c.get("stats", {}).get("ins", 0) * max(1, int(c.get("count", 1))) for c in team) + gb["ins"]
    mitigation = calc_luck_mitigation(tl)
    loot_bonus += min(0.15, tl * 0.0015)

    nl_used = any(it.get("item_id") == "nine_lives_charm" for it in state.get("inventory", []))
    now = int(time.time() * 1000)

    for room in rooms:
        if wiped:
            break
        if room.get("type") in ("battle", "miniboss"):
            enemy = room.get("enemy_name") or room.get("name") or "Дикий кот"
            wr2 = random.random()
            wc2 = min(0.95, 0.5 + (tp / (tp + room.get("enemy_hp", 1))) * 0.45 + min(0.08, tl * 0.001))
            if wr2 > wc2:
                skirmish_hold_chance = max(0.15, 0.45 + mitigation["retreat_bonus"] - max(0, tier - 5) * 0.06)
                if tier <= 3 or random.random() < skirmish_hold_chance:
                    victim = _choice(team)
                    victim["hp"] = max(1, int(victim.get("hp", 100) * 0.5))
                    victim["wounded"] = True
                    victim["wound_ends_at"] = now + (3 + random.random() * 6) * HOUR
                    log.append(f"🩹 В бою с «{enemy}» {victim.get('name')} ранен, но отряд прорвался")
                    continue
                wiped = True
                if tier <= 5:
                    outcome = "retreat"
                    wipe_reason = f"Отряд отступил перед «{enemy}» (до 5 ур. — без потерь)"
                else:
                    outcome = "defeat"
                    wipe_reason = f"Отряд не выдержал натиска («{enemy}») и отступил"
                break
            xp_gained += 10 + random.randint(0, 15)
            log.append(f"Победа над «{enemy}»")
        if room.get("type") == "stash":
            f = _rand_int(location.get("fish_min", 0), location.get("fish_max", 100))
            fish_gained += f
            log.append(f"Тайник: +{f} 🐟")
        if room.get("type") == "trap":
            f = _rand_int(20, 60)
            fish_gained += f
            if random.random() < max(0.10, 0.30 - min(0.15, tl * 0.001)):
                victim = _choice(team)
                victim["wounded"] = True
                victim["wound_ends_at"] = now + (3 + random.random() * 5) * HOUR
                log.append(f"Ловушка: {victim.get('name')} ранен")
            log.append(f"Ловушка: +{f} 🐟")
        if room.get("type") == "event":
            log.append(f"Событие: {room.get('event_name', '')}")
            if random.random() < min(0.85, 0.5 + tl * 0.002):
                fish_gained += _rand_int(30, 80)
                log.append("Событие удачно")
            else:
                log.append("Событие: пусто")
        if room.get("type") == "altar":
            if random.random() < min(0.85, 0.15 + loot_bonus):
                arts = [a for a in balance.get("artifacts", []) if a.get("type") == "artefact"]
                art = _choice(arts)
                loot.append({"item_id": art["id"], "name": art["name"], "image": art["image"], "type": "artefact"})
                log.append(f"Артефакт: {art['name']}")
        if room.get("type") == "miniboss":
            finds = [a for a in balance.get("artifacts", []) if a.get("type") == "find"]
            find = _choice(finds)
            loot.append({"item_id": find["id"], "name": find["name"], "image": find["image"], "type": "find"})
            log.append(f"Находка: {find['name']}")

    lost_companions: List[dict] = []
    if not wiped:
        base_fish = _rand_int(location.get("fish_min", 0), location.get("fish_max", 100))
        fish_gained += int(base_fish * fm)
        state["fish"] = state.get("fish", 0) + fish_gained
        xp_gained += 20 + random.randint(0, 20)
        xp_gained = int(xp_gained * (1 + xp_bonus))
        state["player_xp"] = state.get("player_xp", 0) + xp_gained
        if 8 <= tier <= 10:
            loc_key_id = roll_location_key_id()
            if loc_key_id:
                loc_key_obj = create_key_item(balance, loc_key_id, idx_seed=len(loot))
                if loc_key_obj:
                    loot.append(loc_key_obj)
                    k_name = loc_key_obj["name"]
                    log.append(f"🔑 На локации найден ключ: {k_name}!")
        for idx, l in enumerate(loot):
            state.setdefault("inventory", []).append({
                "id": f"{l['item_id']}_{int(time.time() * 1000)}_{idx}",
                "item_id": l["item_id"],
                "name": l["name"],
                "image": l["image"],
                "type": l["type"],
                "amount": 1,
            })
        xp_per_level = balance.get("game", {}).get("leveling", {}).get("xp_per_level", 100)
        while state["player_xp"] >= xp_per_level * state.get("player_level", 1):
            state["player_xp"] -= xp_per_level * state["player_level"]
            state["player_level"] = state.get("player_level", 1) + 1
        state["scrap"] = state.get("scrap", 0) + _rand_int(2, 8)
        state["total_raids"] = state.get("total_raids", 0) + 1

        # Шанс победы с частичными потерями (5–15% на 5–10 ур.) с компенсацией 🌿
        if random.random() < calc_win_with_loss_chance(tier, tl):
            risk_loss_pct = min(0.15, max(0.03, 0.15 * mitigation["loss_pct_mult"]))
            lost_companions = apply_account_cat_losses(
                state,
                team,
                raw_loss_pct=risk_loss_pct,
                max_account_ratio=0.50,
                wound_protected=False,
                balance=balance,
            )
            if not lost_companions and len(team) > 1:
                w = _choice([c for c in team if not c.get("is_owner")] or team)
                w["wounded"] = True
                w["hp"] = max(1, int(w.get("hp", 100) * 0.5))
            catnip_comp = max(5, int((4 + tier * 2 + len(lost_companions) * 4) * mitigation["comp_bonus_mult"]))
            state["catnip"] = state.get("catnip", 0) + catnip_comp
            outcome = "win_with_losses"
            log.append(f"⚠️ Победа с риском! Компенсация отряда: +{catnip_comp} 🌿")
    else:
        lost_companions, catnip_comp = _handle_defeat(state, team, fish_gained, tier, mitigation, balance, nl_used)

    state["last_updated"] = int(time.time() * 1000)
    return {
        "ok": True,
        "wiped": wiped,
        "defeated": wiped,
        "outcome": outcome,
        "wipeReason": wipe_reason,
        "defeatReason": wipe_reason,
        "fishGained": fish_gained,
        "xpGained": xp_gained,
        "catnipComp": catnip_comp,
        "loot": loot,
        "log": log,
        "location": location,
        "rooms": rooms,
        "usedNineLives": nl_used,
        "lostCompanions": lost_companions,
        "maxTierLossCapPct": int(calc_tier_max_loss_pct(tier) * 100),
    }
