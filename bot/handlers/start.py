import random
import time
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.filters import CommandStart, Command

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.engine.state import create_initial_state, create_companion
from bot.engine.persistence import load_player_state, save_player_state
from bot.handlers.base import send_screen, esc

router = Router()


class OnboardingStates(StatesGroup):
    NICK = State()
    CLUB = State()
    STARTER = State()


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, balance: dict, db_session):
    sd = await load_player_state(db_session, message.from_user.id, state, balance)
    if sd.get("starter_picked") and sd.get("owner_cat"):
        await state.set_state(None)
        from bot.handlers.menu import show_main_menu
        await show_main_menu(message, state, balance, db_session)
        return

    await state.set_state(OnboardingStates.NICK)
    await send_screen(
        message,
        "Добро пожаловать в <b>КОТОГРАД</b> 🐱\n\nУютный город, которым управляют коты. Представьтесь:",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="🎲 Случайный", callback_data="nick_random")],
        ], show_nav=False),
    )


@router.message(Command("reset"))
async def cmd_reset(message: Message, state: FSMContext, balance: dict, db_session):
    sd = create_initial_state()
    await save_player_state(db_session, message.from_user.id, state, sd)
    await state.set_state(OnboardingStates.NICK)
    await send_screen(
        message,
        "Прогресс сброшен. Добро пожаловать в <b>КОТОГРАД</b> 🐱\n\nПредставьтесь:",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="🎲 Случайный", callback_data="nick_random")],
        ], show_nav=False),
    )


@router.callback_query(F.data == "nick_random")
async def cb_nick_random(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    names = ["Мурзик", "Барсик", "Вася", "Кузя", "Маркиз", "Семён", "Тимофей"]
    nick = f"{random.choice(names)}_{random.randint(0, 99)}"
    sd = create_initial_state()
    sd["nickname"] = nick
    sd["has_seen_intro"] = True
    await save_player_state(db_session, callback.from_user.id, state, sd)
    await _show_clubs(callback, state, balance)


@router.message(OnboardingStates.NICK)
async def msg_nick(message: Message, state: FSMContext, balance: dict, db_session):
    if not message.text:
        await send_screen(message, "Введите ник текстом.")
        return
    nick = message.text.strip()[:50]
    if not nick:
        await send_screen(message, "Введите корректный ник.")
        return
    sd = create_initial_state()
    sd["nickname"] = nick
    sd["has_seen_intro"] = True
    await save_player_state(db_session, message.from_user.id, state, sd)
    await _show_clubs(message, state, balance)


async def _show_clubs(target, state: FSMContext, balance: dict):
    clubs = balance.get("clubs", [])
    await state.set_state(OnboardingStates.CLUB)
    buttons = [
        [InlineKeyboardButton(text=f"{c['name']} — {c['desc']}", callback_data=f"club_{c['id']}")]
        for c in clubs
    ]
    await send_screen(
        target,
        "Выберите клуб:\n\n" + "\n".join(f"{c['name']} — {c['desc']}" for c in clubs),
        keyboard=build_keyboard(buttons, show_nav=False),
    )


@router.callback_query(F.data.startswith("club_"))
async def cb_club(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    club_id = callback.data.split("_", 1)[1]
    club = next((c for c in balance.get("clubs", []) if c["id"] == club_id), None)
    if not club:
        await callback.answer("Клуб не найден")
        return
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    sd["club"] = club
    from bot.engine.timers import calc_energy_cap
    sd["energy_cap"] = calc_energy_cap(sd, balance)
    sd["energy"] = sd["energy_cap"]
    await save_player_state(db_session, callback.from_user.id, state, sd)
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
        f"{c['image']} <b>{esc(c['name'])}</b> — {esc(c['bonus'])}" for c in starters
    )
    await send_screen(target, text, keyboard=build_keyboard(buttons, show_nav=False))


@router.callback_query(F.data == "easter_btn")
async def cb_easter_btn(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    await callback.answer("Кнопка неактивна. Введите цифру 4 в поле ввода.", show_alert=True)


@router.message(OnboardingStates.STARTER)
async def msg_easter_input(message: Message, state: FSMContext, balance: dict, db_session):
    if not message.text:
        await send_screen(message, "Ничего не произошло.")
        return
    if message.text.strip() == balance.get("easter_egg", {}).get("input_value", "4"):
        sd = await load_player_state(db_session, message.from_user.id, state, balance)
        if not sd.get("easter_used"):
            sd["easter_used"] = True
            ot = balance["starter_cats"][0]
            owner = create_companion(ot, {"is_owner": True, "id": f"owner_{ot['id']}"})
            sd["owner_cat"] = owner
            sd["starter_picked"] = True
            now_ms = int(time.time() * 1000)
            for idx, tpl in enumerate(balance["starter_cats"][1:]):
                sd.setdefault("companions", []).append(
                    create_companion(tpl, {"id": f"{tpl['id']}_{now_ms}_{idx}"})
                )
            await _save_and_menu(message, state, balance, db_session, sd, "🔥 Прожарка! Все три стартовых кота получены!")
        else:
            await send_screen(message, "Пасхалка уже активирована.")
    else:
        await send_screen(message, "Ничего не произошло.")


@router.callback_query(F.data.startswith("starter_"))
async def cb_starter(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    cat_id = callback.data.split("_", 1)[1]
    tpl = next((c for c in balance.get("starter_cats", []) if c["id"] == cat_id), None)
    if not tpl:
        await callback.answer("Кот не найден")
        return
    sd = await load_player_state(db_session, callback.from_user.id, state, balance)
    owner = create_companion(tpl, {"is_owner": True, "id": f"owner_{tpl['id']}"})
    sd["owner_cat"] = owner
    sd["starter_picked"] = True
    await _save_and_menu(callback, state, balance, db_session, sd, "")


async def _save_and_menu(target, state: FSMContext, balance: dict, db_session, sd: dict, extra_text: str = ""):
    user_id = getattr(getattr(target, "from_user", None), "id", None)
    if user_id is None:
        return
    await save_player_state(db_session, user_id, state, sd)
    await state.set_state(None)
    from bot.handlers.menu import show_main_menu
    await show_main_menu(target, state, balance, db_session, extra_text=extra_text)
