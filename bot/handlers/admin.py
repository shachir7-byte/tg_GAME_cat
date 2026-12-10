import copy
import time
from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery
from sqlalchemy import select, func, text

from bot.config import ADMIN_IDS, PROXY_URL
from bot.db.models import Player, Promocode, ClanRaidJob
from bot.engine.clans import settle_weekly_clan_war, run_monthly_wipe, resolve_clan_raid_job
from bot.engine.economy import heal_cat, buy_shop_item, create_key_item, KEY_META_FALLBACK
from bot.engine.nicknames import validate_nickname, is_nickname_taken, load_nickname_rules
from bot.engine.persistence import load_player_state, save_player_state
from bot.engine.raid import run_raid
from bot.engine.state import create_initial_state, create_companion
from bot.handlers.base import send_screen, esc
from bot.keyboards import build_keyboard, InlineKeyboardButton

router = Router()


class AdminStates(StatesGroup):
    CHECK_NICK = State()
    BROADCAST = State()
    CREATE_PROMO = State()
    PROMO_CUSTOM = State()


def is_admin(user_id: int | None) -> bool:
    return bool(user_id) and bool(ADMIN_IDS) and user_id in ADMIN_IDS


async def _deny(target: Message | CallbackQuery) -> None:
    if isinstance(target, CallbackQuery):
        await target.answer("⛔ Недостаточно прав", show_alert=True)
    else:
        await target.answer("⛔ Недостаточно прав")


