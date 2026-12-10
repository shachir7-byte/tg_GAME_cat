import html
import time
import random
from datetime import datetime
from typing import List, Optional
from zoneinfo import ZoneInfo

DAY_MS = 24 * 60 * 60 * 1000
MSK = ZoneInfo("Europe/Moscow")

KEY_META_FALLBACK = {
    "case_key": ("🗝️ Чёрный ключ (Ур.1)", "🗝️"),
    "silver_key": ("🥈 Серебряный ключ (Ур.2)", "🥈"),
    "gold_key": ("🥇 Золотой ключ (Ур.3)", "🥇"),
}


def format_item_label(item: dict, escape_html: bool = True) -> str:
    """Форматирует название предмета без дублирования стартового эмодзи."""
    img = (item.get("image") or "").strip()
    name = (item.get("name") or "").strip()
    base_img = img.rstrip("\ufe0f")
    safe_name = html.escape(name, quote=False) if escape_html else name
    if not img:
        return safe_name
    if (base_img and name.startswith(base_img)) or name.startswith(("🗝", "🥈", "🥇")):
        return safe_name
    return f"{img} {safe_name}".strip()


def format_stacked_items(items: list[dict], limit: int = 8, escape_html: bool = True) -> str:
    """Группирует одинаковые предметы в строку формата `название ×N`."""
    if not items:
        return "—"
    grouped: dict[str, dict] = {}
    for it in items:
        key = str(it.get("item_id") or it.get("name") or "")
        qty = max(1, int(it.get("amount", 1) or 1))
        if key not in grouped:
            grouped[key] = {"item": it, "count": 0}
        grouped[key]["count"] += qty
    entries = list(grouped.values())
    parts = []
    for entry in entries[:limit]:
        label = format_item_label(entry["item"], escape_html=escape_html)
        cnt = entry["count"]
        parts.append(f"{label} ×{cnt}" if cnt > 1 else label)
    if len(entries) > limit:
        parts.append(f"и ещё {len(entries) - limit}")
    return ", ".join(parts)


def create_key_item(balance: dict, item_id: str, idx_seed: int = 0) -> Optional[dict]:
    """Создаёт объект ключа для инвентаря по конфигу магазина."""
    tpl = next((x for x in balance.get("shop_items", []) if x.get("id") == item_id), None)
    fb_name, fb_img = KEY_META_FALLBACK.get(item_id, (item_id, "🗝️"))
    name = tpl["name"] if tpl else fb_name
    img = "" if name.startswith(("🗝", "🥈", "🥇")) else (tpl.get("image", fb_img) if tpl else fb_img)
    return {
        "id": f"{item_id}_{int(time.time() * 1000)}_{idx_seed}",
        "item_id": item_id,
        "name": name,
        "image": img,
        "type": "key",
        "amount": 1,
    }


def roll_location_key_id() -> Optional[str]:
    """Шансы ключа на локациях 8–10: чёрный 50%, серебро 25%, золото 5%."""
    r = random.random()
    if r < 0.05:
        return "gold_key"
    if r < 0.30:
        return "silver_key"
    if r < 0.80:
        return "case_key"
    return None


def roll_boss_key_id() -> Optional[str]:
    """Шанс дропа 1 ключа с босса — 40% (пропорция чёрный:серебро:золотой = 50:25:5)."""
    if random.random() >= 0.40:
        return None
    return random.choices(["case_key", "silver_key", "gold_key"], weights=[50, 25, 5], k=1)[0]

from bot.engine.timers import sync_state


def calc_daily_income(state: dict, balance: dict) -> float:
    rng = balance.get("game", {}).get("daily_income_range", [520, 600])
    return rng[0] + random.random() * (rng[1] - rng[0])


def pay_salaries(state: dict, balance: dict) -> List[dict]:
    """Зарплаты вожаков отменены: вожаки работают без списания 🐟 до месячного вайпа."""
    sync_state(state, int(time.time() * 1000), balance)
    return []


