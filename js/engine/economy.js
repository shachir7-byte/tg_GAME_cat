/**
 * economy.js — экономика: зарплаты НПС, найм/увольнение, хилл, продажа лута,
 * ротация магазина. DOM-free.
 */

import { syncState, calcNPCCapacity } from './timers.js';

const DAY_MS = 24 * 60 * 60 * 1000;

/** Рассчитать дневной доход (базовый диапазон из balance) */
export function calcDailyIncome(state, balance) {
  const [min, max] = balance.game.daily_income_range;
  return min + Math.random() * (max - min);
}

/** Начислить зарплаты НПС (вызывать при входе в игру / смене дня).
 * Возвращает список НПС, которые ушли в отгул из-за нехватки рыбы.
 */
export function paySalaries(state, balance) {
  const now = Date.now();
  syncState(state, now, balance);

  const goneOnLeave = [];
  if (!state.npc_hired) return goneOnLeave;

  // зарплата пропорциональна времени с последней выплаты (упрощённо: полная дневная если прошёл день)
  // Для прототипа взимаем зарплату при каждом входе, если прошло >= 24ч с последней выплаты
  const lastPay = state._last_payday || state.created_at;
  const daysPassed = Math.floor((now - lastPay) / DAY_MS);
  if (daysPassed < 1) return goneOnLeave;

  state._last_payday = now;

  state.npc_hired.forEach(npc => {
    if (npc.on_leave) return; // уже в отгуле, долг копится
    const cost = npc.salary_per_day * daysPassed;
    if (state.fish >= cost) {
      state.fish -= cost;
      npc.debt = 0;
    } else {
      // нехватка -> отгул 24 ч, долг переносится
      npc.debt += cost;
      npc.on_leave = true;
      npc.leave_ends_at = now + DAY_MS;
      goneOnLeave.push(npc);
    }
  });

  return goneOnLeave;
}

/** Нанять НПС */
export function hireNPC(state, npcId, npcTemplate, balance) {
  const capacity = calcNPCCapacity(state, balance);
  const current = (state.npc_hired || []).filter(n => !n.on_leave).length;
  if (current >= capacity) return { ok: false, error: 'Нет свободных слотов НПС' };

  const cost = npcTemplate.hire_cost;
  if (state.fish < cost) return { ok: false, error: 'Недостаточно 🐟' };

  state.fish -= cost;
  const npc = {
    id: 'npc_' + npcId + '_' + Date.now(),
    template_id: npcId,
    name: npcTemplate.name,
    image: npcTemplate.image,
    hired_at: Date.now(),
    salary_per_day: npcTemplate.salary_per_day,
    bonus_str: npcTemplate.bonus_str || 0,
    bonus_loot_pct: npcTemplate.bonus_loot_pct || 0,
    bonus_energy_cap: npcTemplate.bonus_energy_cap || 0,
    bonus_sell_pct: npcTemplate.bonus_sell_pct || 0,
    secret_room_chance: npcTemplate.secret_room_chance || 0,
    temp_npc_chance: npcTemplate.temp_npc_chance || 0,
    on_leave: false,
    leave_ends_at: null,
    debt: 0
  };
  state.npc_hired.push(npc);
  return { ok: true, npc };
}

/** Увольнить НПС (только вручную с подтверждением) */
export function fireNPC(state, npcId) {
  const idx = (state.npc_hired || []).findIndex(n => n.id === npcId);
  if (idx === -1) return { ok: false, error: 'НПС не найден' };
  state.npc_hired.splice(idx, 1);
  return { ok: true };
}

/** Купить товар в магазине */
export function buyShopItem(state, item, balance) {
  if (item.cost_fish !== undefined && state.fish < item.cost_fish) {
    return { ok: false, error: 'Недостаточно 🐟' };
  }
  if (item.cost_catnip !== undefined && state.catnip < item.cost_catnip) {
    return { ok: false, error: 'Недостаточно 🌿' };
  }

  if (item.cost_fish !== undefined) state.fish -= item.cost_fish;
  if (item.cost_catnip !== undefined) state.catnip -= item.cost_catnip;

  // начисляем предмет
  for (let i = 0; i < item.amount; i++) {
    state.inventory.push({
      id: item.id + '_' + Date.now() + '_' + i,
      item_id: item.id,
      name: item.name,
      type: item.type,
      amount: 1
    });
  }

  return { ok: true };
}

/** Хилл кота: HP_restored = whiskers * 10 * food_mult * companion_bonus */
export function healCat(state, cat, food, whiskersSpent) {
  const mult = food.mult || 1.0;
  let companionBonus = 1.0;
  // бонус клуба fisherman? нет, это ресурсы. Оставим 1.0

  const hpRestored = Math.floor(whiskersSpent * 10 * mult * companionBonus);
  cat.hp = Math.min(cat.max_hp, cat.hp + hpRestored);
  cat.wounded = false;
  cat.wound_ends_at = null;
  state.whiskers = Math.max(0, state.whiskers - whiskersSpent);

  return { hpRestored, newHp: cat.hp };
}

/** Продвать лут (рыба только, мята не покупает рыбу — запрет конвертации) */
export function sellLoot(state, itemId, qty, pricePerUnit) {
  // pricePerUnit в 🐟. Мята напрямую не покупает рыбу — тут только рыба.
  const total = pricePerUnit * qty;
  state.fish += total;
  // удаляем из инвентаря qty штук
  let removed = 0;
  state.inventory = state.inventory.filter(it => {
    if (it.item_id === itemId && removed < qty) { removed++; return false; }
    return true;
  });
  return { ok: true, fish_gained: total };
}

/** Ротация ассортимента магазина раз в 24 часа */
export function rotateShopIfNeeded(state, balance, shopItems, now = Date.now()) {
  const last = state.shop_last_rotation || 0;
  if (now - last >= DAY_MS || state.shop_inventory.length === 0) {
    // берём случайную подборку shop_items
    const shuffled = [...shopItems].sort(() => Math.random() - 0.5);
    state.shop_inventory = shuffled.slice(0, 4);
    state.shop_last_rotation = now;
  }
  return state.shop_inventory;
}

/** Ежедневный ритм: проверка лимита зарплат <= 60% суточного дохода */
export function checkSalaryCap(state, balance) {
  if (!state.npc_hired) return true;
  const totalSalary = state.npc_hired.reduce((s, n) => s + n.salary_per_day, 0);
  const [min] = balance.game.daily_income_range;
  const dailyIncome = min; // консервативный расчёт
  const cap = dailyIncome * 0.60;
  return totalSalary <= cap;
}

export default {
  calcDailyIncome,
  paySalaries,
  hireNPC,
  fireNPC,
  buyShopItem,
  healCat,
  sellLoot,
  rotateShopIfNeeded,
  checkSalaryCap,
  DAY_MS
};
