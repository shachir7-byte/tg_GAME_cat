import time
import json
import os
from typing import Optional, Dict, Any

STORAGE_KEY = "kotograd_v1"


def create_initial_state() -> Dict[str, Any]:
    now = int(time.time() * 1000)
    return {
        "version": 1,
        "created_at": now,
        "last_updated": now,
        "nickname": None,
        "club": None,
        "player_level": 1,
        "player_xp": 0,
        "fish": 200,
        "catnip": 50,
        "whiskers": 50,
        "scrap": 0,
        "energy": 100,
        "energy_cap": 100,
        "owner_cat": None,
        "companions": [],
        "npc_hired": [],
        "shop_last_rotation": None,
        "shop_inventory": [],
        "global_event": None,
        "inventory": [],
        "gear_equipped": {},
        "has_seen_intro": False,
        "starter_picked": False,
        "easter_used": False,
        "wipe_count": 0,
        "total_raids": 0,
        "passive_fish_accrued": 0.0,
    }


def create_companion(template: dict, overrides: Optional[dict] = None) -> dict:
    overrides = overrides or {}
    return {
        "id": overrides.get("id") or f"{template['id']}_{int(time.time() * 1000)}",
        "template_id": template["id"],
        "name": template["name"],
        "rarity": template["rarity"],
        "image": template["image"],
        "count": int(overrides.get("count", 1)),
        "level": 1,
        "xp": 0,
        "hp": 100,
        "max_hp": 100,
        "fatigue": 0,
        "wounded": False,
        "wound_ends_at": None,
        "injuries": 0,
        "stats": dict(template["stats"]),
        "bonus": template.get("bonus", ""),
        "quirk": template.get("quirk"),
        "salary_per_day": template.get("salary_per_day", 0),
        "premium": bool(template.get("premium", False)),
        "cost_fish": template.get("cost_fish", 0),
        "cost_catnip": template.get("cost_catnip", 0),
        "is_owner": bool(template.get("is_owner", False)),
        "alive": True,
        **overrides,
    }


def create_npc(template_id: str, npc_template: dict) -> dict:
    return {
        "id": f"npc_{template_id}_{int(time.time() * 1000)}",
        "template_id": template_id,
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
    }


def load_balance(path: str = "data/balance.json") -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def reset_save() -> None:
    try:
        os.remove(STORAGE_KEY)
    except FileNotFoundError:
        pass
