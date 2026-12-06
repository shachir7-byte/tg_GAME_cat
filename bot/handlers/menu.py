from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.engine.persistence import load_player_state, save_player_state
from bot.handlers.base import send_screen, esc

router = Router()


async def show_main_menu(target, state: FSMContext, balance: dict, db_session, text: str = None, extra_text: str = ""):
    user_id = getattr(getattr(target, "from_user", None), "id", None)
    sd = await load_player_state(db_session, user_id, state, balance) if user_id else {}
    if user_id:
        await save_player_state(db_session, user_id, state, sd)

    o = sd.get("owner_cat")
    o_line = (
        f"{o.get('image', '🐱')} <b>{esc(o.get('name', ''))}</b> (Lvl {o.get('level', 1)}) HP {int(o.get('hp', 0))}/{o.get('max_hp', 0)}"
        if o
        else "Хозяин не выбран"
    )
    if not text:
        nick = esc(sd.get("nickname") or "Игрок")
        lvl = sd.get("player_level", 1)
        club = (sd.get("club") or {}).get("name", "—")
        header = f"👤 <b>{nick}</b> (Ур. {lvl}) | {esc(club)}\n{o_line}"
        resources = (
            f"🐟 {sd.get('fish', 0)} | 🌿 {sd.get('catnip', 0)} | "
            f"✂️ {sd.get('whiskers', 0)} | 🧶 {sd.get('scrap', 0)} | "
            f"⚡ {int(sd.get('energy', 0))}/{sd.get('energy_cap', 100)}"
        )
        parts = [p for p in [extra_text, header, resources] if p]
        text = "\n\n".join(parts)
        ge = sd.get("global_event")
        if ge:
            text += f"\n\n🐾 {esc(balance.get('global_event', {}).get('name', ''))} активен"

    buttons = [
        [InlineKeyboardButton(text="📍 Локации и вылазки", callback_data="screen_locations")],
        [InlineKeyboardButton(text="🐱 Мои коты", callback_data="screen_companions")],
        [InlineKeyboardButton(text="🛒 Лавка NPC", callback_data="screen_shop")],
        [InlineKeyboardButton(text="👥 НПС-коты", callback_data="screen_npc")],
        [InlineKeyboardButton(text="🎒 Инвентарь", callback_data="screen_inventory")],
        [InlineKeyboardButton(text="⚙️ Профиль", callback_data="screen_profile")],
    ]
    from bot.handlers.admin import is_admin
    if is_admin(user_id):
        buttons.append([InlineKeyboardButton(text="🛠 Админ-панель", callback_data="admin_panel")])
    keyboard = build_keyboard(buttons, cols=2, show_nav=False)
    await send_screen(target, text, keyboard=keyboard)


@router.callback_query(F.data == "menu")
async def cb_menu(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    await show_main_menu(callback, state, balance, db_session)
