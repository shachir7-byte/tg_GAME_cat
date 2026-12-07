from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.engine.persistence import load_player_state, save_player_state
from bot.engine.timers import calc_squad_power
from bot.handlers.base import send_screen, esc

router = Router()


async def show_main_menu(target, state: FSMContext, balance: dict, db_session, text: str = None, extra_text: str = ""):
    user_id = getattr(getattr(target, "from_user", None), "id", None)
    sd = await load_player_state(db_session, user_id, state, balance) if user_id else {}
    if user_id:
        await save_player_state(db_session, user_id, state, sd)

    o = sd.get("owner_cat")
    squad_p = calc_squad_power(sd, balance) if o else 0
    o_line = (
        f"{o.get('image', '🐱')} <b>{esc(o.get('name', ''))}</b> • ❤️ {int(o.get('hp', 0))}/{o.get('max_hp', 0)} | 💪 Сила: {squad_p}"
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
        header = f"👤 <b>{nick}</b> (Ур. {sd.get('player_level', 1)}) | {esc(club_name)}\n{o_line}"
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
        [InlineKeyboardButton(text="📍 Локации", callback_data="screen_locations")],
        [InlineKeyboardButton(text="👤 Профиль", callback_data="screen_profile")],
        [InlineKeyboardButton(text="🐱 Коты", callback_data="screen_companions")],
        [InlineKeyboardButton(text="🛒 Лавка", callback_data="screen_shop")],
        [InlineKeyboardButton(text="🎒 Инвентарь", callback_data="screen_inventory")],
        [InlineKeyboardButton(text="💬 Сообщество", callback_data="screen_community")],
    ]
    from bot.handlers.admin import is_admin
    if is_admin(user_id):
        buttons.append([InlineKeyboardButton(text="🛠 Админка", callback_data="admin_panel")])
    keyboard = build_keyboard(buttons, cols=2, show_nav=False)
    await send_screen(target, text, keyboard=keyboard)


@router.callback_query(F.data == "menu")
async def cb_menu(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    await state.set_state(None)
    await show_main_menu(callback, state, balance, db_session)


@router.callback_query(F.data == "screen_help")
async def cb_help(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    per_hour = balance.get("game", {}).get("passive_income_per_hour", 24)
    text = (
        "📖 <b>О ГОРОДЕ КОТОГРАД</b>\n\n"
        "• 📍 <b>Локации</b> — 10 уровней двора, вылазки группировок (на 1ч) и клановые боссы.\n"
        "• 👤 <b>Профиль</b> — уровень, сила отряда, клан и пассивный доход.\n"
        "• 🐱 <b>Коты</b> — отряд котов (×N стаки), 👑 Вожаки без зарплаты и лечение 💊 за ✂️ усы.\n"
        "• 🛒 <b>Лавка</b> — расходники, хилки, покупка экипировки и будущая торговая площадка.\n"
        "• 🎒 <b>Инвентарь</b> — активация наград, экипировка (по 1 копии) и продажа лута.\n"
        "• 💬 <b>Сообщество</b> — чат игроков, фидбек и промокоды.\n"
        f"• 📈 <b>Экономика:</b> пассив +{per_hour} 🐟/ч (до 24ч офлайн); 🧶 скрап укрепляет клановые локации."
    )
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="◀️ Назад", callback_data="screen_community")]
    ], show_nav=False))
