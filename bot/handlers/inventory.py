import random
import time
from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.state import create_companion
from bot.engine.timers import get_effective_stats, calc_gear_bonuses
from bot.engine.economy import format_item_label, format_stacked_items, create_key_item
from bot.engine.persistence import load_player_state, save_player_state

router = Router()

USABLE_IDS = ("golden_fish", "royal_catnip", "lucky_rod", "case_key", "silver_key", "gold_key")
CASE_KEY_TIERS = {"case_key": 1, "silver_key": 2, "gold_key": 3}


class InventoryStates(StatesGroup):
    OPEN_CASES_QTY = State()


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
    usable = [it for it in inv if it.get("item_id") in USABLE_IDS]
    arts = [it for it in inv if it.get("type") == "artefact"]

    lines = [
        "🎒 <b>ИНВЕНТАРЬ</b>",
        f"💰 🐟 {sd.get('fish', 0)} | 🌿 {sd.get('catnip', 0)} | 🩹 {sd.get('whiskers', 0)} | 🧶 {sd.get('scrap', 0)}",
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
    gear_detail = f" ({format_stacked_items(gears, limit=5)})" if gears else ""
    lines.append(f"🎒 <b>Экипировка в сумке:</b> {len(gears)} шт.{gear_detail}")
    usable_str = format_stacked_items(usable, limit=8)
    arts_str = format_stacked_items(arts, limit=8)
    lines.append(f"✨ <b>Ключи и находки:</b> {usable_str}")
    lines.append(f"🏺 <b>Артефакты:</b> {arts_str}")

    buttons = []
    if packs:
        buttons.append([InlineKeyboardButton(text=f"🎁 Активировать награды ({len(packs)})", callback_data="inv_activate_packs")])
    if usable:
        buttons.append([InlineKeyboardButton(text=f"✨ Использовать / Кейсы ({len(usable)})", callback_data="inv_use_menu")])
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
    gained_keys = []
    new_inv = []
    for idx, it in enumerate(inv):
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
        key_iid = rw.get("key_item_id")
        key_qty = int(rw.get("key_count", 0))
        if key_iid and key_qty > 0:
            for k_i in range(key_qty):
                key_obj = create_key_item(balance, key_iid, idx_seed=idx * 10 + k_i)
                if key_obj:
                    new_inv.append(key_obj)
                    gained_keys.append(key_obj)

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
    if gained_keys: summary.append(f"🔑 Ключи: {format_stacked_items(gained_keys, limit=6)}")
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
        "<i>Каждый предмет можно надеть только в 1 экземпляре (лишние можно продать).</i>",
        "",
    ]
    buttons = []
    for g in balance.get("gear", []):
        gid = g["id"]
        if gid in equipped:
            lines.append(f"{g['image']} <b>{esc(g['name'])}</b> — ✅ Надето")
            buttons.append([InlineKeyboardButton(text=f"⬇️ Снять {g['image']} {g['name']}", callback_data=f"inv_gear_unequip_{gid}")])
        elif gid in owned_gear_ids:
            lines.append(f"{g['image']} <b>{esc(g['name'])}</b> — 🎒 В сумке")
            buttons.append([InlineKeyboardButton(text=f"⬆️ Надеть {g['image']} {g['name']}", callback_data=f"inv_gear_equip_{gid}")])

    if not buttons:
        lines.append("У вас пока нет экипировки. Купите её в 🛒 Лавке (за 🐟 или 🌿)!")
        buttons.append([InlineKeyboardButton(text="🛒 Купить экипировку", callback_data="shop_gear_list")])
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
    counts = {}
    for it in sd.get("inventory", []):
        iid = it.get("item_id")
        if iid in USABLE_IDS:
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
        "case_key": "🗝️ Чёрный ключ (Кейс Ур.1)",
        "silver_key": "🥈 Серебряный ключ (Кейс Ур.2)",
        "gold_key": "🥇 Золотой ключ (Кейс Ур.3)",
    }
    text = (
        "✨ <b>АКТИВАЦИЯ И КЕЙСЫ</b>\n\n"
        "📦 <b>Шансы контейнеров:</b>\n"
        "• 🗝️ <b>Ур.1:</b> 80–200 🐟 + 🌿 (0–×2 от удачи) + <b>15%</b> кот\n"
        "• 🥈 <b>Ур.2:</b> 450–1200 🐟 + 🌿 (0–×2 от удачи) + <b>25%</b> кот\n"
        "• 🥇 <b>Ур.3:</b> 750–2000 🐟 + 🌿 (0–×2 от удачи) + <b>40%</b> элита/экипа\n\n"
        "<i>Нажмите на ключ, чтобы выбрать открытие 1 / 5 / 10 / Всех / Своего числа:</i>"
    )
    buttons = []
    for iid in ("case_key", "silver_key", "gold_key"):
        if counts.get(iid):
            buttons.append([InlineKeyboardButton(
                text=f"📦 {names[iid]} [×{counts[iid]}]",
                callback_data=f"inv_case_menu_{iid}",
            )])
    for iid in ("golden_fish", "royal_catnip", "lucky_rod"):
        if counts.get(iid):
            buttons.append([InlineKeyboardButton(
                text=f"{names[iid]} [×{counts[iid]}]",
                callback_data=f"inv_use_{iid}",
            )])
    buttons.append([InlineKeyboardButton(text="◀️ В инвентарь", callback_data="screen_inventory")])
    await send_screen(callback, text, keyboard=build_keyboard(buttons))


