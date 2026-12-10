from aiogram import Router, F
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import Message, CallbackQuery
from sqlalchemy import select

from bot.db.models import Promocode, PromocodeUsage
from bot.engine.economy import create_key_item, KEY_META_FALLBACK
from bot.engine.persistence import load_player_state, save_player_state
from bot.engine.state import create_companion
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

    extra = promo.extra_rewards or {}
    key_id = extra.get("key_id")
    key_count = int(extra.get("key_count", 0) or 0)
    if key_id and key_count > 0:
        for k_i in range(key_count):
            k_obj = create_key_item(balance, key_id, idx_seed=k_i)
            if k_obj:
                sd.setdefault("inventory", []).append(k_obj)

    cat_id = extra.get("cat_id")
    cat_count = int(extra.get("cat_count", 0) or 0)
    cat_label = None
    if cat_id and cat_count > 0:
        tpl = next((c for c in balance.get("companions", []) if c["id"] == cat_id), None)
        if tpl:
            existing = next((c for c in sd.get("companions", []) if c.get("alive", True) and c.get("template_id") == cat_id), None)
            if existing:
                existing["count"] = max(1, int(existing.get("count", 1))) + cat_count
            else:
                sd.setdefault("companions", []).append(create_companion(tpl, {"count": cat_count}))
            cat_label = f"{tpl.get('image', '🐱')} {tpl['name']} ×{cat_count}"

    promo.uses_count += 1
    db_session.add(PromocodeUsage(id=f"{code}:{user_id}", code=code, user_id=user_id))
    await save_player_state(db_session, user_id, fsm_state, sd)

    rewards = []
    if promo.reward_fish:
        rewards.append(f"+{promo.reward_fish} 🐟")
    if promo.reward_catnip:
        rewards.append(f"+{promo.reward_catnip} 🌿")
    if promo.reward_whiskers:
        rewards.append(f"+{promo.reward_whiskers} 🩹")
    if key_id and key_count > 0:
        k_name = KEY_META_FALLBACK.get(key_id, (key_id, "🗝️"))[0]
        rewards.append(f"+{key_count} {k_name}")
    if cat_label:
        rewards.append(cat_label)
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
