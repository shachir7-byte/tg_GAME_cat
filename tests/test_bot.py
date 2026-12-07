import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

# Ensure BOT_TOKEN and ADMIN_ID are set before importing bot.config
os.environ.setdefault("BOT_TOKEN", "123456:TEST_TOKEN")
os.environ["ADMIN_ID"] = "720293880"
_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp_db.close()
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_tmp_db.name.replace(chr(92), '/')}"

from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import InlineKeyboardButton, Message, CallbackQuery

from bot.db.session import AsyncSessionLocal, init_db, engine
from bot.engine.economy import buy_shop_item, heal_cat, hire_npc, fire_npc
from bot.engine.nicknames import validate_nickname
from bot.engine.persistence import load_player_state, save_player_state
from bot.engine.raid import run_raid, _handle_wipe
from bot.engine.shop import buy_item
from bot.engine.state import create_companion, create_initial_state, load_balance
from bot.engine.timers import sync_state, get_effective_stats
from bot.handlers import admin, companions, fallback, inventory, locations, menu, npc, profile, promo, raid, shop, shop_buy, start
from bot.keyboards import build_keyboard


BALANCE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "balance.json")


def _make_fsm(storage: MemoryStorage, user_id: int = 1001) -> FSMContext:
    return FSMContext(storage=storage, key=StorageKey(bot_id=1, chat_id=user_id, user_id=user_id))


def _make_message(text: str, user_id: int = 1001):
    msg = MagicMock(spec=Message)
    msg.text = text
    msg.from_user = SimpleNamespace(id=user_id, username="tester")
    msg.answer = AsyncMock()
    msg.edit_text = AsyncMock()
    return msg


def _make_callback(data: str, user_id: int = 1001):
    cb = MagicMock(spec=CallbackQuery)
    cb.data = data
    cb.from_user = SimpleNamespace(id=user_id, username="tester")
    cb.message = _make_message("", user_id=user_id)
    cb.answer = AsyncMock()
    return cb