def _admin_keyboard():
    return build_keyboard([
        [InlineKeyboardButton(text="🧪 Автотесты и диагностика", callback_data="admin_tests")],
        [InlineKeyboardButton(text="🎁 Привилегии (себе)", callback_data="admin_privileges")],
        [InlineKeyboardButton(text="👥 Игроки и ники", callback_data="admin_players")],
        [InlineKeyboardButton(text="🔍 Тест никнейма", callback_data="admin_check_nick")],
        [InlineKeyboardButton(text="🎟 Промокоды", callback_data="admin_promos")],
        [InlineKeyboardButton(text="🐾 Ивент «Дождь» ×2", callback_data="admin_rain_now")],
        [InlineKeyboardButton(text="🏁 Итоги кланов (тест)", callback_data="admin_settle_clans")],
        [InlineKeyboardButton(text="⚡ Завершить клан-рейды", callback_data="admin_finish_craids")],
        [InlineKeyboardButton(text="☢️ Месячный вайп", callback_data="admin_monthly_wipe")],
        [InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast")],
        [InlineKeyboardButton(text="🏠 В меню", callback_data="menu")],
    ], cols=2, show_nav=False)


@router.message(Command("admin"))
@router.callback_query(F.data == "admin_panel")
async def cmd_admin(target: Message | CallbackQuery, state: FSMContext, balance: dict, db_session):
    user_id = getattr(getattr(target, "from_user", None), "id", None)
    if not is_admin(user_id):
        await _deny(target)
        return

    await state.set_state(None)
    total_players = (await db_session.execute(select(func.count(Player.user_id)))).scalar() or 0
    active_players = (
        await db_session.execute(select(func.count(Player.user_id)).where(Player.starter_picked.is_(True)))
    ).scalar() or 0
    total_raids = (await db_session.execute(select(func.coalesce(func.sum(Player.total_raids), 0)))).scalar() or 0
    total_fish = (await db_session.execute(select(func.coalesce(func.sum(Player.fish), 0)))).scalar() or 0

    proxy_label = esc(PROXY_URL) if PROXY_URL else "прямое подключение"
    text = (
        "🛠 <b>АДМИН-ПАНЕЛЬ КОТОГРАДА</b>\n"
        "━━━━━━━━━━━━━━\n"
        f"👑 <b>Админ ID:</b> <code>{user_id}</code>\n"
        f"👥 <b>Игроков в БД:</b> {total_players} (завершили старт: {active_players})\n"
        f"⚔️ <b>Всего вылазок:</b> {total_raids} | 🐟 <b>Рыбы в игре:</b> {total_fish}\n"
        f"🌐 <b>Прокси:</b> <code>{proxy_label}</code>\n"
        "━━━━━━━━━━━━━━"
    )
    await send_screen(target, text, keyboard=_admin_keyboard())


@router.callback_query(F.data == "admin_tests")
async def cb_admin_tests(callback: CallbackQuery, state: FSMContext, balance: dict, db_session, bot: Bot):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return

    results = []

    # 1. DB check
    try:
        t0 = time.monotonic()
        cnt = (await db_session.execute(select(func.count(Player.user_id)))).scalar()
        mode = (await db_session.execute(text("PRAGMA journal_mode"))).scalar()
        ms = int((time.monotonic() - t0) * 1000)
        results.append(f"✅ <b>БД SQLite:</b> OK ({ms}мс, режим={mode}, игроков={cnt})")
    except Exception as e:
        results.append(f"❌ <b>БД SQLite:</b> FAIL ({esc(e)})")

    # 2. Telegram API check
    try:
        t0 = time.monotonic()
        me = await bot.get_me()
        ms = int((time.monotonic() - t0) * 1000)
        results.append(f"✅ <b>Telegram API:</b> @{esc(me.username)} ({ms}мс)")
    except Exception as e:
        results.append(f"❌ <b>Telegram API:</b> FAIL ({esc(e)})")

    # 3. APScheduler check
    try:
        from bot.main import scheduler
        jobs = scheduler.get_jobs()
        results.append(f"✅ <b>APScheduler:</b> running={scheduler.running}, задач={len(jobs)}")
    except Exception as e:
        results.append(f"❌ <b>APScheduler:</b> FAIL ({esc(e)})")

    # 4. Balance & nickname rules check
    rules = load_nickname_rules()
    results.append(
        f"✅ <b>Конфиги:</b> локаций={len(balance.get('locations', []))}, "
        f"котов={len(balance.get('companions', []))}, "
        f"запретов ников={len(rules.get('reserved_untouchable', [])) + len(rules.get('forbidden_substrings', []))}"
    )

    # 5. Nickname security tests
    nick_cases = [
        ("<script>alert(1)</script>", False),
        ("' OR 1=1--", False),
        ("аdmin", False),
        ("КотоГрад_99", False),
        ("123456", False),
        ("Барсик_77", True),
    ]
    nick_ok = all(validate_nickname(n, rules).ok == expected for n, expected in nick_cases)
    results.append(
        "✅ <b>Фильтр ников (XSS/SQLi/резерв):</b> PASS"
        if nick_ok
        else "❌ <b>Фильтр ников:</b> FAIL"
    )

    # 6. Engine smoke test in memory
    try:
        sd = create_initial_state()
        sd["owner_cat"] = create_companion(balance["starter_cats"][0], {"is_owner": True, "id": "test_owner"})
        r_res = run_raid(sd, balance["locations"][0], [sd["owner_cat"]], balance)
        s_res = buy_shop_item(sd, balance["shop_items"][0], balance)
        sd["owner_cat"]["hp"] = 50
        h_res = heal_cat(sd, sd["owner_cat"], balance["foods"][0], 2)
        eng_ok = bool(r_res.get("ok")) and bool(s_res.get("ok")) and h_res.get("hpRestored", 0) > 0
        results.append("✅ <b>Игровой движок (рейд/лавка/хил):</b> PASS" if eng_ok else "❌ <b>Игровой движок:</b> FAIL")
    except Exception as e:
        results.append(f"❌ <b>Игровой движок:</b> FAIL ({esc(e)})")

    text = "🧪 <b>ДИАГНОСТИКА И АВТОТЕСТЫ</b>\n━━━━━━━━━━━━━━\n" + "\n".join(results)
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="🔄 Прогнать снова", callback_data="admin_tests")],
        [InlineKeyboardButton(text="◀️ В админку", callback_data="admin_panel")],
    ], show_nav=False))


@router.callback_query(F.data == "admin_privileges")
async def cb_admin_privileges(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    text = (
        "🎁 <b>АДМИН-ПРИВИЛЕГИИ (для себя)</b>\n"
        "━━━━━━━━━━━━━━\n"
        f"🐟 {sd.get('fish', 0)} | 🌿 {sd.get('catnip', 0)} | 🩹 {sd.get('whiskers', 0)}\n"
        f"⚡ {int(sd.get('energy', 0))}/{sd.get('energy_cap', 100)} | Уровень: {sd.get('player_level', 1)}"
    )
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="+1000 🐟", callback_data="admin_give_fish")],
        [InlineKeyboardButton(text="+500 🌿", callback_data="admin_give_catnip")],
        [InlineKeyboardButton(text="+100 🩹", callback_data="admin_give_whiskers")],
        [InlineKeyboardButton(text="⚡ Полная энергия", callback_data="admin_full_energy")],
        [InlineKeyboardButton(text="⬆️ +1 уровень", callback_data="admin_lvl_up")],
        [InlineKeyboardButton(text="🩹 Вылечить всех котов", callback_data="admin_heal_all")],
        [InlineKeyboardButton(text="◀️ В админку", callback_data="admin_panel")],
    ], cols=2, show_nav=False))


