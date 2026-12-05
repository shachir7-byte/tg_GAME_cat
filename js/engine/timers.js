/**
 * timers.js — ленивый пересчёт состояния по разнице now - last_updated.
 * Полностью независим от DOM.
 * Всё время в миллисекундах.
 */

const MIN = 60 * 1000;
const HOUR = 60 * MIN;

/** Синхронизировать состояние с текущим временем (ленивые таймеры) */
export function syncState(state, now = Date.now(), balance) {
  const last = state.last_updated || now;
  const diffMs = now - last;
  if (diffMs <= 0) return state;

  const diffMin = diffMs / MIN;
  const diffHour = diffMs / HOUR;

  // 1. Энергия: +1 ед/мин, кап = energy_cap
  const regenPerMin = balance.energy.regen_per_min;
  let energy = state.energy + diffMin * regenPerMin;
  const cap = state.energy_cap || balance.energy.cap;
  if (energy > cap) energy = cap;
  state.energy = Math.floor(energy * 100) / 100;

  // 2. Усталость: -10% в час
  let fatigue = state.companions ? state.companions.map(c => {
    let f = c.fatigue - diffHour * balance.fatigue.decline_per_hour_percent;
    if (f < 0) f = 0;
    return { id: c.id, fatigue: f };
  }) : [];

  if (state.owner_cat) {
    let f = state.owner_cat.fatigue - diffHour * balance.fatigue.decline_per_hour_percent;
    if (f < 0) f = 0;
    state.owner_cat.fatigue = Math.floor(f * 100) / 100;
  }

  fatigue.forEach(f => {
    const c = state.companions.find(x => x.id === f.id);
    if (c) c.fatigue = Math.floor(f.fatigue * 100) / 100;
  });

  // 3. Ранение: завершается по времени (3-12 ч)
  const healWound = (cat) => {
    if (cat.wounded && cat.wound_ends_at && now >= cat.wound_ends_at) {
      cat.wounded = false;
      cat.wound_ends_at = null;
      cat.hp = cat.max_hp;
    }
  };
  if (state.owner_cat) healWound(state.owner_cat);
  if (state.companions) {
    state.companions.forEach(healWound);
  }

  // 4. НПС отгул: завершается через 24 ч
  if (state.npc_hired) {
    state.npc_hired.forEach(npc => {
      if (npc.on_leave && npc.leave_ends_at && now >= npc.leave_ends_at) {
        npc.on_leave = false;
        npc.leave_ends_at = null;
      }
    });
  }

  // 5. Глобальный ивент: истёк?
  if (state.global_event && state.global_event.expires_at && now >= state.global_event.expires_at) {
    state.global_event = null;
  }

  // 6. Премиум-дебафф: истёк через 24 ч
  const debuffMs = balance.premium.debuff_hours * HOUR;
  [state.owner_cat, ...(state.companions || [])].forEach(cat => {
    if (cat && cat.premium_debuff_ends_at && now >= cat.premium_debuff_ends_at) {
      cat.premium_debuff_ends_at = null;
    }
  });

  state.last_updated = now;
  return state;
}

/** Получить эффективные статы кота с учётом усталости, ранения, премиум-дебаффа, шрамов и экипировки */
export function getEffectiveStats(cat, balance, playerLevelBonus = 0) {
  let str = cat.stats.str;
  let agi = cat.stats.agi;
  let end = cat.stats.end;
  let lck = cat.stats.lck;
  let ins = cat.stats.ins;

  // усталость >= 80% -> -20% статам
  if (cat.fatigue >= balance.fatigue.stats_penalty_threshold) {
    const mult = 1 - balance.fatigue.stats_penalty_percent / 100;
    str *= mult; agi *= mult; end *= mult; lck *= mult; ins *= mult;
  }

  // ранение -> -20% статам
  if (cat.wounded) {
    const mult = 1 - 0.20;
    str *= mult; agi *= mult; end *= mult; lck *= mult; ins *= mult;
  }

  // премиум дебафф -50% на 24 ч
  if (cat.premium_debuff_ends_at) {
    const mult = 1 - balance.premium.debuff_percent / 100;
    str *= mult; agi *= mult; end *= mult; lck *= mult; ins *= mult;
  }

  // шрамы Хозяина: каждый -1% к случайному стату (упрощённо ко всем)
  if (cat.injuries > 0) {
    const mult = 1 - (cat.injuries * 0.01);
    str *= mult; agi *= mult; end *= mult; lck *= mult; ins *= mult;
  }

  return { str, agi, end, lck, ins };
}

/** Рассчитать максимальную энергию с учётом бонусов НПС и клуба */
export function calcEnergyCap(state, balance) {
  let cap = balance.energy.cap;
  // инженер НПС
  if (state.npc_hired) {
    state.npc_hired.forEach(npc => {
      if (!npc.on_leave) cap += npc.bonus_energy_cap;
    });
  }
  // клуб механики
  if (state.club && state.club.bonus_type === 'energy_cap') {
    cap += state.club.bonus_value;
  }
  return cap;
}

/** Рассчитать реген энергии с учётом клуба муркеры */
export function calcEnergyRegen(state, balance) {
  let regen = balance.energy.regen_per_min;
  if (state.club && state.club.bonus_type === 'energy_regen') {
    regen += state.club.bonus_value;
  }
  return regen;
}

/** Макс слоты НПС: 3 на старте +1 за каждые 2 уровня */
export function calcNPCCapacity(state, balance) {
  const base = 3;
  const extra = Math.floor(state.player_level / 2) * balance.leveling.slots_per_2_levels;
  return base + extra;
}

export default {
  syncState,
  getEffectiveStats,
  calcEnergyCap,
  calcEnergyRegen,
  calcNPCCapacity,
  MIN,
  HOUR
};
