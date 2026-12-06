from dataclasses import dataclass
import json
import os
import random
import re
import unicodedata
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import Player

RULES_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "nicknames_rules.json",
)

ALLOWED_NICK_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9_-]+$")
HAS_LETTER_RE = re.compile(r"[A-Za-zА-Яа-яЁё]")
BAD_SEPARATORS_RE = re.compile(r"(^[_-]|[_-]$|--|__)")

_CONFUSABLES = str.maketrans({
    "а": "a", "е": "e", "ё": "e", "о": "o", "р": "p", "с": "c",
    "х": "x", "к": "k", "м": "m", "т": "t", "у": "y", "н": "h",
    "в": "b", "і": "i", "ї": "i",
    "0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t",
})

_DEFAULT_RULES = {
    "min_length": 3,
    "max_length": 20,
    "allowed_description": "3–20 символов: русские/латинские буквы, цифры, _ и -. Минимум 1 буква. Без пробелов, спецсимволов и --/__.",
    "reserved_untouchable": [
        "admin", "administrator", "root", "system", "moderator", "moder",
        "support", "bot", "kotograd", "котоград", "админ", "администратор",
        "модератор", "система", "поддержка", "бот", "antigravity", "owner",
    ],
    "reserved_substrings": [
        "admin", "админ", "moder", "модер", "kotograd", "котоград",
        "support", "поддерж", "antigravity",
    ],
    "forbidden_substrings": [
        "хуй", "хуя", "пизд", "пидор", "пидар", "шлюх", "гандон", "мудак",
        "долбо", "залуп", "fuck", "bitch", "whore", "faggot", "nigger", "nigga",
        "hitler", "гитлер",
    ],
}

_WHOLE_TOKEN_FORBIDDEN_RE = re.compile(
    r"(?:^|[_-])(бля|бляд|блять|сука|суки|еба|ебать|ебал|еблан|ебу|dick|cock|cunt|shit)(?:[_-]|$)"
)


@dataclass
class NicknameCheckResult:
    ok: bool
    normalized: str
    error: str = ""


def load_nickname_rules() -> dict:
    try:
        with open(RULES_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        return dict(_DEFAULT_RULES)


def _skeleton(text: str) -> str:
    return text.lower().translate(_CONFUSABLES)


def validate_nickname(raw: Optional[str], rules: Optional[dict] = None) -> NicknameCheckResult:
    """Validate nickname against anti-injection whitelist, reserved names, and profanity rules."""
    if not raw or not isinstance(raw, str):
        return NicknameCheckResult(False, "", "Введите никнейм текстом.")

    rules = rules or load_nickname_rules()
    min_len = int(rules.get("min_length", 3))
    max_len = int(rules.get("max_length", 20))

    # NFKC normalization prevents Unicode width/compat spoofing while preserving Cyrillic/Latin
    nick = unicodedata.normalize("NFKC", raw).strip()

    if any(unicodedata.category(ch).startswith("C") for ch in nick):
        return NicknameCheckResult(False, "", "Никнейм содержит недопустимые управляющие символы.")

    if len(nick) < min_len or len(nick) > max_len:
        return NicknameCheckResult(
            False,
            "",
            f"Длина никнейма должна быть от {min_len} до {max_len} символов.",
        )

    if not ALLOWED_NICK_RE.match(nick):
        return NicknameCheckResult(
            False,
            "",
            "Разрешены только русские и латинские буквы, цифры, «_» и «-» (без пробелов и спецсимволов).",
        )

    if not HAS_LETTER_RE.search(nick):
        return NicknameCheckResult(False, "", "Никнейм должен содержать хотя бы одну букву.")

    if BAD_SEPARATORS_RE.search(nick):
        return NicknameCheckResult(
            False,
            "",
            "Никнейм не должен начинаться/заканчиваться на «_» или «-» и содержать «--» или «__».",
        )

    lower = nick.lower()
    compact = re.sub(r"[_-]+", "", lower)
    skel = _skeleton(lower)
    skel_compact = re.sub(r"[_-]+", "", skel)

    reserved = {x.lower() for x in rules.get("reserved_untouchable", [])}
    reserved_skel = {_skeleton(x) for x in reserved}
    if (
        lower in reserved
        or compact in reserved
        or skel in reserved_skel
        or skel_compact in reserved_skel
    ):
        return NicknameCheckResult(
            False,
            "",
            "Этот никнейм зарезервирован системой и является нетрогаемым.",
        )

    for sub in rules.get("reserved_substrings", []):
        s_low = sub.lower()
        s_skel = _skeleton(s_low)
        if s_low in compact or s_skel in skel_compact:
            return NicknameCheckResult(
                False,
                "",
                "Никнейм содержит зарезервированное служебное слово.",
            )

    for bad in rules.get("forbidden_substrings", []):
        b_low = bad.lower()
        b_skel = _skeleton(b_low)
        if b_low in lower or b_low in compact or b_skel in skel_compact:
            return NicknameCheckResult(
                False,
                "",
                "Никнейм содержит запрещённое слово.",
            )

    if _WHOLE_TOKEN_FORBIDDEN_RE.search(lower) or _WHOLE_TOKEN_FORBIDDEN_RE.search(skel):
        return NicknameCheckResult(
            False,
            "",
            "Никнейм содержит запрещённое слово.",
        )

    return NicknameCheckResult(True, nick, "")


async def is_nickname_taken(
    db_session: AsyncSession,
    nick: str,
    exclude_user_id: Optional[int] = None,
) -> bool:
    """Check case-insensitive nickname uniqueness in SQLite."""
    target = nick.lower()
    stmt = select(Player.user_id).where(Player.nickname_lower == target)
    if exclude_user_id is not None:
        stmt = stmt.where(Player.user_id != exclude_user_id)
    res = await db_session.execute(stmt)
    return res.scalar_one_or_none() is not None


async def pick_unique_random_nickname(
    db_session: AsyncSession,
    exclude_user_id: Optional[int] = None,
) -> str:
    """Generate a valid, unique random cat nickname."""
    names = ["Мурзик", "Барсик", "Вася", "Кузя", "Маркиз", "Семён", "Тимофей", "Рыжик", "Персик", "Пушок"]
    for _ in range(30):
        candidate = f"{random.choice(names)}_{random.randint(10, 9999)}"
        if validate_nickname(candidate).ok and not await is_nickname_taken(db_session, candidate, exclude_user_id):
            return candidate
    return f"Кот_{random.randint(10000, 99999)}"