class TestCatBot(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.balance = load_balance(BALANCE_PATH)

    @classmethod
    def tearDownClass(cls):
        try:
            os.remove(_tmp_db.name)
        except OSError:
            pass

    async def asyncSetUp(self):
        await init_db()

    async def asyncTearDown(self):
        await engine.dispose()

    def test_build_keyboard_nested_and_cols(self):
        btns = [[InlineKeyboardButton(text=f"B{i}", callback_data=f"b{i}")] for i in range(6)]
        kb1 = build_keyboard(btns, cols=1, show_nav=False)
        self.assertEqual(len(kb1.inline_keyboard), 6)
        self.assertEqual(len(kb1.inline_keyboard[0]), 1)
        self.assertEqual(kb1.inline_keyboard[0][0].text, "B0")
        kb2 = build_keyboard(btns, cols=2, show_nav=False)
        self.assertEqual(len(kb2.inline_keyboard), 3)
        self.assertEqual(len(kb2.inline_keyboard[0]), 2)
        self.assertEqual(kb2.inline_keyboard[0][1].text, "B1")

    def test_main_module_imports(self):
        import bot.main as main_mod
        dp = main_mod.build_dispatcher(self.balance)
        self.assertIsNotNone(dp)

    def test_shop_buy_and_heal_and_raid_and_wipe_protection(self):
        sd = create_initial_state()
        sd["owner_cat"] = create_companion(self.balance["starter_cats"][0], {"is_owner": True, "id": "owner_1"})
        whiskers_item = next(i for i in self.balance["shop_items"] if i["id"] == "whiskers_pack")
        res = buy_item(sd, whiskers_item, self.balance, qty=2)
        self.assertTrue(res["ok"])
        self.assertEqual(sd["whiskers"], 60)

        sd["energy"] = 20
        milk_item = next(i for i in self.balance["shop_items"] if i["id"] == "energy_milk")
        sd["catnip"] = 20
        res2 = buy_shop_item(sd, milk_item, self.balance)
        self.assertTrue(res2["ok"])
        self.assertEqual(sd["energy"], 70)

        sd["owner_cat"]["hp"] = 30
        sd["owner_cat"]["wounded"] = True
        heal_tier = self.balance["foods"][1]  # medium_heal: 3 whiskers -> +70 HP
        healed = heal_cat(sd, sd["owner_cat"], heal_tier)
        self.assertEqual(healed["hpRestored"], 70)
        self.assertEqual(sd["owner_cat"]["hp"], 100)
        self.assertFalse(sd["owner_cat"]["wounded"])

        loc = self.balance["locations"][0]  # yard, safe
        raid_res = run_raid(sd, loc, [sd["owner_cat"]], self.balance)
        self.assertTrue(raid_res["ok"])
        self.assertFalse(raid_res["wiped"])
        self.assertEqual(sd["total_raids"], 1)

        # Expensive (>= 1000 fish) and cheap companions on wipe
        cheap = create_companion(self.balance["companions"][0], {"id": "cheap_1"})
        rich = create_companion(
            next(c for c in self.balance["companions"] if c["id"] == "archibald_iii"),
            {"id": "rich_1"},
        )
        sd["companions"] = [cheap, rich]
        lost = _handle_wipe(sd, [sd["owner_cat"], cheap, rich], 100, self.balance, False)
        self.assertEqual([c["id"] for c in lost], ["cheap_1"])
        self.assertEqual(len(sd["companions"]), 1)
        self.assertEqual(sd["companions"][0]["hp"], 0)
        self.assertTrue(sd["companions"][0]["wounded"])

    async def test_full_handler_flow_and_persistence(self):
        storage = MemoryStorage()
        uid = 424242
        fsm = _make_fsm(storage, uid)

        async with AsyncSessionLocal() as session:
            # 1. /start onboarding
            m_start = _make_message("/start", uid)
            await start.cmd_start(m_start, fsm, self.balance, session)
            m_start.answer.assert_awaited()
            self.assertEqual(await fsm.get_state(), start.OnboardingStates.NICK.state)

            # 2. Random nick -> club selection
            cb_nick = _make_callback("nick_random", uid)
            await start.cb_nick_random(cb_nick, fsm, self.balance, session)
            self.assertEqual(await fsm.get_state(), start.OnboardingStates.CLUB.state)

            # 3. Pick club -> starter selection (button masked as Back)
            cb_club = _make_callback("club_bandits", uid)
            await start.cb_club(cb_club, fsm, self.balance, session)
            self.assertEqual(await fsm.get_state(), start.OnboardingStates.STARTER.state)
            starter_kb = cb_club.message.edit_text.call_args[1]["reply_markup"]
            self.assertEqual(starter_kb.inline_keyboard[-1][0].text, "◀️ Назад")
            self.assertEqual(starter_kb.inline_keyboard[-1][0].callback_data, "easter_btn")

            # 4. Pick starter -> main menu + state persisted!
            cb_starter = _make_callback("starter_baron_murzzi", uid)
            await start.cb_starter(cb_starter, fsm, self.balance, session)
            self.assertIsNone(await fsm.get_state())

        # New MemoryStorage simulates bot restart: state must load from SQLite!
        fresh_fsm = _make_fsm(MemoryStorage(), uid)
        async with AsyncSessionLocal() as session:
            sd = await load_player_state(session, uid, fresh_fsm, self.balance)
            self.assertTrue(sd["starter_picked"])
            self.assertIsNotNone(sd["owner_cat"])
            self.assertEqual(sd["club"]["id"], "bandits")

            # 5. /start after onboarding goes straight to menu without wiping state
            m_start2 = _make_message("/start", uid)
            await start.cmd_start(m_start2, fresh_fsm, self.balance, session)
            sent_text = m_start2.answer.call_args[0][0]
            self.assertIn("Барон Мурзи", sent_text)

            # 6. Locations -> confirm -> burn all energy -> menu
            await locations.cb_locations(_make_callback("screen_locations", uid), fresh_fsm, self.balance, session)
            await raid.cb_raid_confirm_loc(_make_callback("raid_confirm_yard", uid), fresh_fsm, self.balance, session)
            cb_burn = _make_callback("raid_burn_all_yard", uid)
            await raid.cb_raid_burn_all(cb_burn, fresh_fsm, self.balance, session)
            self.assertIn("Осталось энергии", cb_burn.message.edit_text.call_args[0][0])
            sd_after = await load_player_state(session, uid, fresh_fsm, self.balance)
            self.assertEqual(sd_after["total_raids"], 5)

            # 7. Squad stacking, Heal All, Gear, Shop, Вожаки, Inventory, Profile, Help
            await companions.cb_companions(_make_callback("screen_companions", uid), fresh_fsm, self.balance, session)
            await companions.cb_buy_companion(_make_callback("screen_buy_companion", uid), fresh_fsm, self.balance, session)
            await companions.cb_buy_companion_pick(_make_callback("buy_companion_pick_vasya_dvorovoy", uid), fresh_fsm, self.balance, session)
            sd_rich = await load_player_state(session, uid, fresh_fsm, self.balance)
            sd_rich["fish"] = 2000
            await save_player_state(session, uid, fresh_fsm, sd_rich)
            await companions.cb_buy_companion_qty(_make_callback("buy_companion_qty_vasya_dvorovoy:3", uid), fresh_fsm, self.balance, session)
            sd_stacked = await load_player_state(session, uid, fresh_fsm, self.balance)
            vasya = next(c for c in sd_stacked["companions"] if c["template_id"] == "vasya_dvorovoy")
            self.assertEqual(vasya["count"], 3)
            self.assertEqual(get_effective_stats(vasya, self.balance)["str"], vasya["stats"]["str"] * 3)

            # Mark owner wounded and test Heal All
            sd_stacked["owner_cat"]["hp"] = 40
            sd_stacked["owner_cat"]["wounded"] = True
            await save_player_state(session, uid, fresh_fsm, sd_stacked)
            await companions.cb_heal(_make_callback("screen_heal", uid), fresh_fsm, self.balance, session)
            await companions.cb_heal_all(_make_callback("heal_all_apply", uid), fresh_fsm, self.balance, session)
            sd_healed = await load_player_state(session, uid, fresh_fsm, self.balance)
            self.assertEqual(sd_healed["owner_cat"]["hp"], 100)
            await companions.cb_gear(_make_callback("screen_gear", uid), fresh_fsm, self.balance, session)

            await shop.cb_shop(_make_callback("screen_shop", uid), fresh_fsm, self.balance, session)
            await shop_buy.cb_shop_pick(_make_callback("shop_pick_energy_milk", uid), fresh_fsm, self.balance, session)
            await shop_buy.cb_shop_pick(_make_callback("shop_pick_whiskers_pack", uid), fresh_fsm, self.balance, session)
            await shop_buy.cb_shop_buy_qty(_make_callback("shop_buy_qty_whiskers_pack:3", uid), fresh_fsm, self.balance, session)

            await npc.cb_npc(_make_callback("screen_npc", uid), fresh_fsm, self.balance, session)
            await npc.cb_hire_npc(_make_callback("screen_hire_npc", uid), fresh_fsm, self.balance, session)
            await npc.cb_hire_npc_apply(_make_callback("hire_npc_brute", uid), fresh_fsm, self.balance, session)
            await npc.cb_fire_npc(_make_callback("screen_fire_npc", uid), fresh_fsm, self.balance, session)

            await inventory.cb_inventory(_make_callback("screen_inventory", uid), fresh_fsm, self.balance, session)
            await profile.cb_profile(_make_callback("screen_profile", uid), fresh_fsm, self.balance, session)
            await menu.cb_menu(_make_callback("menu", uid), fresh_fsm, self.balance, session)
            await menu.cb_help(_make_callback("screen_help", uid), fresh_fsm, self.balance, session)

            # Fallback unknown message
            m_unk = _make_message("неизвестный текст", uid)
            await fallback.fallback_unknown_message(m_unk)
            self.assertIn("Такой команды не существует", m_unk.answer.call_args[0][0])

            # /reset asks confirmation and does not wipe immediately
            m_reset = _make_message("/reset", uid)
            await start.cmd_reset(m_reset, fresh_fsm, self.balance, session)
            self.assertIn("уверены", m_reset.answer.call_args[0][0])
            sd_still = await load_player_state(session, uid, fresh_fsm, self.balance)
            self.assertTrue(sd_still["starter_picked"])

            # 8. Duplicate nickname rejection (case-insensitive)
            uid2 = 515151
            fsm2 = _make_fsm(MemoryStorage(), uid2)
            taken_nick = sd_after["nickname"]
            m_dup = _make_message(taken_nick.lower(), uid2)
            await start.msg_nick(m_dup, fsm2, self.balance, session)
            self.assertIn("уже занят", m_dup.answer.call_args[0][0])

            m_ok = _make_message("Котик_99", uid2)
            await start.msg_nick(m_ok, fsm2, self.balance, session)
            self.assertEqual(await fsm2.get_state(), start.OnboardingStates.CLUB.state)

            # 9. Admin panel + Promocodes creation & redemption
            m_non_admin = _make_message("/admin", uid2)
            await admin.cmd_admin(m_non_admin, fsm2, self.balance, session)
            self.assertIn("Недостаточно прав", m_non_admin.answer.call_args[0][0])

            admin_id = 720293880
            fsm_adm = _make_fsm(MemoryStorage(), admin_id)
            m_adm = _make_message("/admin", admin_id)
            await admin.cmd_admin(m_adm, fsm_adm, self.balance, session)
            self.assertIn("АДМИН-ПАНЕЛЬ", m_adm.answer.call_args[0][0])

            await admin.cb_admin_grant(_make_callback("admin_give_fish", admin_id), fsm_adm, self.balance, session)
            sd_adm = await load_player_state(session, admin_id, fsm_adm, self.balance)
            self.assertEqual(sd_adm["fish"], 1200)

            mock_bot = MagicMock()
            mock_bot.get_me = AsyncMock(return_value=SimpleNamespace(username="ULOV_SL_bot"))
            cb_tests = _make_callback("admin_tests", admin_id)
            await admin.cb_admin_tests(cb_tests, fsm_adm, self.balance, session, mock_bot)
            self.assertIn("ДИАГНОСТИКА", cb_tests.message.edit_text.call_args[0][0])

            # Admin creates promo -> user redeems -> repeat blocked
            await admin.cb_admin_promo_create(_make_callback("admin_promo_create", admin_id), fsm_adm, self.balance, session)
            m_create_promo = _make_message("MEOW100 300 15 5 10", admin_id)
            await admin.msg_admin_promo_create(m_create_promo, fsm_adm, self.balance, session)
            self.assertIn("MEOW100", m_create_promo.answer.call_args[0][0])

            ok_p, msg_p = await promo.redeem_promocode(session, uid, "meow100", fresh_fsm, self.balance)
            self.assertTrue(ok_p)
            self.assertIn("+300 🐟", msg_p)
            ok_p2, _ = await promo.redeem_promocode(session, uid, "MEOW100", fresh_fsm, self.balance)
            self.assertFalse(ok_p2)

    def test_nickname_validation_and_security(self):
        for valid in ("Барсик_77", "Cat-Pro", "Сабля", "Корабля", "Котик99"):
            self.assertTrue(validate_nickname(valid).ok, f"Expected valid: {valid}")
        for invalid in (
            "<script>alert(1)</script>",
            "' OR 1=1--",
            "bad\u200bnick",
            "/admin",
            "@barsik",
            "123456",
            "_barsik",
            "barsik--1",
            "ab",
            "admin",
            "аdmin",
            "пидр",
            "КотоГрад_1",
            "Support",
            "4dm1n",
        ):
            self.assertFalse(validate_nickname(invalid).ok, f"Expected invalid: {invalid}")

    def test_passive_income_sync(self):
        sd = create_initial_state()
        sd["starter_picked"] = True
        sd["fish"] = 100
        sd["last_updated"] = 1_000_000
        sync_state(sd, 1_000_000 + 2 * 3600 * 1000, self.balance)
        self.assertEqual(sd["fish"], 148)


if __name__ == "__main__":
    unittest.main()