def hire_npc(state: dict, npc_id: str, npc_template: dict, balance: dict) -> dict:
    from bot.engine.timers import calc_npc_capacity
    cap = calc_npc_capacity(state, balance)
    cur = len(state.get("npc_hired", []))
    if cur >= cap:
        return {"ok": False, "error": "Нет свободных слотов вожаков"}
    if any(n.get("template_id") == npc_id for n in state.get("npc_hired", [])):
        return {"ok": False, "error": "Этот вожак уже в команде"}
    cost = npc_template.get("hire_cost", 0)
    if state.get("fish", 0) < cost:
        return {"ok": False, "error": f"Недостаточно 🐟 (нужно {cost}, есть {state.get('fish', 0)})"}
    state["fish"] -= cost
    npc = {
        "id": f"npc_{npc_id}_{int(time.time() * 1000)}",
        "template_id": npc_id,
        "name": npc_template["name"],
        "image": npc_template["image"],
        "hired_at": int(time.time() * 1000),
        "salary_per_day": 0,
        "bonus_str": npc_template.get("bonus_str", 0),
        "bonus_loot_pct": npc_template.get("bonus_loot_pct", 0),
        "bonus_energy_cap": npc_template.get("bonus_energy_cap", 0),
        "bonus_sell_pct": npc_template.get("bonus_sell_pct", 0),
        "bonus_xp_pct": npc_template.get("bonus_xp_pct", 0),
        "bonus_passive_fish": npc_template.get("bonus_passive_fish", 0),
        "bonus_luck_flat": npc_template.get("bonus_luck_flat", 0),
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
    return {"ok": False, "error": "Вожак не найден"}


def buy_shop_item(state: dict, item: dict, balance: dict, qty: int = 1, currency: str = "default") -> dict:
    qty = max(1, int(qty))
    item_id = item.get("id")
    use_alt_catnip = currency == "catnip_alt" and item.get("cost_catnip_alt") is not None
    daily_limit = None if use_alt_catnip else item.get("daily_limit")
    if daily_limit:
        today = datetime.now(MSK).strftime("%Y-%m-%d")
        buys = state.setdefault("daily_key_buys", {})
        day_rec = buys.get(today, {})
        bought_today = int(day_rec.get(item_id, 0))
        if bought_today + qty > daily_limit:
            rem = max(0, daily_limit - bought_today)
            return {
                "ok": False,
                "error": f"Лимит на сегодня за 🐟: {daily_limit} шт./сутки (осталось: {rem} шт.). За 🌿 — без лимита!",
            }

    if use_alt_catnip:
        cost_fish = None
        cost_catnip = int(item.get("cost_catnip_alt", 0)) * qty
    else:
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

    if daily_limit:
        today = datetime.now(MSK).strftime("%Y-%m-%d")
        buys = state.setdefault("daily_key_buys", {})
        # Оставляем только сегодняшнюю дату, чтобы словарь не рос бесконечно
        state["daily_key_buys"] = {today: {**buys.get(today, {}), item_id: int(buys.get(today, {}).get(item_id, 0)) + qty}}

    amount = item.get("amount", 1) * qty
    if item_id == "whiskers_pack":
        state["whiskers"] = state.get("whiskers", 0) + amount
    elif item_id == "energy_milk":
        cap = state.get("energy_cap") or balance.get("energy", {}).get("cap", 100)
        state["energy"] = min(cap, state.get("energy", 0) + amount)
    else:
        for idx in range(amount):
            if item.get("type") == "key":
                key_obj = create_key_item(balance, item_id, idx_seed=idx)
                if key_obj:
                    state.setdefault("inventory", []).append(key_obj)
                    continue
            name_val = item["name"]
            img_val = item.get("image", "🗝️")
            if img_val and name_val.startswith(img_val.rstrip("\ufe0f")):
                img_val = ""
            state.setdefault("inventory", []).append({
                "id": f"{item_id}_{int(time.time() * 1000)}_{idx}",
                "item_id": item_id,
                "name": name_val,
                "image": img_val,
                "type": item.get("type", "consumable"),
                "amount": 1,
            })
    return {"ok": True, "qty": qty, "amount": amount}


def heal_cat(state: dict, cat: dict, heal_tier: dict, whiskers_spent: int = None) -> dict:
    """Лечение кота за ✂️ Усы по тиру 💊 (или явным количеством усов для совместимости)."""
    cost = whiskers_spent if whiskers_spent is not None else int(heal_tier.get("cost_whiskers", 1))
    if "heal_hp" in heal_tier:
        hp_restored = int(heal_tier["heal_hp"])
    else:
        mult = heal_tier.get("mult", 1.0)
        hp_restored = int(cost * 10 * mult)
    before = int(cat.get("hp", 0))
    max_hp = int(cat.get("max_hp", 100))
    cat["hp"] = min(max_hp, before + hp_restored)
    actual_restored = cat["hp"] - before
    cat["wounded"] = False
    cat["wound_ends_at"] = None
    state["whiskers"] = max(0, state.get("whiskers", 0) - cost)
    return {"hpRestored": actual_restored, "newHp": cat["hp"], "whiskersSpent": cost}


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
    state["shop_inventory"] = list(shop_items)
    state["shop_last_rotation"] = now
    return state["shop_inventory"]


def check_salary_cap(state: dict, balance: dict) -> bool:
    return True
