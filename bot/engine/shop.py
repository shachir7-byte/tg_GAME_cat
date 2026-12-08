import time
from typing import Dict, Any, List

from bot.engine.economy import buy_shop_item as _econ_buy, rotate_shop_if_needed

DAY_MS = 24 * 60 * 60 * 1000


def get_shop_inventory(state: dict, balance: dict, shop_items: list, now: int = None) -> list:
    return rotate_shop_if_needed(state, balance, shop_items, now)


def buy_item(state: dict, item: dict, balance: dict = None, qty: int = 1, currency: str = "default") -> dict:
    return _econ_buy(state, item, balance or {}, qty=qty, currency=currency)


def time_to_rotation(state: dict, now: int = None) -> dict:
    if now is None:
        now = int(time.time() * 1000)
    last = state.get("shop_last_rotation") or 0
    remaining = max(0, DAY_MS - (now - last))
    return {"last": last, "remaining": remaining, "ready": remaining <= 0}
