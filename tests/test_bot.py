import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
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
from sqlalchemy import select

from bot.db.models import ClanRaidJob, Player
from bot.db.session import AsyncSessionLocal, init_db, engine
from bot.engine.clans import (
    ensure_clan_state,
    toggle_clan_location,
    fortify_clan_location,
    start_clan_raid,
    resolve_clan_raid_job,
    settle_weekly_clan_war,
    attack_clan_boss,
    get_or_spawn_boss,
    run_monthly_wipe,
)
from bot.engine.economy import (
    buy_shop_item,
    heal_cat,
    format_stacked_items,
    create_key_item,
    roll_location_key_id,
    roll_boss_key_id,
)
from bot.engine.nicknames import validate_nickname
from bot.engine.persistence import load_player_state, save_player_state
from bot.engine.raid import (
    run_raid,
    _handle_defeat,
    calc_tier_max_loss_pct,
    calc_luck_mitigation,
    calc_win_with_loss_chance,
    apply_account_cat_losses,
    count_account_cats,
)
from bot.engine.shop import buy_item
from bot.engine.state import create_companion, create_initial_state, load_balance
from bot.engine.timers import sync_state, get_effective_stats, calc_squad_power, calc_passive_fish_per_hour
from bot.engine.worker import send_batched_messages
from bot.handlers import (
    admin, community, companions, fallback, inventory,
    locations, menu, npc, profile, promo, raid, shop, shop_buy, start,
)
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
        kb2 = build_keyboard(btns, cols=2, show_nav=False)
        self.assertEqual(len(kb2.inline_keyboard), 3)
        self.assertEqual(len(kb2.inline_keyboard[0]), 2)

    def test_main_module_imports_and_balance_clean(self):
        import bot.main as main_mod
        dp = main_mod.build_dispatcher(self.balance)
        self.assertIsNotNone(dp)
        self.assertNotIn("fatigue", self.balance["game"])
        self.assertEqual(len(self.balance["locations"]), 10)
        self.assertEqual(len(self.balance["clan_locations"]), 10)
        self.assertEqual(len(self.balance["clubs"]), 5)
        self.assertEqual(len(self.balance["npc_types"]), 10)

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
        heal_tier = self.balance["foods"][1]
        healed = heal_cat(sd, sd["owner_cat"], heal_tier)
        self.assertEqual(healed["hpRestored"], 70)
        self.assertEqual(sd["owner_cat"]["hp"], 100)
        self.assertFalse(sd["owner_cat"]["wounded"])

        loc = self.balance["locations"][0]
        raid_res = run_raid(sd, loc, [sd["owner_cat"]], self.balance)
        self.assertTrue(raid_res["ok"])
        self.assertFalse(raid_res["wiped"])
        self.assertEqual(sd["total_raids"], 1)

        cheap = create_companion(self.balance["companions"][0], {"id": "cheap_1", "count": 10})
        rich = create_companion(
            next(c for c in self.balance["companions"] if c["id"] == "archibald_iii"),
            {"id": "rich_1"},
        )
        sd["companions"] = [cheap, rich]
        total_before = count_account_cats(sd)  # 1 owner + 10 cheap + 1 rich = 12
        # Tier 5: 0% losses on defeat
        self.assertEqual(calc_tier_max_loss_pct(5), 0.0)
        lost_t5, _ = _handle_defeat(sd, [sd["owner_cat"], cheap, rich], 100, 5, calc_luck_mitigation(0), self.balance, False)
        self.assertEqual(lost_t5, [])
        # Tier 6..9 scales: 10%, 20%, 30%, 40%, never > 50% total account
        self.assertEqual(calc_tier_max_loss_pct(6), 0.10)
        self.assertEqual(calc_tier_max_loss_pct(7), 0.20)
        self.assertEqual(calc_tier_max_loss_pct(8), 0.30)
        self.assertEqual(calc_tier_max_loss_pct(9), 0.40)
        self.assertEqual(calc_tier_max_loss_pct(10), 0.50)

        lost_t9, comp_t9 = _handle_defeat(sd, [sd["owner_cat"], cheap, rich], 100, 9, calc_luck_mitigation(0), self.balance, False)
        lost_qty = sum(c.get("lost_count", 1) for c in lost_t9)
        self.assertLessEqual(lost_qty, total_before // 2)
        self.assertEqual(lost_qty, 4)  # 40% of 10 cheap cats
        self.assertGreater(comp_t9, 0)
        self.assertEqual(rich["hp"], 0)
        self.assertTrue(rich["wounded"])

        # Win-with-losses 5-15% and luck mitigation
        self.assertEqual(calc_win_with_loss_chance(4, 0), 0.0)
        self.assertTrue(0.05 <= calc_win_with_loss_chance(5, 0) <= 0.15)
        self.assertTrue(0.05 <= calc_win_with_loss_chance(10, 0) <= 0.15)
        self.assertLess(calc_luck_mitigation(50)["loss_pct_mult"], calc_luck_mitigation(0)["loss_pct_mult"])

        # Global 50% account cap enforcement even if raw_loss_pct=0.90
        sd_cap = create_initial_state()
        sd_cap["owner_cat"] = create_companion(self.balance["starter_cats"][0], {"is_owner": True, "id": "o1"})
        sd_cap["companions"] = [create_companion(self.balance["companions"][0], {"id": "c1", "count": 4})]
        # Total account = 5 -> max allowed lost = 2 (<= 50%)
        lost_cap = apply_account_cat_losses(sd_cap, None, raw_loss_pct=0.90, max_account_ratio=0.50)
        self.assertLessEqual(sum(x["lost_count"] for x in lost_cap), 2)

    async def test_full_handler_flow_clans_boss_gear_wipe_and_worker(self):
        storage = MemoryStorage()
        uid = 424242
        fsm = _make_fsm(storage, uid)
        mock_bot = MagicMock()
        mock_bot.get_me = AsyncMock(return_value=SimpleNamespace(username="ULOV_SL_bot"))
        mock_bot.send_message = AsyncMock()

        async with AsyncSessionLocal() as session:
            # 1. Onboarding
            await start.cmd_start(_make_message("/start", uid), fsm, self.balance, session)
            await start.cb_nick_random(_make_callback("nick_random", uid), fsm, self.balance, session)
            cb_club = _make_callback("club_bandits", uid)
            await start.cb_club(cb_club, fsm, self.balance, session)
            starter_kb = cb_club.message.edit_text.call_args[1]["reply_markup"]
            self.assertEqual(starter_kb.inline_keyboard[-1][0].text, "◀️ Назад")
            await start.cb_starter(_make_callback("starter_baron_murzzi", uid), fsm, self.balance, session)
            self.assertIsNone(await fsm.get_state())

        # Fresh FSM (simulating restart) -> 6-button menu for player
        fresh_fsm = _make_fsm(MemoryStorage(), uid)
        async with AsyncSessionLocal() as session:
            m_start2 = _make_message("/start", uid)
            await start.cmd_start(m_start2, fresh_fsm, self.balance, session)
            menu_kb = m_start2.answer.call_args[1]["reply_markup"]
            flat_texts = [b.text for row in menu_kb.inline_keyboard for b in row]
            self.assertEqual(len(flat_texts), 6)
            self.assertIn("💬 Сообщество", flat_texts)

            # 2. Locations (10 visible) + Burn all energy
            cb_locs = _make_callback("screen_locations", uid)
            await locations.cb_locations(cb_locs, fresh_fsm, self.balance, session)
            self.assertIn("10. Замок Хозяина", cb_locs.message.edit_text.call_args[0][0])
            await raid.cb_raid_confirm_loc(_make_callback("raid_confirm_yard", uid), fresh_fsm, self.balance, session)
            await raid.cb_raid_burn_all(_make_callback("raid_burn_all_yard", uid), fresh_fsm, self.balance, session)

            # 3. Clan Locations, Scrap Fortification, 1h Clan Raid -> Inventory Reward Pack
            sd = await load_player_state(session, uid, fresh_fsm, self.balance)
            sd["scrap"] = 100
            sd["fish"] = 3000
            await save_player_state(session, uid, fresh_fsm, sd)

            clan = await ensure_clan_state(session, "bandits", self.balance)
            self.assertEqual(clan.leader_id, uid)
            # Non-selected location rejected
            ok_bad, _ = await start_clan_raid(session, uid, sd, "bandits", "clan_10", 50, self.balance)
            self.assertFalse(ok_bad)
            # Leader toggles clan_10 on (after removing clan_3, force=True for any weekday test)
            await toggle_clan_location(session, "bandits", uid, "clan_3", self.balance, force=True)
            ok_tgl, _ = await toggle_clan_location(session, "bandits", uid, "clan_10", self.balance, force=True)
            self.assertTrue(ok_tgl)

            # Fortify with scrap (verify scrap deducted and defense computed)
            scrap_before = sd["scrap"]
            ok_f, _ = await fortify_clan_location(session, sd, "bandits", "clan_10", 50, self.balance)
            self.assertTrue(ok_f)
            self.assertEqual(sd["scrap"], scrap_before - 50)
            await save_player_state(session, uid, fresh_fsm, sd)

            # Start & split clan raid % across 2 active clan locations -> [КВ] tags & reward packs
            ok_cr1, cr1_msg = await start_clan_raid(session, uid, sd, "bandits", "clan_1", 40, self.balance, duration_seconds=0)
            self.assertTrue(ok_cr1)
            self.assertIn("[КВ", cr1_msg)
            self.assertIn("60%", cr1_msg)
            ok_cr2, cr2_msg = await start_clan_raid(session, uid, sd, "bandits", "clan_10", 60, self.balance, duration_seconds=0)
            self.assertTrue(ok_cr2)
            self.assertIn("100%", cr2_msg)
            # Exceeding 100% blocked
            ok_cr3, _ = await start_clan_raid(session, uid, sd, "bandits", "clan_2", 10, self.balance, duration_seconds=0)
            self.assertFalse(ok_cr3)
            j_res = await session.execute(select(ClanRaidJob).where(ClanRaidJob.user_id == uid, ClanRaidJob.status == "active"))
            for job in j_res.scalars().all():
                out = await resolve_clan_raid_job(session, job, self.balance)
                self.assertIn("[КВ", out["text"])
                self.assertIn("Инвентарь", out["text"])
            await session.commit()

            # Reset fresh_fsm cache so it reads updated DB inventory
            await fresh_fsm.update_data(state_data=None)
            await inventory.cb_inv_activate_packs(_make_callback("inv_activate_packs", uid), fresh_fsm, self.balance, session)

            # 4. Weekly clan war settle: score < MIN_CLAN_WIN_SCORE (500) gets 50% (defeat protection against empty/low-activity clans)
            notifs = await settle_weekly_clan_war(session, self.balance)
            self.assertTrue(any("награда 50%" in n["text"] for n in notifs))

            # 5. Boss Fight: damage, cooldown, kill -> reward pack in inventory, 24h expiry -> half reward
            await locations.cb_boss(_make_callback("screen_boss", uid), fresh_fsm, self.balance, session, mock_bot)
            sd_b = await load_player_state(session, uid, fresh_fsm, self.balance)
            # Give squad huge power to one-shot boss
            sd_b["companions"].append(create_companion(self.balance["companions"][-1], {"count": 100}))
            await save_player_state(session, uid, fresh_fsm, sd_b)
            ok_hit, hit_msg, boss_notifs = await attack_clan_boss(session, uid, sd_b, "bandits", self.balance)
            self.assertTrue(ok_hit)
            self.assertIn("добили", hit_msg)
            self.assertTrue(len(boss_notifs) >= 1)

            # Check expired 24h boss halves reward
            boss, _ = await get_or_spawn_boss(session, "shadows", self.balance)
            boss.damage_log = {str(uid): 100}
            boss.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            await session.commit()
            _, exp_notifs = await get_or_spawn_boss(session, "shadows", self.balance)
            self.assertTrue(any("половина награды" in n["text"] for n in exp_notifs))

            # 6. Equipment, 3-tier keys (5/day fish limit vs unlimited catnip), batch cases & Sell ALL
            await fresh_fsm.update_data(state_data=None)
            sd_k = await load_player_state(session, uid, fresh_fsm, self.balance)
            sd_k["fish"] = 10000
            sd_k["catnip"] = 2500
            silver_item = next(i for i in self.balance["shop_items"] if i["id"] == "silver_key")
            self.assertTrue(buy_shop_item(sd_k, silver_item, self.balance, qty=5)["ok"])
            self.assertFalse(buy_shop_item(sd_k, silver_item, self.balance, qty=1)["ok"])  # 6th fish purchase blocked
            # Unlimited purchase for catnip
            self.assertTrue(buy_shop_item(sd_k, silver_item, self.balance, qty=10, currency="catnip_alt")["ok"])
            await save_player_state(session, uid, fresh_fsm, sd_k)
            # Batch open 5, custom open 3, open all remaining 7
            await inventory.cb_inv_case_open(_make_callback("inv_case_open_silver_key:5", uid), fresh_fsm, self.balance, session)
            await inventory.cb_inv_case_custom(_make_callback("inv_case_custom_silver_key", uid), fresh_fsm, self.balance, session)
            self.assertEqual(await fresh_fsm.get_state(), inventory.InventoryStates.OPEN_CASES_QTY.state)
            await inventory.msg_inv_case_custom_qty(_make_message("3", uid), fresh_fsm, self.balance, session)
            self.assertIsNone(await fresh_fsm.get_state())
            await inventory.cb_inv_case_open(_make_callback("inv_case_open_silver_key:all", uid), fresh_fsm, self.balance, session)

            # Sell ALL button test
            sd_s = await load_player_state(session, uid, fresh_fsm, self.balance)
            for idx in range(4):
                sd_s.setdefault("inventory", []).append({
                    "id": f"mb_{idx}", "item_id": "magic_button", "name": "Волшебная пуговица", "type": "artefact", "amount": 1
                })
            fish_before_sell = sd_s["fish"]
            await save_player_state(session, uid, fresh_fsm, sd_s)
            await inventory.cb_inv_sell_all_apply(_make_callback("inv_sell_all_magic_button", uid), fresh_fsm, self.balance, session)
            sd_after_sell = await load_player_state(session, uid, fresh_fsm, self.balance)
            self.assertEqual(sd_after_sell["fish"], fish_before_sell + 4 * 250)
            self.assertFalse(any(it.get("item_id") == "magic_button" for it in sd_after_sell["inventory"]))

            # Solo raid defeat text must NOT contain "вайп"
            cb_res_msg = _make_callback("raid_start_yard", uid)
            await raid._show_result(
                cb_res_msg,
                {"wiped": True, "outcome": "defeat", "defeatReason": "Отряд отступил перед «Дикий кот»", "catnipComp": 10, "location": self.balance["locations"][0]},
                self.balance,
                sd_after_sell,
            )
            defeat_text = cb_res_msg.message.edit_text.call_args[0][0]
            self.assertNotIn("вайп", defeat_text.lower())
            self.assertIn("Обычная вылазка", defeat_text)

            await shop_buy.cb_shop_gear_buy(_make_callback("shop_gear_buy_collar", uid), fresh_fsm, self.balance, session)
            await shop_buy.cb_shop_gear_buy(_make_callback("shop_gear_buy_collar", uid), fresh_fsm, self.balance, session)
            await shop_buy.cb_shop_gear_buy(_make_callback("shop_gear_buy_cat_hat", uid), fresh_fsm, self.balance, session)
            await inventory.cb_inv_gear_equip(_make_callback("inv_gear_equip_collar", uid), fresh_fsm, self.balance, session)
            await inventory.cb_inv_gear_equip(_make_callback("inv_gear_equip_cat_hat", uid), fresh_fsm, self.balance, session)
            cb_dup_gear = _make_callback("inv_gear_equip_collar", uid)
            await inventory.cb_inv_gear_equip(cb_dup_gear, fresh_fsm, self.balance, session)
            cb_dup_gear.answer.assert_awaited()
            sd_eq = await load_player_state(session, uid, fresh_fsm, self.balance)
            self.assertEqual(sd_eq["gear_equipped"], ["collar", "cat_hat"])
            await inventory.cb_inv_sell_apply(_make_callback("inv_sell_collar", uid), fresh_fsm, self.balance, session)

            # 7. Community + Feedback + Promo
            await community.cb_community(_make_callback("screen_community", uid), fresh_fsm, self.balance, session)
            await community.cb_community_feedback(_make_callback("community_feedback", uid), fresh_fsm, self.balance, session)
            await community.msg_feedback_text(_make_message("Отличная игра!", uid), fresh_fsm, self.balance, session, mock_bot)
            self.assertIsNone(await fresh_fsm.get_state())

            # 8. Admin panel (7th button for 720293880) + Promos + Monthly Wipe
            admin_id = 720293880
            fsm_adm = _make_fsm(MemoryStorage(), admin_id)
            await start.cmd_start(_make_message("/start", admin_id), fsm_adm, self.balance, session)
            await start.cb_nick_random(_make_callback("nick_random", admin_id), fsm_adm, self.balance, session)
            await start.cb_club(_make_callback("club_fishermen", admin_id), fsm_adm, self.balance, session)
            await start.cb_starter(_make_callback("starter_shustrick", admin_id), fsm_adm, self.balance, session)

            m_adm = _make_message("/admin", admin_id)
            await admin.cmd_admin(m_adm, fsm_adm, self.balance, session)
            self.assertIn("АДМИН-ПАНЕЛЬ", m_adm.answer.call_args[0][0])

            # 8b. Interactive promo builder (keys + cat companion + fish) & redemption
            await admin.cb_admin_promo_create(_make_callback("admin_promo_create", admin_id), fsm_adm, self.balance, session)
            await admin.msg_admin_promo_create(_make_message("ARTEM", admin_id), fsm_adm, self.balance, session)
            self.assertIsNone(await fsm_adm.get_state())
            await admin.cb_admin_pb_set(_make_callback("admin_pb_set_fish:500", admin_id), fsm_adm, self.balance, session)
            await admin.cb_admin_pb_setkey(_make_callback("admin_pb_setkey_silver_key:2", admin_id), fsm_adm, self.balance, session)
            await admin.cb_admin_pb_catqty(_make_callback("admin_pb_catqty_3", admin_id), fsm_adm, self.balance, session)
            await admin.cb_admin_pb_setcat(_make_callback("admin_pb_setcat_vasya", admin_id), fsm_adm, self.balance, session)
            await admin.cb_admin_pb_save(_make_callback("admin_pb_save", admin_id), fsm_adm, self.balance, session)

            ok_p, promo_msg = await promo.redeem_promocode(session, uid, "ARTEM", fresh_fsm, self.balance)
            self.assertTrue(ok_p)
            self.assertIn("500", promo_msg)
            self.assertIn("Серебряный ключ", promo_msg)
            sd_after_promo = await load_player_state(session, uid, fresh_fsm, self.balance)
            self.assertGreaterEqual(sum(1 for it in sd_after_promo["inventory"] if it.get("item_id") == "silver_key"), 2)

            # 8c. Case key fish daily limit (3/day) vs catnip unlimited, inventory stacking & per-attacker boss CD
            case_item = next(i for i in self.balance["shop_items"] if i["id"] == "case_key")
            sd_after_promo["fish"] = 5000
            sd_after_promo["catnip"] = 200
            self.assertTrue(buy_shop_item(sd_after_promo, case_item, self.balance, qty=3)["ok"])
            self.assertFalse(buy_shop_item(sd_after_promo, case_item, self.balance, qty=1)["ok"])  # 4th fish purchase blocked
            self.assertTrue(buy_shop_item(sd_after_promo, case_item, self.balance, qty=2, currency="catnip_alt")["ok"])
            k_items = [create_key_item(self.balance, "case_key", idx_seed=i) for i in range(4)]
            stacked_txt = format_stacked_items(k_items)
            self.assertEqual(stacked_txt, "🗝️ Чёрный ключ (Ур.1) ×4")  # No double emoji

            # Per-attacker boss 5h cooldown check on fresh clan ("mechanics")
            await start.cmd_start(_make_message("/start", 77701), _make_fsm(MemoryStorage(), 77701), self.balance, session)
            await start.cb_nick_random(_make_callback("nick_random", 77701), _make_fsm(MemoryStorage(), 77701), self.balance, session)
            await start.cb_club(_make_callback("club_mechanics", 77701), _make_fsm(MemoryStorage(), 77701), self.balance, session)
            fsm_p1 = _make_fsm(MemoryStorage(), 77701)
            await start.cb_starter(_make_callback("starter_baron_murzzi", 77701), fsm_p1, self.balance, session)
            sd_p1 = await load_player_state(session, 77701, fsm_p1, self.balance)
            fsm_p2 = _make_fsm(MemoryStorage(), 77702)
            sd_p2 = create_initial_state()
            sd_p2.update({"club": sd_p1["club"], "starter_picked": True})
            sd_p2["owner_cat"] = create_companion(self.balance["starter_cats"][0], {"is_owner": True, "id": "o2"})
            ok_b1, _, _ = await attack_clan_boss(session, 77701, sd_p1, "mechanics", self.balance)
            self.assertTrue(ok_b1)
            ok_b1_cd, msg_cd, _ = await attack_clan_boss(session, 77701, sd_p1, "mechanics", self.balance)
            self.assertFalse(ok_b1_cd)
            self.assertIn("личный КД", msg_cd)
            ok_b2, _, _ = await attack_clan_boss(session, 77702, sd_p2, "mechanics", self.balance)
            self.assertTrue(ok_b2)  # Different player in same clan has NO cooldown!

            # Catnip 0..2x multiplier & key drops
            mults = {inventory.roll_case_catnip_multiplier(10) for _ in range(50)}
            self.assertTrue(all(0.0 <= m <= 2.0 for m in mults))
            self.assertIn(roll_location_key_id(), (None, "case_key", "silver_key", "gold_key"))
            self.assertIn(roll_boss_key_id(), (None, "case_key", "silver_key", "gold_key"))

            # Monthly wipe preserves catnip & sphinx_oracle, resets fish/level/ordinary cats/Вожаки
            sd_before_wipe = await load_player_state(session, uid, fresh_fsm, self.balance)
            sd_before_wipe["catnip"] = 777
            sd_before_wipe["fish"] = 9999
            sd_before_wipe["player_level"] = 9
            sd_before_wipe["npc_hired"] = [{"id": "n1", "name": "Громила"}]
            await save_player_state(session, uid, fresh_fsm, sd_before_wipe)

            wiped_cnt = await run_monthly_wipe(session, self.balance)
            self.assertGreaterEqual(wiped_cnt, 1)
            await fresh_fsm.update_data(state_data=None)
            sd_wiped = await load_player_state(session, uid, fresh_fsm, self.balance)
            self.assertEqual(sd_wiped["catnip"], 777)
            self.assertEqual(sd_wiped["fish"], 200)
            self.assertEqual(sd_wiped["player_level"], 1)
            self.assertEqual(sd_wiped["npc_hired"], [])
            # Only indestructible/premium (sphinx_oracle) kept among companions
            self.assertTrue(all(c.get("premium") or c.get("indestructible") for c in sd_wiped["companions"]))

            # 9. Batch notification worker smoke test
            sent = await send_batched_messages(mock_bot, [(uid, "Test 1"), (admin_id, "Test 2")])
            self.assertEqual(sent, 2)

            # 10. Fallback
            m_unk = _make_message("неизвестный текст", uid)
            await fallback.fallback_unknown_message(m_unk)
            self.assertIn("Такой команды не существует", m_unk.answer.call_args[0][0])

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
        leopold_tpl = next(c for c in self.balance["companions"] if c["id"] == "leopold")
        sd["companions"].append(create_companion(leopold_tpl, {"count": 2}))
        # Base 24 + 2 * 8 (Leopold) = 40/h -> +80 fish in 2h
        self.assertEqual(calc_passive_fish_per_hour(sd, self.balance), 40.0)
        sync_state(sd, 1_000_000 + 2 * 3600 * 1000, self.balance)
        self.assertEqual(sd["fish"], 180)


if __name__ == "__main__":
    unittest.main()