@router.callback_query(F.data.in_({
    "admin_give_fish", "admin_give_catnip", "admin_give_whiskers",
    "admin_full_energy", "admin_lvl_up", "admin_heal_all",
}))
async def cb_admin_grant(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    action = callback.data
    if action == "admin_give_fish":
        sd["fish"] = sd.get("fish", 0) + 1000
    elif action == "admin_give_catnip":
        sd["catnip"] = sd.get("catnip", 0) + 500
    elif action == "admin_give_whiskers":
        sd["whiskers"] = sd.get("whiskers", 0) + 100
    elif action == "admin_full_energy":
        sd["energy"] = sd.get("energy_cap", 100)
    elif action == "admin_lvl_up":
        sd["player_level"] = sd.get("player_level", 1) + 1
    elif action == "admin_heal_all":
        cats = ([sd.get("owner_cat")] if sd.get("owner_cat") else []) + sd.get("companions", [])
        for c in cats:
            if c:
                c["hp"] = c.get("max_hp", 100)
                c["wounded"] = False
                c["wound_ends_at"] = None
                c["fatigue"] = 0
                c["injuries"] = 0
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await cb_admin_privileges(callback, state, balance, db_session)


@router.callback_query(F.data == "admin_players")
async def cb_admin_players(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    res = await db_session.execute(select(Player).order_by(Player.last_updated.desc()).limit(15))
    players = res.scalars().all()
    if not players:
        lines = ["Пока нет игроков в базе."]
    else:
        lines = [
            f"• <code>{p.user_id}</code> | <b>{esc(p.nickname or '—')}</b> | "
            f"ур.{p.player_level} | 🐟{p.fish} | ⚔️{p.total_raids}"
            for p in players
        ]
    rules = load_nickname_rules()
    text = (
        "👥 <b>ПОСЛЕДНИЕ ИГРОКИ (до 15)</b>\n"
        "━━━━━━━━━━━━━━\n"
        + "\n".join(lines)
        + "\n\n🛡 <b>База ников:</b> "
        f"{len(rules.get('reserved_untouchable', []))} нетрогаемых, "
        f"{len(rules.get('forbidden_substrings', []))} запрещённых корней."
    )
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="🔍 Тест никнейма", callback_data="admin_check_nick")],
        [InlineKeyboardButton(text="◀️ В админку", callback_data="admin_panel")],
    ], show_nav=False))


@router.callback_query(F.data == "admin_check_nick")
async def cb_admin_check_nick(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    await state.set_state(AdminStates.CHECK_NICK)
    await send_screen(
        callback,
        "🔍 Отправьте любой никнейм текстом, чтобы проверить валидатор, защиту от атак и уникальность в БД:",
        keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_panel")]], show_nav=False),
    )


@router.message(AdminStates.CHECK_NICK)
async def msg_admin_check_nick(message: Message, state: FSMContext, balance: dict, db_session):
    if not is_admin(message.from_user.id):
        await _deny(message)
        return
    check = validate_nickname(message.text)
    if not check.ok:
        report = f"❌ Отклонён: {esc(check.error)}"
    else:
        taken = await is_nickname_taken(db_session, check.normalized)
        report = (
            f"⚠️ Формат OK (<code>{esc(check.normalized)}</code>), но никнейм <b>уже занят</b> в БД."
            if taken
            else f"✅ Никнейм <b>{esc(check.normalized)}</b> разрешён и <b>свободен</b>."
        )
    await state.set_state(None)
    await send_screen(
        message,
        f"🔍 <b>Результат проверки:</b>\n{report}",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="🔍 Проверить ещё", callback_data="admin_check_nick")],
            [InlineKeyboardButton(text="◀️ В админку", callback_data="admin_panel")],
        ], show_nav=False),
    )


@router.callback_query(F.data == "admin_rain_now")
async def cb_admin_rain_now(callback: CallbackQuery, state: FSMContext, balance: dict, db_session, bot: Bot):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    from bot.engine.worker import trigger_rain_event
    await trigger_rain_event(bot, balance)
    await send_screen(
        callback,
        "🐾 Глобальный ивент <b>«Дождь с хвостами»</b> (×2 🐟) запущен для всех игроков!",
        keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ В админку", callback_data="admin_panel")]], show_nav=False),
    )


