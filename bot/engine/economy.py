import time
import random
from typing import Dict, Any, List, Tuple

DAY_MS = 24 * 60 * 60 * 1000

from bot.engine.timers import sync_state


def calc_daily_income(state: dict, balance: dict) -> float:
    rng = balance.get("game", {}).get("daily_income_range", [520, 600])
    return rng[0] + random.random() * (rng[1] - rng[0])


def pay_salaries(state: dict, balance: dict) -> List[dict]:
    sync_state(state, int(time.time() * 1000), balance)
    now = int(time.time() * 1000)
    last_pay = state.get("_last_payday", state.get("created_at", now))
    days = int((now - last_pay) // DAY_MS)
    if days < 1:
        return []
    state["_last_payday"] = now
    gone: List[dict] = []
    for n in state.get("npc_hired", []):
        if n.get("on_leave"):
            continue
        cost = n.get("salary_per_day", 0) * days
        if state.get("fish", 0) >= cost:
            state["fish"] -= cost
            n["debt"] = 0
        else:
            n["debt"] = n.get("debt", 0) + cost
            n["on_leave"] = True
            n["leave_ends_at"] = now + DAY_MS
            gone.append(n)
    return gone


def hire_npc(state: dict, npc_id: str, npc_template: dict, balance: dict) -> dict:
    from bot.engine.timers import calc_npc_capacity
    cap = calc_npc_capacity(state, balance)
    cur = len([n for n in state.get("npc_hired", []) if not n.get("on_leave")])
    if cur >= cap:
        return {"ok": False, "error": "Нет слотов НПС"}
    cost = npc_template.get("hire_cost", 0)
    if state.get("fish", 0) < cost:
        return {"ok": False, "error": "Недостаточно 🐟"}
    state["fish"] -= cost
    npc = {
        "id": f"npc_{npc_id}_{int(time.time() * 1000)}",
        "template_id": npc_id,
        "name": npc_template["name"],
        "image": npc_template["image"],
        "hired_at": int(time.time() * 1000),
        "salary_per_day": npc_template["salary_per_day"],
        "bonus_str": npc_template.get("bonus_str", 0),
        "bonus_loot_pct": npc_template.get("bonus_loot_pct", 0),
        "bonus_energy_cap": npc_template.get("bonus_energy_cap", 0),
        "bonus_sell_pct": npc_template.get("bonus_sell_pct", 0),
        "secret_room_chance": npc_template.get("secret_room_chance", 0),
        "temp_npc_chance": npc_template.get("temp_npc_chance", 0),
        "on_leave": False,
        "leave_ends_at": None,
        "debt": 0,
        "desc": npc_template.get("desc", ""),
    }
    state.setdefault("npc_hired", []).append(npc)
    return {"ok": True, "npc": npc}


def fire_npc(state: dict, npc_id: str) -> dict:
    for i, n in enumerate(state.get("npc_hired", [])):
        if n["id"] == npc_id:
            state["npc_hired"].pop(i)
            return {"ok": True}
    return {"ok": False, "error": "НПС не найден"}


def buy_shop_item(state: dict, item: dict, balance: dict, qty: int = 1) -> dict:
    qty = max(1, int(qty))
    cost_fish = (item.get("cost_fish") or 0) * qty if item.get("cost_fish") is not None else None
    cost_catnip = (item.get("cost_catnip") or 0) * qty if item.get("cost_catnip") is not None else None
    if cost_fish is not None and state.get("fish", 0) < cost_fish:
        return {"ok": False, "error": f"Недостаточно 🐟 (нужно {cost_fish}, есть {state.get('fish', 0)})"}
    if cost_catnip is not None and state.get("catnip", 0) < cost_catnip:
        return {"ok": False, "error": f"Недостаточно 🌿 (нужно {cost_catnip}, есть {state.get('catnip', 0)})"}
    if cost_fish is not None:
        state["fish"] -= cost_fish
    if cost_catnip is not None:
        state["catnip"] -= cost_catnip

    item_id = item.get("id")
    amount = item.get("amount", 1) * qty
    if item_id == "whiskers_pack":
        state["whiskers"] = state.get("whiskers", 0) + amount
    elif item_id == "energy_milk":
        cap = state.get("energy_cap") or balance.get("energy", {}).get("cap", 100)
        state["energy"] = min(cap, state.get("energy", 0) + amount)
    else:
        for idx in range(amount):
            state.setdefault("inventory", []).append({
                "id": f"{item_id}_{int(time.time() * 1000)}_{idx}",
                "item_id": item_id,
                "name": item["name"],
                "type": item.get("type", "consumable"),
                "amount": 1,
            })
    return {"ok": True, "qty": qty, "amount": amount}


def heal_cat(state: dict, cat: dict, food: dict, whiskers_spent: int) -> dict:
    mult = food.get("mult", 1.0)
    hp_restored = int(whiskers_spent * 10 * mult)
    cat["hp"] = min(cat.get("max_hp", 100), cat.get("hp", 0) + hp_restored)
    cat["wounded"] = False
    cat["wound_ends_at"] = None
    state["whiskers"] = max(0, state.get("whiskers", 0) - whiskers_spent)
    return {"hpRestored": hp_restored, "newHp": cat["hp"]}


def sell_loot(state: dict, item_id: str, qty: int, price_per_unit: int) -> dict:
    total = price_per_unit * qty
    state["fish"] = state.get("fish", 0) + total
    removed = 0
    new_inv = []
    for it in state.get("inventory", []):
        if it.get("item_id") == item_id and removed < qty:
            removed += 1
            continue
        new_inv.append(it)
    state["inventory"] = new_inv
    return {"ok": True, "fish_gained": total}


def rotate_shop_if_needed(state: dict, balance: dict, shop_items: list, now: int = None) -> list:
    if now is None:
        now = int(time.time() * 1000)
    last = state.get("shop_last_rotation") or 0
    if now - last >= DAY_MS or not state.get("shop_inventory"):
        shuffled = list(shop_items)
        random.shuffle(shuffled)
        state["shop_inventory"] = shuffled[:4]
        state["shop_last_rotation"] = now
    return state.get("shop_inventory", [])


def check_salary_cap(state: dict, balance: dict) -> bool:
    total = sum(n.get("salary_per_day", 0) for n in state.get("npc_hired", []))
    daily = balance.get("game", {}).get("daily_income_range", [520, 600])[0]
    return total <= daily * 0.60
