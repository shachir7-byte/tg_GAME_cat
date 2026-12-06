from aiogram.types import Message, CallbackQuery
from aiogram.exceptions import TelegramBadRequest

MAX_TEXT = 3500


def esc(t: str) -> str:
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def clamp_text(text: str) -> str:
    t = str(text)
    if len(t) > MAX_TEXT:
        t = t[:MAX_TEXT] + "\u2026"
    return t


async def send_screen(target: Message | CallbackQuery, text: str, keyboard=None, edit: bool = True):
    t = clamp_text(text)
    if isinstance(target, CallbackQuery):
        msg = target.message
        if msg is not None:
            if edit:
                try:
                    await msg.edit_text(t, reply_markup=keyboard, parse_mode="HTML")
                except TelegramBadRequest as e:
                    if "message is not modified" not in str(e).lower():
                        await msg.answer(t, reply_markup=keyboard, parse_mode="HTML")
            else:
                await msg.answer(t, reply_markup=keyboard, parse_mode="HTML")
        try:
            await target.answer()
        except Exception:
            pass
    else:
        await target.answer(t, reply_markup=keyboard, parse_mode="HTML")
