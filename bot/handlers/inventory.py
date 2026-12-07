import random
import time
from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.state import create_companion
from bot.engine.persistence import load_player_state, save_player_state

router = Router()


def _sell_multiplier(sd: dict) -> float:
    mult = 1.0
    for n in sd.get("npc_hired", []):
        mult += n.get("bonus_sell_pct", 0) / 100
    return mult


def _item_sell_price(item: dict, balance: dict, sd: dict) -> int:
    item_id = item.get("item_id")
    base = 50
    for pool_key in ("artifacts", "gear", "shop_items"):
        found = next((x for x in balance.get(pool_key, []) if x.get("id") == item_id), None)
        if found and found.get("sell_fish"):
            base = found["sell_fish"]
            break
    return int(base * _sell_multiplier(sd))


@router.callback_query(F.data == "screen_inventory")
async def cb_inventory(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    inv = sd.get("inventory", [])
    equipped = sd.get("gear_equipped") or []

    packs = [it for it in inv if it.get("type") == "reward_pack"]
    gears = [it for it in inv if it.get("type") == "gear"]
    usable = [it for it in inv if it.get("item_id") in ("golden_fish", "royal_catnip", "lucky_rod", "case_key")]
    arts = [it for it in inv if it.get("type") == "artefact"]

    lines = [
        "🎒 <b>ИНВЕНТАРЬ</b>",
        f"💰 🐟 {sd.get('fish', 0)} | 🌿 {sd.get('catnip', 0)} | 🧶 {sd.get('scrap', 0)}",
        "",
    ]
    if packs:
        lines.append(f"🎁 <b>Награды (ожидают активации):</b> {len(packs)} шт.")
    if equipped:
        gear_names = [
            f"{g['image']} {g['name']}"
            for g in balance.get("gear", [])
            if g["id"] in equipped
        ]
        lines.append(f"🛡 <b>Надето на отряд:</b> {', '.join(gear_names) or '—'}")
    usable_str = ", ".join(f"{u.get('image', '')} {esc(u.get('name', ''))}" for u in usable[:6]) or "—"
    arts_str = ", ".join(f"{a.get('image', '')} {esc(a.get('name', ''))}" for a in arts[:6]) or "—"
    lines.append(f"🎒 <b>Экипировка в сумке:</b> {len(gears)} шт.")
    lines.append(f"✨ <b>Активируемое:</b> {usable_str}")
    lines.append(f"🏺 <b>Артефакты:</b> {arts_str}")

    buttons = []
    if packs:
        buttons.append([InlineKeyboardButton(text=f"🎁 Активировать награды ({len(packs)})", callback_data="inv_activate_packs")])
    if usable:
        buttons.append([InlineKeyboardButton(text=f"✨ Использовать предметы ({len(usable)})", callback_data="inv_use_menu")])
    buttons.append([InlineKeyboardButton(text="🛡 Экипировка (надеть/снять)", callback_data="inv_gear_menu")])
    if any(it.get("type") != "reward_pack" for it in inv):
        buttons.append([InlineKeyboardButton(text="💰 Продать предметы за 🐟", callback_data="inv_sell_menu")])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="menu")])

    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard(buttons))


@router.callback_query(F.data == "inv_activate_packs")
async def cb_inv_activate_packs(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    inv = sd.get("inventory", [])
    packs = [it for it in inv if it.get("type") == "reward_pack"]
    if not packs:
        await callback.answer("Нет наград для активации")
        await cb_inventory(callback, state, balance, db_session)
        return

    gained_fish, gained_catnip, gained_scrap = 0, 0, 0
    gained_cats = []
    new_inv = []
    for it in inv:
        if it.get("type") != "reward_pack":
            new_inv.append(it)
            continue
        rw = it.get("reward", {})
        gained_fish += int(rw.get("fish", 0))
        gained_catnip += int(rw.get("catnip", 0))
        gained_scrap += int(rw.get("scrap", 0))
        tpl_id = rw.get("cat_tpl_id")
        cnt = int(rw.get("cat_count", 0))
        if tpl_id and cnt > 0:
            tpl = next((c for c in balance.get("companions", []) if c["id"] == tpl_id), None)
            if tpl:
                existing = next((c for c in sd.get("companions", []) if c.get("alive") and c.get("template_id") == tpl_id), None)
                if existing:
                    existing["count"] = max(1, int(existing.get("count", 1))) + cnt
                    if rw.get("indestructible_cat"):
                        existing["indestructible"] = True
                else:
                    sd.setdefault("companions", []).append(create_companion(
                        tpl, {"count": cnt, "indestructible": bool(rw.get("indestructible_cat"))}
                    ))
                gained_cats.append(f"{tpl.get('image', '🐱')} {tpl['name']} ×{cnt}")

    sd["inventory"] = new_inv
    sd["fish"] = sd.get("fish", 0) + gained_fish
    sd["catnip"] = sd.get("catnip", 0) + gained_catnip
    sd["scrap"] = sd.get("scrap", 0) + gained_scrap
    await save_player_state(db_session, callback.from_user.id, state, sd)

    summary = [f"🎉 <b>Активировано наград: {len(packs)}</b>"]
    if gained_fish: summary.append(f"🐟 +{gained_fish}")
    if gained_catnip: summary.append(f"🌿 +{gained_catnip}")
    if gained_scrap: summary.append(f"🧶 +{gained_scrap}")
    if gained_cats: summary.append(f"🐱 В отряд: {', '.join(gained_cats)}")
    await send_screen(callback, "\n".join(summary), keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ В инвентарь", callback_data="screen_inventory")]
    ]))


