# DECISIONS.md (Лор разработки КОТОГРАД / `cat_bot_ai` — ключевые решения, идеи, реализация и журнал фиксов/отладки; ведётся Antigravity)

> **Предназначение файла:** Единый лор и кодекс разработки Telegram-бота **КОТОГРАД** (`@ULOV_SL_bot`, локально `cat_bot/`, на сервере `Barabashka` — `~/bots/cat_bot_ai`). Здесь фиксируется с датами: какие **идеи** ждут реализации, что уже в **реализации** и обязано работать, хронология **фиксов и отладки** (история как терминал), что **утверждено / обязательно** и что **отметено как несовместимое**. Мелкие баги записываются кратко; крупные и повторяющиеся 2+ раза разбираются подробно.

---

## 💡 Идеи (до реализации)

> Сюда попадают все новые задумки до того, как они уйдут в код и тесты. После реализации переносим пункт с датой в раздел **«Реализация»**.

- **[2026-12-07]** Покупка и надевание экипировки на конкретного кота в `screen_gear` (учёт бонусов `bonus_str/agi/end/lck/ins` из `gear_equipped` в `_calc_team_power`).
- **[2026-12-07]** Использование и продажа предметов из инвентаря (`case_key` — открытие кейсов, `golden_fish` — `+1` уровень коту, `royal_catnip` — `+35 🌿`, `lucky_rod` — `×3` рыбы на вылазку, продажа лута с бонусом НПС «Барыга»).
- **[2026-12-07]** Ручное увольнение НПС с подтверждением (`fire_npc` уже есть в `economy.py`, нужно вывести кнопку в `screen_npc`).
- **[2026-12-07]** Полная активация бонусов всех клубов в коде (`shadows` — шанс находок, `fishermen` — `+10%` к ресурсам, `murrers` — `+1` реген энергии).
- **[2026-12-07]** Таймер реального времени вылазки / защита от спама кнопкой вылазки (cooldown или статус активной вылазки в `active_raids`).

---

## ✅ Реализация (что уже реализовано и должно работать)

- **[2026-12-07 | MVP + Antigravity]** **Онбординг и профиль:** `/start` (уникальный никнейм с проверкой по БД и анти-инъекционным фильтром / случайный ник → выбор клуба → выбор стартового кота или пасхалка «Прожарка» на цифру `4`), повторный `/start` открывает меню без потери прогресса, `/reset` сбрасывает сохранение.
- **[2026-12-07 | Antigravity]** **Система никнеймов (`bot/engine/nicknames.py`, `data/nicknames_rules.json`):**
  - Уникальность без учёта регистра в БД (`players.nickname_lower` с `UNIQUE` индексом + проверка до сохранения).
  - Разрешены только `3–20` символов (`А-Яа-яЁё`, `A-Za-z`, `0-9`, `_`, `-`, минимум 1 буква, без пробелов, спецсимволов, управляющих символов, `--`/`__`).
  - База нетрогаемых/зарезервированных ников (`admin`, `котоград`, `support`, `antigravity`, `root` и т.д. с защитой от омоглифов и leetspeak вроде `аdmin`, `4dm1n`) и фильтр запрещённых слов.
- **[2026-12-07 | Antigravity]** **Админ-панель (`bot/handlers/admin.py`, `ADMIN_ID=720293880`):** `/admin` и кнопка `🛠 Админ-панель` в меню (строго для `ADMIN_IDS`), встроенные автотесты и диагностика (БД, Telegram API/прокси, APScheduler, тесты ников, smoke-тест движка), админ-привилегии (`+1000 🐟`, `+500 🌿`, `+100 ✂️`, `⚡`, `+1 уровень`, лечение котов), список игроков, тестер ников, ручной запуск ивента «Дождь с хвостами» и рассылка.
- **[2026-12-07 | Antigravity]** **Персистентность в SQLite (`kotograd.db`):** `bot/engine/persistence.py` (`load_player_state` / `save_player_state`), хранение полного стейта в `players.state_json` + синхронизация скалярных полей `Player`, режим `WAL`, автомиграция колонки `state_json` в `init_db()`.
- **[2026-12-07 | Antigravity]** **Игровой цикл:**
  - Локации и вылазки (`screen_locations` → `raid_confirm_*` → `raid_start_*`, комнаты, лут, опыт, уровни, вайп и оберег 9-й жизни).
  - Коты и лечение (`screen_companions`, найм за `🐟` и `🌿`, лечение кормами за `✂️ Усы`).
  - Лавка NPC (`screen_shop` с ротацией раз в 24ч, мгновенное зачисление `whiskers_pack` и `energy_milk`, предметы в инвентарь).
  - НПС-коты (`screen_npc`, найм с пересчётом `energy_cap`, автосписание зарплат раз в 24ч / отгул).
  - Инвентарь и профиль (`screen_inventory`, `screen_profile`, возврат на `🏠 Меню` по `callback_data="menu"`).
