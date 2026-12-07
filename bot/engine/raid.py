import random
import time
from typing import Dict, Any, List, Tuple

from bot.engine.timers import sync_state, get_effective_stats, calc_gear_bonuses, HOUR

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


def generate_rooms(location: dict, team_power: float, state: dict) -> list:
    count = _rand_int(2, 4)
    rooms = [{"type": "battle", "name": "Вход", "enemy_hp": int(team_power * 1.5)}]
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


def _handle_wipe(state: dict, team: list, fish_gained: int, balance: dict, used_nine_lives: bool) -> List[dict]:
    state["wipe_count"] = state.get("wipe_count", 0) + 1
    if used_nine_lives:
        idx = next((i for i, it in enumerate(state.get("inventory", [])) if it.get("item_id") == "nine_lives_charm"), None)
        if idx is not None:
            state["inventory"].pop(idx)
        return []
    survivors = []
    lost = []
    for cat in team:
        if cat.get("is_owner"):
            survivors.append(cat)
            cat["injuries"] = min(3, cat.get("injuries", 0) + 1)
        elif _is_protected_cat(cat):
            cat["hp"] = 0
            cat["wounded"] = True
            if cat.get("premium"):
                cat["premium_debuff_ends_at"] = int(time.time() * 1000) + balance.get("premium", {}).get("debuff_hours", 24) * HOUR
            survivors.append(cat)
        else:
            lost.append(cat)
    state["companions"] = [c for c in state.get("companions", []) if any(s.get("id") == c.get("id") for s in survivors)]
    if state.get("owner_cat"):
        oc = next((s for s in survivors if s.get("id") == state["owner_cat"].get("id")), None)
        state["owner_cat"] = oc or state["owner_cat"]
    state["catnip"] = state.get("catnip", 0) + int(fish_gained * 0.01 * balance.get("game", {}).get("wipe_compensation_percent", 20))
    return lost


def run_raid(state: dict, location: dict, team: list, balance: dict) -> dict:
    sync_state(state, int(time.time() * 1000), balance)
    if state.get("energy", 0) < location.get("energy_cost", 0):
        return {"ok": False, "error": "Недостаточно ⚡"}
    if state.get("player_level", 1) < location.get("min_level", 1):
        return {"ok": False, "error": f"Нужен ур. {location.get('min_level')}"}
    state["energy"] -= location.get("energy_cost", 0)

    tp = _calc_team_power(team, state, balance)
    rooms = generate_rooms(location, tp, state)

    log: List[str] = []
    wiped = False
    wipe_reason = ""
    fish_gained = 0
    xp_gained = 0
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
    fr = 0.0
    if _has_dorado(state, balance):
        fr = next(f for f in balance.get("foods", []) if f.get("id") == "dorado").get("wipe_reduce", 0)
    wc = calc_wipe_chance(location.get("danger", 0), tl, ti, fr)

    nl_used = any(it.get("item_id") == "nine_lives_charm" for it in state.get("inventory", []))
    now = int(time.time() * 1000)

    for room in rooms:
        if wiped:
            break
        if room.get("type") in ("battle", "miniboss"):
            wr2 = random.random()
            wc2 = 0.5 + (tp / (tp + room.get("enemy_hp", 1))) * 0.5
            if wr2 > wc2:
                if location.get("wipe") or location.get("danger", 0) >= 3:
                    wiped = True
                    wipe_reason = f"Поражение: {room.get('enemy_name', '')}"
                    break
                victim = _choice(team)
                victim["hp"] = int(victim.get("hp", 100) * 0.5)
                victim["wounded"] = True
                victim["wound_ends_at"] = now + (3 + random.random() * 9) * HOUR
                log.append(f"{victim.get('name')} ранён")
                continue
            xp_gained += 10 + random.randint(0, 15)
            log.append(f"Победа над {room.get('enemy_name', '')}")
        if room.get("type") == "stash":
            f = _rand_int(location.get("fish_min", 0), location.get("fish_max", 100))
            fish_gained += f
            log.append(f"Тайник: +{f} 🐟")
        if room.get("type") == "trap":
            f = _rand_int(20, 60)
            fish_gained += f
            if random.random() < 0.3:
                victim = _choice(team)
                victim["wounded"] = True
                victim["wound_ends_at"] = now + (3 + random.random() * 5) * HOUR
                log.append(f"Ловушка: {victim.get('name')} ранён")
            log.append(f"Ловушка: +{f} 🐟")
        if room.get("type") == "event":
            log.append(f"Событие: {room.get('event_name', '')}")
            if random.random() < 0.5:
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
    else:
        lost_companions = _handle_wipe(state, team, fish_gained, balance, nl_used)

    state["last_updated"] = int(time.time() * 1000)
    return {
        "ok": True,
        "wiped": wiped,
        "wipeReason": wipe_reason,
        "fishGained": fish_gained,
        "xpGained": xp_gained,
        "loot": loot,
        "log": log,
        "location": location,
        "rooms": rooms,
        "usedNineLives": nl_used,
        "lostCompanions": lost_companions,
    }
