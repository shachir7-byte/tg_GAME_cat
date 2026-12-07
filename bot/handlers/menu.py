from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.engine.persistence import load_player_state, save_player_state
from bot.engine.timers import get_effective_stats
from bot.handlers.base import send_screen, esc

router = Router()


def _squad_power(sd: dict, balance: dict) -> int:
    team = []
    if sd.get("owner_cat"):
        team.append(sd["owner_cat"])
    for c in sd.get("companions", []):
        if c.get("alive") and c.get("hp", 100) > 0:
            team.append(c)
    p = 0.0
    for c in team:
        st = get_effective_stats(c, balance)
        p += st["str"] + st["agi"] + st["end"] + st["lck"] + st["ins"]
    club = sd.get("club")
    if club and club.get("bonus_type") == "str":
        p *= 1 + club.get("bonus_value", 0) / 100
    for n in sd.get("npc_hired", []):
        p += n.get("bonus_str", 0)
    return int(p)


async def show_main_menu(target, state: FSMContext, balance: dict, db_session, text: str = None, extra_text: str = ""):
    user_id = getattr(getattr(target, "from_user", None), "id", None)
    sd = await load_player_state(db_session, user_id, state, balance) if user_id else {}
    if user_id:
        await save_player_state(db_session, user_id, state, sd)

    o = sd.get("owner_cat")
    squad_p = _squad_power(sd, balance) if o else 0
    o_line = (
        f"{o.get('image', '🐱')} <b>{esc(o.get('name', ''))}</b> • ❤️ {int(o.get('hp', 0))}/{o.get('max_hp', 0)} | 💪 Сила отряда: {squad_p}"
        if o
        else "Хозяин не выбран"
    )
    per_hour = balance.get("game", {}).get("passive_income_per_hour", 24)
    club = sd.get("club") or {}
    if club.get("bonus_type") == "resources":
        per_hour = round(per_hour * (1 + club.get("bonus_value", 0) / 100), 1)

    if not text:
        nick = esc(sd.get("nickname") or "Игрок")
        club_name = club.get("name", "—")
        header = f"👤 <b>{nick}</b> | {esc(club_name)}\n{o_line}"
        resources = (
            f"🐟 {sd.get('fish', 0)} | 🌿 {sd.get('catnip', 0)} | "
            f"✂️ {sd.get('whiskers', 0)} | 🧶 {sd.get('scrap', 0)} | "
            f"⚡ {int(sd.get('energy', 0))}/{sd.get('energy_cap', 100)}\n"
            f"📈 Пассив города: +{per_hour} 🐟/ч"
        )
        parts = [p for p in [extra_text, header, resources] if p]
        text = "\n\n".join(parts)
        ge = sd.get("global_event")
        if ge:
            text += f"\n\n🐾 {esc(balance.get('global_event', {}).get('name', ''))} активен (×2 🐟)"

    buttons = [
        [InlineKeyboardButton(text="📍 Локации и вылазки", callback_data="screen_locations")],
        [InlineKeyboardButton(text="🐱 Отряд котов", callback_data="screen_companions")],
        [InlineKeyboardButton(text="🛒 Лавка NPC", callback_data="screen_shop")],
        [InlineKeyboardButton(text="👑 Вожаки", callback_data="screen_npc")],
        [InlineKeyboardButton(text="🎒 Инвентарь", callback_data="screen_inventory")],
        [InlineKeyboardButton(text="⚙️ Профиль", callback_data="screen_profile")],
        [InlineKeyboardButton(text="🎟 Промокод", callback_data="screen_promo")],
        [InlineKeyboardButton(text="❓ О городе", callback_data="screen_help")],
    ]
    from bot.handlers.admin import is_admin
    if is_admin(user_id):
        buttons.append([InlineKeyboardButton(text="🛠 Админ-панель", callback_data="admin_panel")])
    keyboard = build_keyboard(buttons, cols=2, show_nav=False)
    await send_screen(target, text, keyboard=keyboard)


@router.callback_query(F.data == "menu")
async def cb_menu(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    await show_main_menu(callback, state, balance, db_session)


@router.callback_query(F.data == "screen_help")
async def cb_help(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    per_hour = balance.get("game", {}).get("passive_income_per_hour", 24)
    text = (
        "📖 <b>СПРАВКА ПО КОТОГРАДУ</b>\n\n"
        "• 📍 <b>Локации и вылазки</b> — отправляйте отряд за 🐟 рыбой, 🧶 скрапом и лутом (есть кнопка отбегать всю энергию сразу).\n"
        "• 🐱 <b>Отряд котов</b> — найм боевых котов (×N умножает силу), лечение 💊 за ✂️ усы и экипировка. Дорогие коты (от 1000 🐟 или 🌿) не сгорают при вайпе!\n"
        "• 🛒 <b>Лавка NPC</b> — покупка ✂️ усов, ⚡ энерго-молока и 🗝 ключей.\n"
        "• 👑 <b>Вожаки</b> — особые коты с постоянными баффами без зарплаты (слоты открываются с уровнем).\n"
        "• 🎒 <b>Инвентарь</b> — артефакты и находки из вылазок.\n"
        f"• 📈 <b>Экономика:</b> город приносит +{per_hour} 🐟/ч пассивно (до 24ч офлайн). Энергия ⚡ восстанавливается сама каждую минуту."
    )
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="menu")]
    ], show_nav=False))