@router.callback_query(F.data == "admin_broadcast")
async def cb_admin_broadcast(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    await state.set_state(AdminStates.BROADCAST)
    await send_screen(
        callback,
        "📢 Введите текст рассылки для всех игроков (HTML поддерживается):",
        keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_panel")]], show_nav=False),
    )


@router.message(AdminStates.BROADCAST)
async def msg_admin_broadcast(message: Message, state: FSMContext, balance: dict, db_session, bot: Bot):
    if not is_admin(message.from_user.id):
        await _deny(message)
        return
    if not message.text:
        await send_screen(message, "Отправьте текстовое сообщение.")
        return
    await state.set_state(None)
    res = await db_session.execute(select(Player.user_id))
    user_ids = [r[0] for r in res.all()]
    sent, failed = 0, 0
    for uid in user_ids:
        try:
            await bot.send_message(uid, message.text)
            sent += 1
        except Exception:
            failed += 1
    await send_screen(
        message,
        f"📢 Рассылка завершена: доставлено <b>{sent}</b>, ошибок <b>{failed}</b>.",
        keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ В админку", callback_data="admin_panel")]], show_nav=False),
    )


def _format_promo_summary(fish: int, catnip: int, whiskers: int, extra: dict | None, balance: dict) -> str:
    parts = []
    if fish:
        parts.append(f"+{fish}🐟")
    if catnip:
        parts.append(f"+{catnip}🌿")
    if whiskers:
        parts.append(f"+{whiskers}🩹")
    ex = extra or {}
    if ex.get("key_id") and ex.get("key_count"):
        k_name = KEY_META_FALLBACK.get(ex["key_id"], (ex["key_id"], "🗝️"))[0]
        parts.append(f"+{ex['key_count']} {k_name}")
    if ex.get("cat_id") and ex.get("cat_count"):
        tpl = next((c for c in balance.get("companions", []) if c["id"] == ex["cat_id"]), None)
        c_label = f"{tpl.get('image', '🐱')} {tpl['name']}" if tpl else ex["cat_id"]
        parts.append(f"{c_label} ×{ex['cat_count']}")
    return " ".join(parts) or "без наград"


def _promo_builder_view(draft: dict, balance: dict) -> tuple[str, object]:
    code = draft.get("code", "NEW")
    fish = int(draft.get("fish", 0))
    catnip = int(draft.get("catnip", 0))
    whiskers = int(draft.get("whiskers", 0))
    key_id = draft.get("key_id")
    key_count = int(draft.get("key_count", 0))
    cat_id = draft.get("cat_id")
    cat_count = int(draft.get("cat_count", 0))
    max_uses = max(1, int(draft.get("max_uses", 10)))

    key_str = "—"
    if key_id and key_count > 0:
        key_str = f"{KEY_META_FALLBACK.get(key_id, (key_id, '🗝️'))[0]} ×{key_count}"
    cat_str = "—"
    if cat_id and cat_count > 0:
        tpl = next((c for c in balance.get("companions", []) if c["id"] == cat_id), None)
        cat_str = f"{tpl.get('image', '🐱')} {tpl['name']} ×{cat_count}" if tpl else f"{cat_id} ×{cat_count}"

    text = (
        f"🎛 <b>КОНСТРУКТОР ПРОМОКОДА:</b> <code>{esc(code)}</code>\n"
        "━━━━━━━━━━━━━━\n"
        f"🐟 Рыба: <b>{fish}</b>\n"
        f"🌿 Мята: <b>{catnip}</b>\n"
        f"🩹 Хилки: <b>{whiskers}</b>\n"
        f"🔑 Ключи: <b>{esc(key_str)}</b>\n"
        f"🐱 Перс / Кот: <b>{esc(cat_str)}</b>\n"
        f"👥 Лимит активаций: <b>{max_uses}</b>\n\n"
        "Настройте нужные награды и нажмите «Сохранить»:"
    )
    kb = build_keyboard([
        [
            InlineKeyboardButton(text=f"🐟 Рыба ({fish})", callback_data="admin_pb_menu_fish"),
            InlineKeyboardButton(text=f"🌿 Мята ({catnip})", callback_data="admin_pb_menu_catnip"),
        ],
        [
            InlineKeyboardButton(text=f"🩹 Хилки ({whiskers})", callback_data="admin_pb_menu_whiskers"),
            InlineKeyboardButton(text="🔑 Ключи", callback_data="admin_pb_keys"),
        ],
        [
            InlineKeyboardButton(text="🐱 Перс / Кот", callback_data="admin_pb_cats"),
            InlineKeyboardButton(text=f"👥 Лимит ({max_uses})", callback_data="admin_pb_menu_max_uses"),
        ],
        [InlineKeyboardButton(text="✅ Сохранить промокод", callback_data="admin_pb_save")],
        [InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_promos")],
    ], show_nav=False)
    return text, kb


@router.callback_query(F.data == "admin_promos")
async def cb_admin_promos(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    await state.set_state(None)
    res = await db_session.execute(select(Promocode).order_by(Promocode.created_at.desc()).limit(15))
    promos = res.scalars().all()
    if not promos:
        lines = ["Промокодов пока нет."]
        buttons = []
    else:
        lines = [
            f"{'🟢' if p.active else '🔴'} <code>{esc(p.code)}</code> — "
            f"{esc(_format_promo_summary(p.reward_fish, p.reward_catnip, p.reward_whiskers, p.extra_rewards, balance))} "
            f"({p.uses_count}/{p.max_uses})"
            for p in promos
        ]
        buttons = [
            [InlineKeyboardButton(
                text=f"{'🔴 Выкл' if p.active else '🟢 Вкл'} {p.code}",
                callback_data=f"admin_promo_toggle_{p.code}",
            )]
            for p in promos[:6]
        ]
    buttons.insert(0, [InlineKeyboardButton(text="➕ Создать промокод", callback_data="admin_promo_create")])
    buttons.append([InlineKeyboardButton(text="◀️ В админку", callback_data="admin_panel")])
    text = "🎟 <b>ПРОМОКОДЫ</b>\n━━━━━━━━━━━━━━\n" + "\n".join(lines)
    await send_screen(callback, text, keyboard=build_keyboard(buttons, show_nav=False))


@router.callback_query(F.data.startswith("admin_promo_toggle_"))
async def cb_admin_promo_toggle(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    code = callback.data.split("_", 3)[3]
    res = await db_session.execute(select(Promocode).where(Promocode.code == code))
    promo = res.scalar_one_or_none()
    if promo:
        promo.active = not promo.active
        await db_session.commit()
    await cb_admin_promos(callback, state, balance, db_session)


@router.callback_query(F.data == "admin_promo_create")
async def cb_admin_promo_create(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    await state.set_state(AdminStates.CREATE_PROMO)
    await state.update_data(promo_draft={
        "code": "", "fish": 0, "catnip": 0, "whiskers": 0,
        "key_id": None, "key_count": 0, "cat_id": None, "cat_count": 0, "max_uses": 10,
    })
    await send_screen(
        callback,
        "➕ <b>Создание промокода</b>\n\n"
        "Введите <b>КОД</b> одним словом (например: <code>ARTEM</code> или <code>CAT500</code>) — "
        "после этого откроется удобная настройка наград (🐟, 🌿, 🩹, 🔑 ключи, 🐱 персы, лимит).\n\n"
        "<i>(Быстрый формат <code>КОД РЫБА МЯТА ХИЛКИ ЛИМИТ</code> тоже поддерживается.)</i>",
        keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_promos")]], show_nav=False),
    )


async def _save_promo_to_db(db_session, code: str, fish: int, catnip: int, whiskers: int, max_uses: int, extra: dict | None) -> None:
    clean_extra = {k: v for k, v in (extra or {}).items() if v}
    res = await db_session.execute(select(Promocode).where(Promocode.code == code))
    existing = res.scalar_one_or_none()
    if existing:
        existing.reward_fish = fish
        existing.reward_catnip = catnip
        existing.reward_whiskers = whiskers
        existing.max_uses = max_uses
        existing.extra_rewards = clean_extra or None
        existing.active = True
    else:
        db_session.add(Promocode(
            code=code,
            reward_fish=fish,
            reward_catnip=catnip,
            reward_whiskers=whiskers,
            max_uses=max_uses,
            uses_count=0,
            active=True,
            extra_rewards=clean_extra or None,
        ))
    await db_session.commit()


@router.message(AdminStates.CREATE_PROMO)
async def msg_admin_promo_create(message: Message, state: FSMContext, balance: dict, db_session):
    if not is_admin(message.from_user.id):
        await _deny(message)
        return
    if not message.text:
        await send_screen(message, "Отправьте код промокода текстом.")
        return
    parts = message.text.strip().split()
    if len(parts) == 5 and all(p.isdigit() for p in parts[1:]):
        code = parts[0].upper()[:50]
        fish, catnip, whiskers, limit = (max(0, int(x)) for x in parts[1:])
        limit = max(1, limit)
        await _save_promo_to_db(db_session, code, fish, catnip, whiskers, limit, None)
        await state.set_state(None)
        await send_screen(
            message,
            f"✅ Промокод <code>{esc(code)}</code> сохранён: +{fish}🐟 +{catnip}🌿 +{whiskers}🩹 (лимит {limit})",
            keyboard=build_keyboard([[InlineKeyboardButton(text="🎟 К промокодам", callback_data="admin_promos")]], show_nav=False),
        )
        return

    if len(parts) != 1 or len(parts[0]) < 2:
        await send_screen(
            message,
            "❌ Введите <b>КОД</b> одним словом (от 2 символов), например: <code>ARTEM</code>",
            keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_promos")]], show_nav=False),
        )
        return

    code = parts[0].upper()[:50]
    data = await state.get_data()
    draft = dict(data.get("promo_draft") or {
        "code": code, "fish": 0, "catnip": 0, "whiskers": 0,
        "key_id": None, "key_count": 0, "cat_id": None, "cat_count": 0, "max_uses": 10,
    })
    draft["code"] = code
    await state.update_data(promo_draft=draft)
    await state.set_state(None)
    text, kb = _promo_builder_view(draft, balance)
    await send_screen(message, text, keyboard=kb)


@router.callback_query(F.data == "admin_pb_back")
async def cb_admin_pb_back(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    data = await state.get_data()
    draft = data.get("promo_draft")
    if not draft or not draft.get("code"):
        await cb_admin_promo_create(callback, state, balance, db_session)
        return
    text, kb = _promo_builder_view(draft, balance)
    await send_screen(callback, text, keyboard=kb)


@router.callback_query(F.data.startswith("admin_pb_menu_"))
async def cb_admin_pb_menu(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    field = callback.data.split("_", 3)[3]
    presets_map = {
        "fish": ("🐟 Рыба в промокод", (0, 100, 250, 500, 1000, 2500)),
        "catnip": ("🌿 Мята в промокод", (0, 10, 25, 50, 100, 250)),
        "whiskers": ("🩹 Хилки в промокод", (0, 5, 10, 25, 50)),
        "max_uses": ("👥 Лимит активаций", (1, 5, 10, 25, 50, 100, 500)),
    }
    if field not in presets_map:
        await cb_admin_pb_back(callback, state, balance, db_session)
        return
    title, vals = presets_map[field]
    buttons = [[InlineKeyboardButton(text=str(v), callback_data=f"admin_pb_set_{field}:{v}")] for v in vals]
    buttons.append([InlineKeyboardButton(text="✏️ Ввести своё число", callback_data=f"admin_pb_custom_{field}")])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="admin_pb_back")])
    await send_screen(
        callback,
        f"🎛 <b>{title}</b>\nВыберите значение:",
        keyboard=build_keyboard(buttons, cols=2, show_nav=False),
    )


@router.callback_query(F.data.startswith("admin_pb_set_"))
async def cb_admin_pb_set(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    payload = callback.data.split("_", 3)[3]
    field, val_s = payload.split(":", 1)
    data = await state.get_data()
    draft = dict(data.get("promo_draft") or {})
    if draft and field in ("fish", "catnip", "whiskers", "max_uses"):
        val = max(1 if field == "max_uses" else 0, int(val_s))
        draft[field] = val
        await state.update_data(promo_draft=draft)
    await cb_admin_pb_back(callback, state, balance, db_session)


@router.callback_query(F.data.startswith("admin_pb_custom_"))
async def cb_admin_pb_custom(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    field = callback.data.split("_", 3)[3]
    labels = {"fish": "рыбы 🐟", "catnip": "мяты 🌿", "whiskers": "хилок 🩹", "max_uses": "лимита активаций"}
    await state.update_data(promo_custom_field=field)
    await state.set_state(AdminStates.PROMO_CUSTOM)
    await send_screen(
        callback,
        f"✏️ Введите целое число для <b>{labels.get(field, field)}</b>:",
        keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_pb_back")]], show_nav=False),
    )


@router.message(AdminStates.PROMO_CUSTOM)
async def msg_admin_promo_custom(message: Message, state: FSMContext, balance: dict, db_session):
    if not is_admin(message.from_user.id):
        await _deny(message)
        return
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await send_screen(
            message,
            "❌ Введите целое неотрицательное число.",
            keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ Отмена", callback_data="admin_pb_back")]], show_nav=False),
        )
        return
    data = await state.get_data()
    field = data.get("promo_custom_field", "fish")
    draft = dict(data.get("promo_draft") or {})
    val = int(raw)
    if field == "max_uses":
        val = max(1, val)
    draft[field] = val
    await state.update_data(promo_draft=draft)
    await state.set_state(None)
    text, kb = _promo_builder_view(draft, balance)
    await send_screen(message, text, keyboard=kb)


@router.callback_query(F.data == "admin_pb_keys")
async def cb_admin_pb_keys(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    buttons = [
        [
            InlineKeyboardButton(text="🗝️ Чёрный ×1", callback_data="admin_pb_setkey_case_key:1"),
            InlineKeyboardButton(text="🗝️ Чёрный ×3", callback_data="admin_pb_setkey_case_key:3"),
            InlineKeyboardButton(text="🗝️ Чёрный ×5", callback_data="admin_pb_setkey_case_key:5"),
        ],
        [
            InlineKeyboardButton(text="🥈 Серебро ×1", callback_data="admin_pb_setkey_silver_key:1"),
            InlineKeyboardButton(text="🥈 Серебро ×3", callback_data="admin_pb_setkey_silver_key:3"),
        ],
        [
            InlineKeyboardButton(text="🥇 Золото ×1", callback_data="admin_pb_setkey_gold_key:1"),
            InlineKeyboardButton(text="🥇 Золото ×2", callback_data="admin_pb_setkey_gold_key:2"),
        ],
        [InlineKeyboardButton(text="❌ Убрать ключи", callback_data="admin_pb_setkey_none:0")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="admin_pb_back")],
    ]
    await send_screen(callback, "🔑 <b>Ключи в промокод</b>\nВыберите тип и количество:", keyboard=build_keyboard(buttons, show_nav=False))


@router.callback_query(F.data.startswith("admin_pb_setkey_"))
async def cb_admin_pb_setkey(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    payload = callback.data.split("_", 3)[3]
    key_id, cnt_s = payload.split(":", 1)
    data = await state.get_data()
    draft = dict(data.get("promo_draft") or {})
    if key_id == "none" or int(cnt_s) <= 0:
        draft["key_id"] = None
        draft["key_count"] = 0
    else:
        draft["key_id"] = key_id
        draft["key_count"] = int(cnt_s)
    await state.update_data(promo_draft=draft)
    await cb_admin_pb_back(callback, state, balance, db_session)


@router.callback_query(F.data == "admin_pb_cats")
async def cb_admin_pb_cats(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    data = await state.get_data()
    draft = dict(data.get("promo_draft") or {})
    cur_cnt = max(1, int(draft.get("cat_count") or 1))
    buttons = [
        [
            InlineKeyboardButton(text=f"{'✅ ' if cur_cnt == q else ''}×{q}", callback_data=f"admin_pb_catqty_{q}")
            for q in (1, 3, 5)
        ]
    ]
    for c in balance.get("companions", []):
        buttons.append([InlineKeyboardButton(
            text=f"{c.get('image', '🐱')} {c['name']}",
            callback_data=f"admin_pb_setcat_{c['id']}",
        )])
    buttons.append([InlineKeyboardButton(text="❌ Убрать кота", callback_data="admin_pb_setcat_none")])
    buttons.append([InlineKeyboardButton(text="◀️ Назад", callback_data="admin_pb_back")])
    await send_screen(
        callback,
        f"🐱 <b>Выбор кота (перса) в промокод</b>\nТекущее количество: <b>×{cur_cnt}</b> (нажмите на кота):",
        keyboard=build_keyboard(buttons, cols=2, show_nav=False),
    )


@router.callback_query(F.data.startswith("admin_pb_catqty_"))
async def cb_admin_pb_catqty(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    qty = max(1, int(callback.data.split("_", 3)[3]))
    data = await state.get_data()
    draft = dict(data.get("promo_draft") or {})
    draft["cat_count"] = qty
    await state.update_data(promo_draft=draft)
    await cb_admin_pb_cats(callback, state, balance, db_session)


@router.callback_query(F.data.startswith("admin_pb_setcat_"))
async def cb_admin_pb_setcat(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    cat_id = callback.data.split("_", 3)[3]
    data = await state.get_data()
    draft = dict(data.get("promo_draft") or {})
    if cat_id == "none":
        draft["cat_id"] = None
        draft["cat_count"] = 0
    else:
        draft["cat_id"] = cat_id
        draft["cat_count"] = max(1, int(draft.get("cat_count") or 1))
    await state.update_data(promo_draft=draft)
    await cb_admin_pb_back(callback, state, balance, db_session)


@router.callback_query(F.data == "admin_pb_save")
async def cb_admin_pb_save(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    data = await state.get_data()
    draft = dict(data.get("promo_draft") or {})
    code = (draft.get("code") or "").strip().upper()
    if not code:
        await cb_admin_promo_create(callback, state, balance, db_session)
        return
    fish = max(0, int(draft.get("fish", 0)))
    catnip = max(0, int(draft.get("catnip", 0)))
    whiskers = max(0, int(draft.get("whiskers", 0)))
    max_uses = max(1, int(draft.get("max_uses", 10)))
    extra = {
        "key_id": draft.get("key_id"),
        "key_count": int(draft.get("key_count", 0)) if draft.get("key_id") else 0,
        "cat_id": draft.get("cat_id"),
        "cat_count": int(draft.get("cat_count", 0)) if draft.get("cat_id") else 0,
    }
    await _save_promo_to_db(db_session, code, fish, catnip, whiskers, max_uses, extra)
    await state.update_data(promo_draft=None)
    await state.set_state(None)
    summary = _format_promo_summary(fish, catnip, whiskers, extra, balance)
    await send_screen(
        callback,
        f"✅ Промокод <code>{esc(code)}</code> сохранён!\n🎁 Награда: <b>{esc(summary)}</b> (лимит {max_uses})",
        keyboard=build_keyboard([[InlineKeyboardButton(text="🎟 К промокодам", callback_data="admin_promos")]], show_nav=False),
    )


@router.callback_query(F.data == "admin_settle_clans")
async def cb_admin_settle_clans(callback: CallbackQuery, state: FSMContext, balance: dict, db_session, bot: Bot):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    notifs = await settle_weekly_clan_war(db_session, balance)
    for n in notifs:
        try:
            await bot.send_message(n["user_id"], n["text"])
        except Exception:
            pass
    await send_screen(
        callback,
        f"🏁 Итоги клановой недели подведены! Разослано наград: <b>{len(notifs)}</b>.",
        keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ В админку", callback_data="admin_panel")]], show_nav=False),
    )


@router.callback_query(F.data == "admin_finish_craids")
async def cb_admin_finish_craids(callback: CallbackQuery, state: FSMContext, balance: dict, db_session, bot: Bot):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    res = await db_session.execute(select(ClanRaidJob).where(ClanRaidJob.status == "active"))
    jobs = res.scalars().all()
    for j in jobs:
        out = await resolve_clan_raid_job(db_session, j, balance)
        try:
            await bot.send_message(out["user_id"], out["text"])
        except Exception:
            pass
    await db_session.commit()
    await send_screen(
        callback,
        f"⚡ Завершено активных клановых вылазок: <b>{len(jobs)}</b>.",
        keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ В админку", callback_data="admin_panel")]], show_nav=False),
    )


@router.callback_query(F.data == "admin_monthly_wipe")
async def cb_admin_monthly_wipe(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    await send_screen(
        callback,
        "☢️ <b>Подтвердить месячный вайп?</b>\n"
        "Обнулятся 🐟 рыба, 🧶 скрап, уровень, вожаки и обычные коты.\n"
        "Сохранятся 🌿 мята, ✂️ усы, ники, кланы и премиум/несгораемые коты.",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="☢️ Да, выполнить вайп", callback_data="admin_wipe_confirm")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="admin_panel")],
        ], cols=2, show_nav=False),
    )


@router.callback_query(F.data == "admin_wipe_confirm")
async def cb_admin_wipe_confirm(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    if not is_admin(callback.from_user.id):
        await _deny(callback)
        return
    cnt = await run_monthly_wipe(db_session, balance)
    await state.set_state(None)
    await send_screen(
        callback,
        f"☢️ Месячный вайп выполнен для <b>{cnt}</b> игроков.",
        keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ В админку", callback_data="admin_panel")]], show_nav=False),
    )