@router.callback_query(F.data == "inv_gear_menu")
async def cb_inv_gear_menu(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    equipped = list(dict.fromkeys(sd.get("gear_equipped") or []))
    owned_gear_ids = {it.get("item_id") for it in sd.get("inventory", []) if it.get("type") == "gear"}

    lines = [
        "🛡 <b>ЭКИПИРОВКА ОТРЯДА</b>",
        "<i>Каждый вид экипировки можно надеть только в 1 экземпляре.</i>",
        "",
    ]
    buttons = []
    for g in balance.get("gear", []):
        gid = g["id"]
        is_eq = gid in equipped
        in_bag = gid in owned_gear_ids
        if is_eq:
            status = "✅ Надето"
            buttons.append([InlineKeyboardButton(text=f"⬇️ Снять {g['image']} {g['name']}", callback_data=f"inv_gear_unequip_{gid}")])
        elif in_bag:
            status = "🎒 В сумке"
            buttons.append([InlineKeyboardButton(text=f"⬆️ Надеть {g['image']} {g['name']}", callback_data=f"inv_gear_equip_{gid}")])
        else:
            status = "— нет"
        lines.append(f"{g['image']} <b>{esc(g['name'])}</b> — {status}")

    buttons.append([InlineKeyboardButton(text="◀️ В инвентарь", callback_data="screen_inventory")])
    await send_screen(callback, "\n".join(lines), keyboard=build_keyboard(buttons))


@router.callback_query(F.data.startswith("inv_gear_equip_"))
async def cb_inv_gear_equip(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    gid = callback.data.split("_", 3)[3]
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    equipped = list(dict.fromkeys(sd.get("gear_equipped") or []))
    if gid in equipped:
        await callback.answer("Этот предмет уже надет (макс. 1 экземпляр каждого вида).", show_alert=True)
        return
    idx = next((i for i, it in enumerate(sd.get("inventory", [])) if it.get("item_id") == gid and it.get("type") == "gear"), None)
    if idx is None:
        await callback.answer("Такой экипировки нет в сумке.", show_alert=True)
        return
    sd["inventory"].pop(idx)
    equipped.append(gid)
    sd["gear_equipped"] = equipped
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await cb_inv_gear_menu(callback, state, balance, db_session)


@router.callback_query(F.data.startswith("inv_gear_unequip_"))
async def cb_inv_gear_unequip(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    gid = callback.data.split("_", 3)[3]
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    equipped = list(dict.fromkeys(sd.get("gear_equipped") or []))
    if gid not in equipped:
        await callback.answer("Этот предмет не надет.")
        return
    tpl = next((g for g in balance.get("gear", []) if g["id"] == gid), None)
    equipped.remove(gid)
    sd["gear_equipped"] = equipped
    if tpl:
        sd.setdefault("inventory", []).append({
            "id": f"gear_{gid}_{int(time.time() * 1000)}",
            "item_id": gid,
            "name": tpl["name"],
            "image": tpl["image"],
            "type": "gear",
            "amount": 1,
        })
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await cb_inv_gear_menu(callback, state, balance, db_session)


@router.callback_query(F.data == "inv_use_menu")
async def cb_inv_use_menu(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    usable_ids = ("golden_fish", "royal_catnip", "lucky_rod", "case_key")
    counts = {}
    for it in sd.get("inventory", []):
        iid = it.get("item_id")
        if iid in usable_ids:
            counts[iid] = counts.get(iid, 0) + 1
    if not counts:
        await send_screen(callback, "Нет предметов для активации.", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ В инвентарь", callback_data="screen_inventory")]
        ]))
        return
    names = {
        "golden_fish": "🐟 Золотая рыбка (+120 XP и +150 🐟)",
        "royal_catnip": "🌿 Королевский куст мяты (+35 🌿)",
        "lucky_rod": "🎣 Счастливая удочка (×2 🐟 в след. вылазке)",
        "case_key": "🗝 Ключ кейса (открыть кейс)",
    }
    buttons = [
        [InlineKeyboardButton(text=f"{names[iid]} [×{cnt}]", callback_data=f"inv_use_{iid}")]
        for iid, cnt in counts.items()
    ]
    buttons.append([InlineKeyboardButton(text="◀️ В инвентарь", callback_data="screen_inventory")])
    await send_screen(callback, "✨ <b>Выберите предмет для активации:</b>", keyboard=build_keyboard(buttons))


@router.callback_query(F.data.startswith("inv_use_"))
async def cb_inv_use_apply(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    iid = callback.data.split("_", 2)[2]
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    idx = next((i for i, it in enumerate(sd.get("inventory", [])) if it.get("item_id") == iid), None)
    if idx is None:
        await callback.answer("Предмет не найден")
        return
    sd["inventory"].pop(idx)
    if iid == "golden_fish":
        sd["player_xp"] = sd.get("player_xp", 0) + 120
        sd["fish"] = sd.get("fish", 0) + 150
        xp_per_level = balance.get("game", {}).get("leveling", {}).get("xp_per_level", 100)
        while sd["player_xp"] >= xp_per_level * sd.get("player_level", 1):
            sd["player_xp"] -= xp_per_level * sd["player_level"]
            sd["player_level"] = sd.get("player_level", 1) + 1
        msg = "🐟 Золотая рыбка активирована: +120 XP и +150 🐟!"
    elif iid == "royal_catnip":
        sd["catnip"] = sd.get("catnip", 0) + 35
        msg = "🌿 Королевский куст мяты: +35 🌿!"
    elif iid == "lucky_rod":
        sd["lucky_rod_active"] = True
        msg = "🎣 Счастливая удочка активирована: следующая вылазка даст ×2 🐟!"
    elif iid == "case_key":
        fish_win = random.randint(150, 400)
        catnip_win = random.randint(10, 35)
        sd["fish"] = sd.get("fish", 0) + fish_win
        sd["catnip"] = sd.get("catnip", 0) + catnip_win
        msg = f"🗝 Кейс открыт! Выпало: +{fish_win} 🐟 и +{catnip_win} 🌿!"
    else:
        msg = "Предмет использован."
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, msg, keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ В инвентарь", callback_data="screen_inventory")]
    ]))


