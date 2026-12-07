import time
from aiogram import Router, F, Bot
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State

from bot.config import ADMIN_IDS
from bot.db.models import Feedback
from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen, esc
from bot.engine.persistence import load_player_state

router = Router()


class FeedbackStates(StatesGroup):
    ENTER_TEXT = State()


@router.callback_query(F.data == "screen_community")
async def cb_community(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    await state.set_state(None)
    url = balance.get("game", {}).get("community_url", "https://t.me/+gcXeofV68vg0ZmJi")
    text = (
        "💬 <b>СООБЩЕСТВО КОТОГРАДА</b>\n\n"
        "Общайтесь с игроками, предлагайте идеи для будущих обновлений, "
        "активируйте промокоды и читайте правила города."
    )
    await send_screen(callback, text, keyboard=build_keyboard([
        [InlineKeyboardButton(text="📢 Чат сообщества", url=url)],
        [InlineKeyboardButton(text="📝 Оставить фидбек", callback_data="community_feedback")],
        [InlineKeyboardButton(text="🎟 Промокод", callback_data="screen_promo")],
        [InlineKeyboardButton(text="📖 О городе", callback_data="screen_help")],
        [InlineKeyboardButton(text="◀️ В меню", callback_data="menu")],
    ], show_nav=False))


@router.callback_query(F.data == "community_feedback")
async def cb_community_feedback(callback: CallbackQuery, state: FSMContext, balance: dict, db_session):
    await state.set_state(FeedbackStates.ENTER_TEXT)
    await send_screen(
        callback,
        "📝 <b>ОСТАВИТЬ ФИДБЕК</b>\n\nНапишите ваше предложение или сообщение об ошибке одним сообщением:",
        keyboard=build_keyboard([[InlineKeyboardButton(text="◀️ Отмена", callback_data="screen_community")]], show_nav=False),
    )


@router.message(FeedbackStates.ENTER_TEXT)
async def msg_feedback_text(message: Message, state: FSMContext, balance: dict, db_session, bot: Bot):
    if not message.text:
        await send_screen(message, "Отправьте фидбек текстом.")
        return
    sd = await load_player_state(db_session, message.from_user.id, state, balance)
    fb = Feedback(
        id=f"fb_{message.from_user.id}_{int(time.time() * 1000)}",
        user_id=message.from_user.id,
        nickname=sd.get("nickname"),
        text=message.text.strip()[:2000],
    )
    db_session.add(fb)
    await db_session.commit()
    await state.set_state(None)

    for adm_id in ADMIN_IDS:
        try:
            await bot.send_message(
                adm_id,
                f"📝 <b>Фидбек от {esc(sd.get('nickname') or str(message.from_user.id))}</b> "
                f"(<code>{message.from_user.id}</code>):\n\n{esc(fb.text)}",
            )
        except Exception:
            pass

    await send_screen(
        message,
        "✅ Спасибо! Ваш фидбек отправлен разработчику.",
        keyboard=build_keyboard([[InlineKeyboardButton(text="💬 В сообщество", callback_data="screen_community")]], show_nav=False),
    )