- **[2026-12-07 | Antigravity]** **Глобальный ивент и инфраструктура:** `APScheduler` («Дождь с хвостами» в 13:00 и 19:00 МСК), логи в `logs/bot.log` (ротация 10 МБ × 3), автотесты `tests/test_bot.py`, systemd user-сервис `cat_bot_ai.service` на `Barabashka` (`Linger=yes`).

---

## 🔧 Фиксы и отладка (главный раздел — терминал и история)

### `[2026-12-07]` Сессия подхвата проекта Antigravity (`cat_bot_ai`)

1. **`[CRIT]` Невозможность входа по SSH с Mac (`Permission denied (publickey,password)`)** *(повторная ловушка)*
   - *Симптом:* `ssh 192.168.0.49` на Mac подставлял локального юзера `zimys` → отказ сервера.
   - *Фикс:* Подтверждён рабочий пользователь сервера `chiki_bamboni` (`Barabashka`). Добавлена инструкция для Mac (`ssh chiki_bamboni@192.168.0.49`, `ssh-copy-id`, `~/.ssh/config`).

2. **`[CRIT]` Потеря состояния игрока (`MemoryStorage` + затирание в коде)** *(повторялась в 2 местах)*
   - *Симптом:* После онбординга `await state.clear()` в `start.py` обнулял `state_data`; после каждой вылазки `raid.py` делал `state.update_data(state_data=result.get("_state", {}))` (ключа `_state` не существует); при рестарте бота всё пропадало.
   - *Фикс:* Реализован `bot/engine/persistence.py`, `state_json` в таблице `players`, переход с `state.clear()` на `state.set_state(None)`, удалена перезапись `_state` в `raid.py`. Проверено тестом с имитацией рестарта.

3. **`[CRIT]` Пустые и падающие inline-клавиатуры (`bot/keyboards.py`)**
   - *Симптом:* Хендлеры передавали `[[InlineKeyboardButton(...)]]`, а `build_keyboard` делал `rows.append(current)` и сразу `current.clear()` — в итоге `inline_keyboard` содержал пустые списки `[[]]` по ссылке!
   - *Фикс:* В `build_keyboard` добавлен разворот вложенных списков и `rows.append(list(current))`.

4. **`[CRIT]` Падения на старте и в хендлерах (ошибки портирования с JS)**
   - *`main.py`:* импорт `sync_state` из `bot.engine.state` (перенесён/убран, реальный модуль — `timers.py`), несуществующий `BALANCE` в `trigger_rain_event` → передаётся `balance` и обновляется `state_json`.
   - *`start.py`:* `OnboardingStates` были строками вместо `StatesGroup`/`State()`; добавлена защита от не-текстовых сообщений.
   - *`menu.py`:* отсутствовал обработчик `callback_data="menu"` → добавлен `cb_menu`.
   - *`companions.py`:* невалидный `disabled=` в `InlineKeyboardButton` (Pydantic `ValidationError`) заменён на `✅`/`❌` и проверку в `cb_heal_food`; исправлен фильтр раненых с `hp == max_hp`; поддержана покупка `Сфинкс-Оракул` за `🌿`.
   - *`shop.py` / `economy.py`:* `buy_item` не передавал `balance` в `buy_shop_item`; `whiskers_pack` и `energy_milk` теперь пополняют ресурсы напрямую.
   - *`npc.py` / `base.py`:* добавлена проверка `tpl is None`, `MAX_TEXT` увеличен до `3500`, безопасный `edit_text` с fallback на `answer`.

