from aiogram import Router
from aiogram.filters import StateFilter
from aiogram.types import Message

from bot.keyboards import build_keyboard, InlineKeyboardButton
from bot.handlers.base import send_screen

router = Router()


@router.message(StateFilter(None))
async def fallback_unknown_message(message: Message):
    await send_screen(
        message,
        "❓ Такой команды не существует.\nДля возврата в меню отправьте /start",
        keyboard=build_keyboard([
            [InlineKeyboardButton(text="🏠 Открыть меню", callback_data="menu")]
        ], show_nav=False),
    )
