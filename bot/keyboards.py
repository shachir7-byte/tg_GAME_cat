from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton


def build_keyboard(buttons: list, cols: int = 1, show_nav: bool = True, on_back: str = None, on_home: str = None) -> InlineKeyboardMarkup:
    rows = []
    current = []

    def push():
        if current:
            rows.append(list(current))
            current.clear()

    for btn in buttons:
        if isinstance(btn, (list, tuple)):
            for b in btn:
                current.append(b)
                if cols == 2 and len(current) == 2:
                    push()
                if cols == 1:
                    push()
        else:
            current.append(btn)
            if cols == 2 and len(current) == 2:
                push()
            if cols == 1:
                push()
    if current:
        push()

    if show_nav:
        nav = []
        if on_back:
            nav.append(InlineKeyboardButton(text="◀️ Назад", callback_data=on_back))
        if on_home:
            nav.append(InlineKeyboardButton(text="🏠 Меню", callback_data=on_home))
        if nav:
            rows.append(nav)

    return InlineKeyboardMarkup(inline_keyboard=[[b for b in row] for row in rows])


def simple_keyboard(items: list, cols: int = 1, on_back: str = None, on_home: str = None) -> InlineKeyboardMarkup:
    btns = []
    for it in items:
        btns.append(InlineKeyboardButton(text=it["text"], callback_data=it.get("action", "")))
    return build_keyboard(btns, cols=cols, show_nav=True, on_back=on_back, on_home=on_home)
