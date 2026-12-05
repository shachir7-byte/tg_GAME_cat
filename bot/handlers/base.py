from aiogram.types import Message, CallbackQuery

MAX_TEXT = 600


def esc(t: str) -> str:
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def clamp_text(text: str) -> str:
    t = str(text)
    if len(t) > MAX_TEXT:
        t = t[:MAX_TEXT] + "\u2026"
    return t


async def send_screen(target: Message | CallbackQuery, text: str, keyboard=None, edit: bool = False):
    t = clamp_text(text)
    if isinstance(target, CallbackQuery):
        msg = target.message
        if edit:
            await msg.edit_text(t, reply_markup=keyboard, parse_mode="HTML")
        else:
            await msg.answer(t, reply_markup=keyboard, parse_mode="HTML")
        await target.answer()
    else:
        await target.answer(t, reply_markup=keyboard, parse_mode="HTML")