@router.callback_query(F.data == "inv_sell_menu")
async def cb_inv_sell_menu(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    sellable = [it for it in sd.get("inventory", []) if it.get("type") != "reward_pack"]
    if not sellable:
        await send_screen(callback, "Нет предметов для продажи.", keyboard=build_keyboard([
            [InlineKeyboardButton(text="◀️ В инвентарь", callback_data="screen_inventory")]
        ]))
        return
    grouped = {}
    for it in sellable:
        iid = it.get("item_id")
        if iid not in grouped:
            grouped[iid] = {"item": it, "count": 0}
        grouped[iid]["count"] += 1
    buttons = []
    for iid, entry in list(grouped.items())[:10]:
        price = _item_sell_price(entry["item"], balance, sd)
        buttons.append([InlineKeyboardButton(
            text=f"💰 Продать {entry['item'].get('name', iid)} [×{entry['count']}] (+{price} 🐟)",
            callback_data=f"inv_sell_{iid}",
        )])
    buttons.append([InlineKeyboardButton(text="◀️ В инвентарь", callback_data="screen_inventory")])
    await send_screen(callback, "💰 <b>ПРОДАЖА ПРЕДМЕТОВ</b> (нажмите для продажи 1 шт.):", keyboard=build_keyboard(buttons))


@router.callback_query(F.data.startswith("inv_sell_"))
async def cb_inv_sell_apply(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    iid = callback.data.split("_", 2)[2]
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    idx = next((i for i, it in enumerate(sd.get("inventory", [])) if it.get("item_id") == iid and it.get("type") != "reward_pack"), None)
    if idx is None:
        await callback.answer("Предмет не найден")
        return
    item = sd["inventory"].pop(idx)
    price = _item_sell_price(item, balance, sd)
    sd["fish"] = sd.get("fish", 0) + price
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await callback.answer(f"Продано за +{price} 🐟")
    await cb_inv_sell_menu(callback, state, balance, db_session)