def calc_squad_luck(sd: dict, balance: dict) -> int:
    """Суммарная удача (lck) боеспособного отряда, экипировки и вожаков."""
    total = int(calc_gear_bonuses(sd, balance).get("lck", 0))
    total += sum(int(n.get("bonus_luck_flat", 0)) for n in sd.get("npc_hired", []))
    if sd.get("owner_cat"):
        total += int(get_effective_stats(sd["owner_cat"], balance).get("lck", 0))
    for c in sd.get("companions", []):
        if c and c.get("alive", True) and not c.get("wounded"):
            total += int(get_effective_stats(c, balance).get("lck", 0))
    return max(0, total)


def roll_case_catnip_multiplier(lck: int) -> float:
    """Хаотичный множитель мяты от 0 до ×2 с плавным перевесом в плюс от удачи (lck)."""
    multipliers = [0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0]
    base_w = [18.0, 14.0, 15.0, 14.0, 15.0, 10.0, 7.0, 4.0, 3.0]
    high_w = [8.0, 9.0, 11.0, 13.0, 16.0, 14.0, 13.0, 9.0, 7.0]
    factor = min(1.0, max(0.0, lck / 120.0))
    weights = [b + (h - b) * factor for b, h in zip(base_w, high_w)]
    return random.choices(multipliers, weights=weights, k=1)[0]


def _roll_single_case(sd: dict, balance: dict, tier: int, idx_seed: int = 0, lck: int | None = None) -> dict:
    mult = {1: 1, 2: 3, 3: 5}[tier]
    if tier == 1:
        fish_win = random.randint(80, 200)
    else:
        fish_win = random.randint(150 * mult, 400 * mult)
    base_catnip = random.randint(10 * mult, 35 * mult)
    squad_lck = calc_squad_luck(sd, balance) if lck is None else lck
    catnip_mult = roll_case_catnip_multiplier(squad_lck)
    catnip_win = round(base_catnip * catnip_mult)
    sd["fish"] = sd.get("fish", 0) + fish_win
    sd["catnip"] = sd.get("catnip", 0) + catnip_win
    extras = []

    cat_chance = {1: 0.15, 2: 0.25, 3: 0.40}[tier]
    if random.random() < cat_chance:
        pool_bounds = {1: (0, 3), 2: (3, 7), 3: (6, 11)}[tier]
        pool = balance.get("companions", [])[pool_bounds[0]:pool_bounds[1]]
        if pool:
            tpl = random.choice(pool)
            existing = next((c for c in sd.get("companions", []) if c.get("alive") and c.get("template_id") == tpl["id"]), None)
            if existing:
                existing["count"] = max(1, int(existing.get("count", 1))) + 1
            else:
                sd.setdefault("companions", []).append(create_companion(tpl, {"count": 1}))
            extras.append(f"{tpl['image']} {tpl['name']}")

    if tier == 3 and random.random() < 0.30 and balance.get("gear"):
        g = random.choice(balance["gear"])
        sd.setdefault("inventory", []).append({
            "id": f"gear_{g['id']}_{int(time.time() * 1000)}_{idx_seed}",
            "item_id": g["id"],
            "name": g["name"],
            "image": g["image"],
            "type": "gear",
            "amount": 1,
        })
        extras.append(f"{g['image']} {g['name']}")

    return {"fish": fish_win, "catnip": catnip_win, "catnip_mult": catnip_mult, "extras": extras}