5. **`[BUILD]` Деплой на Linux (`Barabashka`): права `scp` и отсутствие `greenlet`**
   - *Симптом 1:* После `scp -r` с Windows на Linux `compileall` падал с `PermissionError: 'bot/__pycache__'`. Фикс: `chmod -R u+rwX bot data tests`.
   - *Симптом 2:* Чистый `venv` на Ubuntu упал на импорте SQLAlchemy asyncio (`No module named 'greenlet'`). Фикс: в `requirements.txt` закреплены `SQLAlchemy[asyncio]>=2.0.0` и `greenlet`.
   - *Верификация:* `compileall` + `unittest` (`4/4 OK`) на локальной машине и на сервере; запущен `cat_bot_ai.service` (`active (running)`).

6. **`[CRIT]` Бот перезапускался каждые 60 сек и не отвечал (`TelegramNetworkError: Request timeout error`)**
   - *Симптом:* В `bot.log` каждую минуту `Start polling` → `Polling stopped`, в `journalctl`: `TelegramNetworkError: HTTP Client says - Request timeout error` на `bot.get_me()`.
   - *Причина:* На сервере `Barabashka` прямое соединение до `api.telegram.org` не проходит без локального прокси, а `PROXY_URL` не был прописан в `.env` и `AiohttpSession`. При включении прокси также требуется пакет `aiohttp-socks` (`RuntimeError: install aiohttp-socks`).
   - *Фикс:* Добавлен `PROXY_URL` (и `ADMIN_ID=720293880`) в `bot/config.py`, `AiohttpSession(proxy=PROXY_URL)` в `bot/main.py`, `aiohttp-socks` в `requirements.txt`, а в `.env` на сервере прописан `PROXY_URL=http://192.168.0.98:7897`.

7. **`[SEC]` Защита регистрации и уникальность никнеймов**
   - *Задача:* Исключить дубликаты ников в мультиплеере, XSS/HTML/SQLi-атаки через ник, нецензурную лексику и захват системных/нетрогаемых имён.
   - *Фикс:* Введена нормализация NFKC + строгий whitelist в `nicknames.py`, проверка омоглифов, уникальная колонка `nickname_lower` в SQLite.

---

## 📌 Утверждено и Обязательно (Must-Have)

- **Стек:** Python 3.11+, `aiogram 3.x`, `SQLAlchemy[asyncio] 2.0 + aiosqlite`, `APScheduler`, `python-dotenv`.
- **Точка входа:** `python -m bot.main`.
- **Безопасность:** `.env` с `BOT_TOKEN` строго в `.gitignore`, никогда не коммитится; никаких захардкоженных токенов в коде/логах.
- **Качество перед деплоем:** перед заливкой на `Barabashka` обязательно прогонять `compileall` и `unittest discover -s tests -v`.
- **Лор:** `DECISIONS.md` обновляется в каждом значимом коммите (идеи → до реализации, готовое → в реализацию с датой, баги → в фиксы).

---

## 🚫 Отклонено / Несовместимо (что отмели и почему)

| Что отклонено | Почему несовместимо / отмели | Что принято взамен |
|---|---|---|
| Хранение состояния только в `FSMContext(MemoryStorage)` | Терялось при перезапуске и затиралось при `state.clear()` | Персистентность в SQLite `players.state_json` |
| Вход на сервер под `zimys@192.168.0.49` | Пользователя `zimys` на `Barabashka` нет | Рабочий пользователь `chiki_bamboni@192.168.0.49` |
| Хранение проекта на Рабочем столе Mac / в iCloud | iCloud портит/обнуляет файлы проекта | Локальная папка разработки / `cat_bot` и `~/bots/cat_bot_ai` |
| `disabled=` в `InlineKeyboardButton` | Не поддерживается Telegram Bot API / Pydantic | Маркировка `✅` / `❌` и проверка баланса в callback |
| `SQLAlchemy>=2.0.0` без `[asyncio]` в `requirements.txt` | На чистом Linux падает без `greenlet` | `SQLAlchemy[asyncio]>=2.0.0` + `greenlet` |
