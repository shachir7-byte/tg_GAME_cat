import time
from typing import Dict, Any, List, Tuple

MIN = 60 * 1000
HOUR = 60 * MIN
DAY = 24 * HOUR


def sync_state(state: dict, now: int = None, balance: dict = None) -> dict:
    if now is None:
        now = int(time.time() * 1000)
    balance = balance or {}
    last = state.get("last_updated", now)
    diff = now - last
    if diff <= 0:
        return state

    dm = diff / MIN
    dh = diff / HOUR

    eng_cfg = balance.get("energy", {})
    regen = eng_cfg.get("regen_per_min", 1)
    club = state.get("club")
    if club and club.get("bonus_type") == "energy_regen":
        regen += club.get("bonus_value", 0)
    energy = state.get("energy", 100) + dm * regen
    cap = state.get("energy_cap") or eng_cfg.get("cap", 100)
    if energy > cap:
        energy = cap
    state["energy"] = round(energy * 100) / 100

    # Пассивный доход города в 🐟 (ограничен 24 ч накопления офлайн)
    if state.get("starter_picked"):
        per_hour = calc_passive_fish_per_hour(state, balance)
        dh_capped = min(24.0, dh)
        acc = state.get("passive_fish_accrued", 0.0) + dh_capped * per_hour
        whole = int(acc)
        if whole > 0:
            state["fish"] = state.get("fish", 0) + whole
            acc -= whole
        state["passive_fish_accrued"] = round(acc, 4)

    def _heal_wound(cat: dict) -> None:
        if cat.get("wounded") and cat.get("wound_ends_at") and now >= cat["wound_ends_at"]:
            if cat.get("hp", 0) > 0:
                cat["wounded"] = False
                cat["wound_ends_at"] = None
                cat["hp"] = cat.get("max_hp", 100)

    if state.get("owner_cat"):
        _heal_wound(state["owner_cat"])
    for c in state.get("companions", []):
        _heal_wound(c)

    ge = state.get("global_event")
    if ge and ge.get("expires_at") and now >= ge["expires_at"]:
        state["global_event"] = None

    for cat in [state.get("owner_cat")] + state.get("companions", []):
        if cat and cat.get("premium_debuff_ends_at") and now >= cat["premium_debuff_ends_at"]:
            cat["premium_debuff_ends_at"] = None

    state["last_updated"] = now
    return state


def get_effective_stats(cat: dict, balance: dict) -> dict:
    count = max(1, int(cat.get("count", 1)))
    str_v = cat["stats"]["str"] * count
    agi = cat["stats"]["agi"] * count
    end = cat["stats"]["end"] * count
    lck = cat["stats"]["lck"] * count
    ins = cat["stats"]["ins"] * count

    if cat.get("wounded"):
        m = 0.8
        str_v *= m; agi *= m; end *= m; lck *= m; ins *= m

    if cat.get("premium_debuff_ends_at"):
        m = 1 - balance.get("premium", {}).get("debuff_percent", 50) / 100
        str_v *= m; agi *= m; end *= m; lck *= m; ins *= m

    if cat.get("injuries", 0) > 0:
        m = 1 - cat["injuries"] * 0.01
        str_v *= m; agi *= m; end *= m; lck *= m; ins *= m

    return {"str": str_v, "agi": agi, "end": end, "lck": lck, "ins": ins}


def calc_gear_bonuses(state: dict, balance: dict) -> dict:
    """Sum stat bonuses from equipped gear (1 copy per item_id max)."""
    equipped = state.get("gear_equipped") or []
    if isinstance(equipped, dict):
        equipped_ids = list(equipped.values())
    else:
        equipped_ids = list(dict.fromkeys(equipped))
    gear_map = {g["id"]: g for g in balance.get("gear", [])}
    totals = {"str": 0, "agi": 0, "end": 0, "lck": 0, "ins": 0}
    for gid in equipped_ids:
        g = gear_map.get(gid)
        if not g:
            continue
        totals["str"] += g.get("bonus_str", 0)
        totals["agi"] += g.get("bonus_agi", 0)
        totals["end"] += g.get("bonus_end", 0)
        totals["lck"] += g.get("bonus_lck", 0)
        totals["ins"] += g.get("bonus_ins", 0)
    return totals


def calc_squad_power(state: dict, balance: dict) -> int:
    team = []
    if state.get("owner_cat"):
        team.append(state["owner_cat"])
    for c in state.get("companions", []):
        if c.get("alive") and c.get("hp", 100) > 0:
            team.append(c)
    p = 0.0
    for c in team:
        st = get_effective_stats(c, balance)
        p += st["str"] + st["agi"] + st["end"] + st["lck"] + st["ins"]
    gb = calc_gear_bonuses(state, balance)
    p += gb["str"] + gb["agi"] + gb["end"] + gb["lck"] + gb["ins"]
    club = state.get("club")
    if club and club.get("bonus_type") == "str":
        p *= 1 + club.get("bonus_value", 0) / 100
    for n in state.get("npc_hired", []):
        p += n.get("bonus_str", 0)
    return int(p)


def calc_energy_cap(state: dict, balance: dict) -> int:
    cap = balance.get("energy", {}).get("cap", 100)
    for n in state.get("npc_hired", []):
        cap += n.get("bonus_energy_cap", 0)
    club = state.get("club")
    if club and club.get("bonus_type") == "energy_cap":
        cap += club.get("bonus_value", 0)
    return cap


def calc_passive_fish_per_hour(state: dict, balance: dict) -> float:
    """Base city passive + cat passive bonuses + Вожаки passive bonuses + club resources %."""
    per_hour = float(balance.get("game", {}).get("passive_income_per_hour", 24))
    for c in state.get("companions", []):
        if c.get("alive") and c.get("passive_fish_per_hour"):
            per_hour += float(c["passive_fish_per_hour"]) * max(1, int(c.get("count", 1)))
    for n in state.get("npc_hired", []):
        per_hour += float(n.get("bonus_passive_fish", 0))
    club = state.get("club")
    if club and club.get("bonus_type") == "resources":
        per_hour *= 1 + club.get("bonus_value", 0) / 100
    return round(per_hour, 1)


def calc_npc_capacity(state: dict, balance: dict) -> int:
    base = 3
    extra = (state.get("player_level", 1) // 2) * balance.get("leveling", {}).get("slots_per_2_levels", 1)
    return min(10, base + extra)