def open_cases_batch(sd: dict, balance: dict, key_item_id: str, qty: int) -> tuple[bool, str]:
    tier = CASE_KEY_TIERS.get(key_item_id)
    if not tier:
        return False, "Неизвестный тип ключа."
    qty = int(qty)
    if qty <= 0:
        return False, "Количество должно быть положительным числом."
    inv = sd.get("inventory", [])
    avail = sum(1 for it in inv if it.get("item_id") == key_item_id)
    if avail <= 0:
        return False, "У вас нет ключей этого уровня."
    if qty > avail:
        return False, f"Недостаточно ключей: доступно {avail} шт."

    removed = 0
    new_inv = []
    for it in inv:
        if it.get("item_id") == key_item_id and removed < qty:
            removed += 1
            continue
        new_inv.append(it)
    sd["inventory"] = new_inv

    squad_lck = calc_squad_luck(sd, balance)
    total_fish = 0
    total_catnip = 0
    mults = []
    extra_counts: dict[str, int] = {}
    for i in range(qty):
        drop = _roll_single_case(sd, balance, tier, idx_seed=i, lck=squad_lck)
        total_fish += drop["fish"]
        total_catnip += drop["catnip"]
        mults.append(drop["catnip_mult"])
        for ex in drop["extras"]:
            extra_counts[ex] = extra_counts.get(ex, 0) + 1

    extra_list = [f"{name} ×{cnt}" if cnt > 1 else name for name, cnt in extra_counts.items()]
    extra_line = f"\n🎁 Редкий дроп: <b>{', '.join(extra_list)}</b>!" if extra_list else ""
    header = f"📦 Открыт кейс Ур.{tier}!" if qty == 1 else f"📦 Открыто кейсов Ур.{tier}: <b>×{qty}</b>!"
    if qty == 1:
        mult_note = f" (ролл 🌿: ×{mults[0]:g}, 🍀 удача {squad_lck})"
    else:
        avg_m = sum(mults) / len(mults)
        mult_note = f" (ср. ролл 🌿: ×{avg_m:.2f}, 🍀 удача {squad_lck})"
    return True, f"{header}\nИтого выпало: <b>+{total_fish} 🐟</b> и <b>+{total_catnip} 🌿</b>{mult_note}{extra_line}"


def _build_case_menu(sd: dict, iid: str) -> tuple[str, list]:
    tier = CASE_KEY_TIERS.get(iid, 1)
    cnt = sum(1 for it in sd.get("inventory", []) if it.get("item_id") == iid)
    names = {1: "🗝️ Чёрный ключ (Ур.1)", 2: "🥈 Серебряный ключ (Ур.2)", 3: "🥇 Золотой ключ (Ур.3)"}
    text = (
        f"📦 <b>ОТКРЫТИЕ КЕЙСОВ: {names.get(tier, '')}</b>\n"
        f"🔑 Доступно ключей: <b>{cnt} шт.</b>\n\n"
        "Выберите сколько кейсов открыть сразу:"
    )
    buttons = []
    if cnt > 0:
        row = []
        for q in (1, 5, 10):
            mark = "✅" if cnt >= q else "❌"
            row.append(InlineKeyboardButton(text=f"{mark} ×{q}", callback_data=f"inv_case_open_{iid}:{q}"))
        buttons.append(row)
        buttons.append([InlineKeyboardButton(text=f"📦 Открыть все (×{cnt})", callback_data=f"inv_case_open_{iid}:all")])
        buttons.append([InlineKeyboardButton(text="🔢 Ввести своё число", callback_data=f"inv_case_custom_{iid}")])
    buttons.append([InlineKeyboardButton(text="◀️ К кейсам", callback_data="inv_use_menu")])
    return text, buttons


