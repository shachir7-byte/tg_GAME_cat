from aiogram import Router, F
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery
from sqlalchemy import select

from bot.db.models import Promocode, PromocodeUsage
from bot.engine.persistence import load_player_state, save_player_state
from bot.handlers.base import send_screen, esc
from bot.keyboards import build_keyboard, InlineKeyboardButton

router = Router()


class PromoStates(StatesGroup):
    ENTER_CODE = State()


async def redeem_promocode(db_session, user_id: int, raw_code: str, fsm_state: FSMContext, balance: dict) -> tuple[bool, str]:
    code = (raw_code or "").strip().upper()
    if not code or len(code) > 50 or " " in code:
        return False, "Введите корректный промокод (без пробелов)."

    res = await db_session.execute(select(Promocode).where(Promocode.code == code))
    promo = res.scalar_one_or_none()
    if not promo or not promo.active:
        return False, f"Промокод <code>{esc(code)}</code> не найден или отключён."

    if promo.uses_count >= promo.max_uses:
        return False, f"Лимит активаций промокода <code>{esc(code)}</code> исчерпан."

    used_res = await db_session.execute(
        select(PromocodeUsage).where(PromocodeUsage.code == code, PromocodeUsage.user_id == user_id)
    )
    if used_res.scalar_one_or_none():
        return False, f"Вы уже активировали промокод <code>{esc(code)}</code>."

    sd = await load_player_state(db_session, user_id, fsm_state, balance)
    sd["fish"] = sd.get("fish", 0) + promo.reward_fish
    sd["catnip"] = sd.get("catnip", 0) + promo.reward_catnip
    sd["whiskers"] = sd.get("whiskers", 0) + promo.reward_whiskers

    promo.uses_count += 1
    db_session.add(PromocodeUsage(id=f"{code}:{user_id}", code=code, user_id=user_id))
    await save_player_state(db_session, user_id, fsm_state, sd)

    rewards = []
    if promo.reward_fish:
        rewards.append(f"+{promo.reward_fish} 🐟")
    if promo.reward_catnip:
        rewards.append(f"+{promo.reward_catnip} 🌿")
    if promo.reward_whiskers:
        rewards.append(f"+{promo.reward_whiskers} ✂️")
    return True, f"🎉 Промокод <code>{esc(code)}</code> активирован!\nНаграда: <b>{' | '.join(rewards) or 'бонус'}</b>"


@router.message(Command("promo"))
async def cmd_promo(message: Message, command: CommandObject, state: FSMContext, balance: dict, db_session):
    arg = (command.args or "").strip() if command else ""
    if not arg:
        await state.set_state(PromoStates.ENTER_CODE)
        await send_screen(
            message,
            "🎟 Введите промокод текстом:",
            keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ Отмена", callback_data="menu")]], show_nav=False),
        )
        return
    ok, msg = await redeem_promocode(db_session, message.from_user.id, arg, state, balance)
    await send_screen(
        message,
        msg,
        keyboard=build_keyboard([[InlineKeyboardButton(text="🏠 В меню", callback_data="menu")]], show_nav=False),
    )


@router.callback_query(F.data == "screen_promo")
async def cb_screen_promo(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    await state.set_state(PromoStates.ENTER_CODE)
    await send_screen(
        callback,
        "🎟 <b>АКТИВАЦИЯ ПРОМОКОДА</b>\n\nОтправьте промокод сообщением:",
        keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ Отмена", callback_data="menu")]], show_nav=False),
    )


@router.message(PromoStates.ENTER_CODE)
async def msg_promo_code(message: Message, state: FSMContext, balance: dict, db_session):
    if not message.text:
        await send_screen(message, "Отправьте промокод текстом.")
        return
    await state.set_state(None)
    ok, msg = await redeem_promocode(db_session, message.from_user.id, message.text, state, balance)
    await send_screen(
        message,
        msg,
        keyboard=build_keyboard([[InlineKeyboardButton(text="🏠 В меню", callback_data="menu")]], show_nav=False),
    )
