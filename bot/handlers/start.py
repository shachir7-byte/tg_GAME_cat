from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.filters import CommandStart
from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.engine.state import create_initial_state, create_companion
from bot.engine.timers import sync_state
from bot.handlers.base import send_screen, clamp_text

router = Router()


class OnboardingStates:
    NICK = "nick"
    CLUB = "club"
    STARTER = "starter"


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, balance: dict, db_session):
    await state.set_state(OnboardingStates.NICK)
    await send_screen(
        message,
        "Добро пожаловать в <b>КОТОГРАД</b> 🐱\n\nУютный город, которым управляют коты. Представьтесь:",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="🎲 Случайный", callback_data="nick_random")],
        ], show_nav=False),
    )


@router.callback_query(F.data == "nick_random")
async def cb_nick_random(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    import random
    names = ["Мурзик", "Барсик", "Вася", "Кузя", "Маркиз", "Семён", "Тимофей"]
    nick = f"{random.choice(names)}_{random.randint(0, 99)}"
    await state.update_data(nickname=nick, state_data=create_initial_state())
    await _show_clubs(callback, state, balance)


@router.message(OnboardingStates.NICK)
async def msg_nick(message: Message, state: FSMContext, balance: dict, db_session):
    nick = message.text.strip()
    if not nick:
        await send_screen(message, "Введите корректный ник.")
        return
    await state.update_data(nickname=nick, state_data=create_initial_state())
    await _show_clubs(message, state, balance)


async def _show_clubs(target, state: FSMContext, balance: dict):
    clubs = balance.get("clubs", [])
    await state.set_state(OnboardingStates.CLUB)
    buttons = [
        [InlineKeyboardButton(text=f"{c['name']} — {c['desc']}", callback_data=f"club_{c['id']}")]
        for c in clubs
    ]
    await send_screen(target, "Выберите клуб:\n\n" + "\n".join(f"{c['name']} — {c['desc']}" for c in clubs),
                      keyboard=build_keyboard(buttons, show_nav=False))


@router.callback_query(F.data.startswith("club_"))
async def cb_club(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    club_id = callback.data.split("_", 1)[1]
    club = next((c for c in balance.get("clubs", []) if c["id"] == club_id), None)
    if not club:
        await callback.answer("Клуб не найден")
        return
    data = await state.get_data()
    sd = data.get("state_data") or create_initial_state()
    sd["club"] = club
    await state.update_data(state_data=sd)
    await _show_starter(callback, state, balance)


async def _show_starter(target, state: FSMContext, balance: dict):
    starters = balance.get("starter_cats", [])
    await state.set_state(OnboardingStates.STARTER)
    buttons = [
        [InlineKeyboardButton(text=f"{c['image']} {c['name']}", callback_data=f"starter_{c['id']}")]
        for c in starters
    ]
    buttons.append([InlineKeyboardButton(text="🔥 Я в ударе", callback_data="easter_btn")])
    text = "Выберите стартового кота:\n\n" + "\n".join(
        f"{c['image']} {c['name']} — {c['bonus']}" for c in starters
    )
    await send_screen(target, text, keyboard=build_keyboard(buttons, show_nav=False))


@router.callback_query(F.data == "easter_btn")
async def cb_easter_btn(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    await callback.answer("Кнопка неактивна. Введите цифру 4 в поле ввода.", show_alert=True)


@router.message(OnboardingStates.STARTER)
async def msg_easter_input(message: Message, state: FSMContext, balance: dict, db_session):
    if message.text.strip() == balance.get("easter_egg", {}).get("input_value", "4"):
        data = await state.get_data()
        sd = data.get("state_data") or create_initial_state()
        sd["easter_used"] = True
        ot = balance["starter_cats"][0]
        owner = create_companion(ot, {"is_owner": True, "id": f"owner_{ot['id']}"})
        sd["owner_cat"] = owner
        sd["starter_picked"] = True
        sd["nickname"] = data.get("nickname")
        for tpl in balance["starter_cats"][1:]:
            sd.setdefault("companions", []).append(create_companion(tpl))
        await state.update_data(state_data=sd)
        await _save_and_menu(message, state, balance, db_session, "🔥 Прожарка! Все три стартовых кота получены!")
    else:
        await send_screen(message, "Ничего не произошло.")


@router.callback_query(F.data.startswith("starter_"))
async def cb_starter(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    cat_id = callback.data.split("_", 1)[1]
    tpl = next((c for c in balance.get("starter_cats", []) if c["id"] == cat_id), None)
    if not tpl:
        await callback.answer("Кот не найден")
        return
    data = await state.get_data()
    sd = data.get("state_data") or create_initial_state()
    owner = create_companion(tpl, {"is_owner": True, "id": f"owner_{tpl['id']}"})
    sd["owner_cat"] = owner
    sd["starter_picked"] = True
    sd["nickname"] = data.get("nickname")
    await state.update_data(state_data=sd)
    await _save_and_menu(callback, state, balance, db_session, "")


async def _save_and_menu(target, state: FSMContext, balance: dict, db_session, extra_text: str = ""):
    data = await state.get_data()
    sd = data.get("state_data")
    user_id = getattr(getattr(target, "from_user", None), "id", None) or getattr(target, "user_id", None)
    if user_id is None:
        return
    # upsert player
    from sqlalchemy import select
    from bot.db.models import Player
    res = await db_session.execute(select(Player).where(Player.user_id == user_id))
    player = res.scalar_one_or_none()
    if not player:
        player = Player(user_id=user_id)
        db_session.add(player)
    player.nickname = sd.get("nickname")
    player.club = sd.get("club", {}).get("id") if sd.get("club") else None
    player.player_level = sd.get("player_level", 1)
    player.player_xp = sd.get("player_xp", 0)
    player.fish = sd.get("fish", 200)
    player.catnip = sd.get("catnip", 50)
    player.whiskers = sd.get("whiskers", 50)
    player.scrap = sd.get("scrap", 0)
    player.energy = sd.get("energy", 100)
    player.energy_cap = sd.get("energy_cap", 100)
    player.last_updated = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
    await db_session.commit()
    await state.clear()
    text = (extra_text + "\n\n" if extra_text else "") + "Готово! Используйте меню ниже."
    from bot.handlers.menu import show_main_menu
    await show_main_menu(target, state, balance, db_session, text=text)