@router.callback_query(F.data.startswith("inv_case_menu_"))
async def cb_inv_case_menu(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    iid = callback.data.split("_", 3)[3]
    if iid not in CASE_KEY_TIERS:
        await callback.answer("Неверный ключ")
        return
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    text, buttons = _build_case_menu(sd, iid)
    await send_screen(callback, text, keyboard=build_keyboard(buttons))


@router.callback_query(F.data.startswith("inv_case_open_"))
async def cb_inv_case_open(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    payload = callback.data.split("_", 3)[3]
    if ":" not in payload:
        await callback.answer("Неверные данные")
        return
    iid, qty_s = payload.split(":", 1)
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    avail = sum(1 for it in sd.get("inventory", []) if it.get("item_id") == iid)
    qty = avail if qty_s == "all" else (int(qty_s) if qty_s.isdigit() else 1)
    ok, msg = open_cases_batch(sd, balance, iid, qty)
    if not ok:
        await callback.answer(msg, show_alert=True)
        return
    await save_player_state(db_session, callback.from_user.id, state, sd)
    rem = sum(1 for it in sd.get("inventory", []) if it.get("item_id") == iid)
    buttons = []
    if rem > 0:
        buttons.append([InlineKeyboardButton(text=f"📦 Открыть ещё (осталось {rem})", callback_data=f"inv_case_menu_{iid}")])
    buttons.append([InlineKeyboardButton(text="✨ Использовать / Кейсы", callback_data="inv_use_menu")])
    buttons.append([InlineKeyboardButton(text="◀️ В инвентарь", callback_data="screen_inventory")])
    await send_screen(callback, msg, keyboard=build_keyboard(buttons))


@router.callback_query(F.data.startswith("inv_case_custom_"))
async def cb_inv_case_custom(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    iid = callback.data.split("_", 3)[3]
    if iid not in CASE_KEY_TIERS:
        await callback.answer("Неверный ключ")
        return
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    avail = sum(1 for it in sd.get("inventory", []) if it.get("item_id") == iid)
    if avail <= 0:
        await callback.answer("Ключи закончились!", show_alert=True)
        return
    await state.set_state(InventoryStates.OPEN_CASES_QTY)
    await state.update_data(case_key_id=iid)
    await send_screen(
        callback,
        f"🔢 <b>Введите количество кейсов для открытия</b> (от 1 до {avail}):",
        keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ Отмена", callback_data=f"inv_case_menu_{iid}")]]),
    )


@router.message(InventoryStates.OPEN_CASES_QTY)
async def msg_inv_case_custom_qty(message: Message, state: FSMContext, balance: dict, db_session):
    raw = (message.text or "").strip()
    data = await state.get_data()
    iid = data.get("case_key_id", "case_key")
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer(
            "Введите целое положительное число или нажмите Отмена.",
            reply_markup=build_keyboard([[InlineKeyboardButton(text="◀️ Отмена", callback_data=f"inv_case_menu_{iid}")]]),
        )
        return
    qty = int(raw)
    sd = await load_player_state(db_session, message.from_user.id, state, balance)
    ok, msg = open_cases_batch(sd, balance, iid, qty)
    if not ok:
        await message.answer(
            f"❌ {esc(msg)}",
            reply_markup=build_keyboard([[InlineKeyboardButton(text="◀️ Отмена", callback_data=f"inv_case_menu_{iid}")]]),
        )
        return
    await state.set_state(None)
    await save_player_state(db_session, message.from_user.id, state, sd)
    rem = sum(1 for it in sd.get("inventory", []) if it.get("item_id") == iid)
    buttons = []
    if rem > 0:
        buttons.append([InlineKeyboardButton(text=f"📦 Открыть ещё (осталось {rem})", callback_data=f"inv_case_menu_{iid}")])
    buttons.append([InlineKeyboardButton(text="◀️ В инвентарь", callback_data="screen_inventory")])
    await message.answer(msg, reply_markup=build_keyboard(buttons))


@router.callback_query(F.data.startswith("inv_use_"))
async def cb_inv_use_apply(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    iid = callback.data.split("_", 2)[2]
    if iid in CASE_KEY_TIERS:
        sd = await load_player_state(db_session, callback.from_user.id, state, balance)
        text, buttons = _build_case_menu(sd, iid)
        await send_screen(callback, text, keyboard=build_keyboard(buttons))
        return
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
    else:
        msg = "Предмет использован."
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await send_screen(callback, msg, keyboard=build_keyboard([
        [InlineKeyboardButton(text="✨ Использовать ещё", callback_data="inv_use_menu")],
        [InlineKeyboardButton(text="◀️ В инвентарь", callback_data="screen_inventory")],
    ]))


def sell_inventory_items(sd: dict, balance: dict, iid: str, sell_all: bool = False) -> tuple[int, int]:
    """Продает 1 или все экземпляры предмета iid из инвентаря и возвращает (sold_count, total_fish)."""
    sold = 0
    total_fish = 0
    new_inv = []
    for it in sd.get("inventory", []):
        if it.get("item_id") == iid and it.get("type") != "reward_pack" and (sell_all or sold == 0):
            sold += 1
            total_fish += _item_sell_price(it, balance, sd)
        else:
            new_inv.append(it)
    if sold > 0:
        sd["inventory"] = new_inv
        sd["fish"] = sd.get("fish", 0) + total_fish
    return sold, total_fish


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
        cnt = entry["count"]
        row = [InlineKeyboardButton(
            text=f"💰 {entry['item'].get('name', iid)} ×1 (+{price} 🐟)",
            callback_data=f"inv_sell_{iid}",
        )]
        if cnt > 1:
            row.append(InlineKeyboardButton(
                text=f"💥 Продать ВСЕ ×{cnt} (+{price * cnt} 🐟)",
                callback_data=f"inv_sell_all_{iid}",
            ))
        else:
            row.append(InlineKeyboardButton(
                text=f"💥 Продать ВСЕ (+{price} 🐟)",
                callback_data=f"inv_sell_all_{iid}",
            ))
        buttons.append(row)
    buttons.append([InlineKeyboardButton(text="◀️ В инвентарь", callback_data="screen_inventory")])
    await send_screen(
        callback,
        "💰 <b>ПРОДАЖА ПРЕДМЕТОВ</b>\nВыберите продажу <b>1 шт.</b> или <b>Продать ВСЕ</b>:",
        keyboard=build_keyboard(buttons),
    )


@router.callback_query(F.data.startswith("inv_sell_all_"))
async def cb_inv_sell_all_apply(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    iid = callback.data.split("_", 3)[3]
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    sold, total_fish = sell_inventory_items(sd, balance, iid, sell_all=True)
    if sold == 0:
        await callback.answer("Предмет не найден")
        return
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await callback.answer(f"Продано ×{sold} за +{total_fish} 🐟")
    await cb_inv_sell_menu(callback, state, balance, db_session)


@router.callback_query(F.data.startswith("inv_sell_"))
async def cb_inv_sell_apply(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    iid = callback.data.split("_", 2)[2]
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    sold, total_fish = sell_inventory_items(sd, balance, iid, sell_all=False)
    if sold == 0:
        await callback.answer("Предмет не найден")
        return
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await callback.answer(f"Продано за +{total_fish} 🐟")
    await cb_inv_sell_menu(callback, state, balance, db_session)
