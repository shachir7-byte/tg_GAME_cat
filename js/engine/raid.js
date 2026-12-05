/**
 * raid.js — вылазки: генерация комнат, формула вайпа, лут, бой, опыт.
 * DOM-free.
 */

import { getEffectiveStats } from './timers.js';

const ROOM_TYPES = ['battle', 'stash', 'trap', 'event', 'altar', 'miniboss'];

const EVENTS = [
  { id: 'cat_in_trash', name: 'Кот в мусорке', desc: 'Вы нашли голодного котёнка в мусорке. покормить?' },
  { id: 'catnip_smell', name: 'Запах мяты', desc: 'Сюда тянет запахом кошачьей мяты.' },
  { id: 'ghost', name: 'Призрак', desc: 'На крыше зашевелился призрачный кот.' }
];

/** Случайное целое в диапазоне [min, max] */
function randInt(min, max) {
  return Math.floor(Math.random() * (max - min + 1)) + min;
}

/** Случайный элемент массива */
function choice(arr) {
  return arr[randInt(0, arr.length - 1)];
}

/** Сгенерировать комнаты вылазки (2-4 комнаты) */
export function generateRooms(location, teamPower, state) {
  const count = randInt(2, 4);
  const rooms = [];
  const used = new Set();

  // всегда первая комната — бой (обучение)
  rooms.push({ type: 'battle', name: 'Вход', enemy_hp: Math.floor(teamPower * 1.5) });
  used.add('battle');

  for (let i = 1; i < count; i++) {
    let type;
    do {
      type = choice(ROOM_TYPES);
    } while (used.has(type) && used.size < ROOM_TYPES.length);
    used.add(type);

    let room = { type, name: roomTypeName(type) };

    if (type === 'battle') {
      room.enemy_hp = Math.floor(teamPower * randInt(15, 60) / 10);
      room.enemy_name = 'Дикий кот';
    } else if (type === 'miniboss') {
      room.enemy_hp = Math.floor(teamPower * randInt(30, 90) / 10);
      room.enemy_name = 'Мини-босс';
    } else if (type === 'event') {
      const ev = choice(EVENTS);
      room.event_id = ev.id;
      room.event_name = ev.name;
      room.event_desc = ev.desc;
    }

    rooms.push(room);
  }

  return rooms;
}

function roomTypeName(type) {
  const names = {
    battle: 'Бой',
    stash: 'Тайник',
    trap: 'Ловушка',
    event: 'Событие',
    altar: 'Алтарь',
    miniboss: 'Мини-босс'
  };
  return names[type] || type;
}

/** Формула вайпа (только danger >= 3) */
export function calcWipeChance(danger, teamLuck, teamInstinct, foodWipeReduce = 0) {
  if (danger < 3) return 0;
  let chance = balanceWipeBase(danger) -
    (teamLuck * 0.004) -
    (teamInstinct * 0.003) -
    foodWipeReduce;
  if (chance < 0.02) chance = 0.02;
  if (chance > 0.95) chance = 0.95;
  return chance;
}

function balanceWipeBase(danger) {
  return danger * 0.08;
}

/** Провести вылазку. Возвращает результат с лутом, вайпом, опытом. */
export function runRaid(state, location, team, balance) {
  const now = Date.now();
  syncState(state, now, balance);

  // проверки
  if (state.energy < location.energy_cost) {
    return { ok: false, error: 'Недостаточно ⚡ энергии' };
  }
  if (state.player_level < location.min_level) {
    return { ok: false, error: 'Нужен уровень ' + location.min_level };
  }

  // трата энергии
  state.energy -= location.energy_cost;

  // сила отряда
  const teamPower = calcTeamPower(team, state, balance);
  const rooms = generateRooms(location, teamPower, state);

  const log = [];
  let wiped = false;
  let wipeReason = '';
  let fishGained = 0;
  let xpGained = 0;
  const loot = [];
  const lostCompanions = [];
  const usedNineLives = state.inventory.findIndex(it => it.item_id === 'nine_lives_charm') !== -1;

  // дождь с хвостами множитель
  const rain = state.global_event && state.global_event.id === 'rain_with_tails';
  const fishMult = rain ? balance.global_event.fish_multiplier : 1;

  // шанс вайпа
  const teamLuck = team.reduce((s, c) => s + c.stats.lck, 0);
  const teamInstinct = team.reduce((s, c) => s + c.stats.ins, 0);
  const foodReduce = hasDorado(state) ? balance.foods.find(f => f.id === 'dorado').wipe_reduce : 0;
  const wipeChance = calcWipeChance(location.danger, teamLuck, teamInstinct, foodReduce);

  // проходим комнаты
  for (const room of rooms) {
    if (wiped) break;

    if (room.type === 'battle' || room.type === 'miniboss') {
      // бой: шанс поражения зависит от силы
      const winRoll = Math.random();
      const winChance = 0.5 + (teamPower / (teamPower + room.enemy_hp)) * 0.5;
      if (winRoll > winChance) {
        // поражение в комнате
        if (location.wipe || location.danger >= 3) {
          wiped = true;
          wipeReason = 'Поражение в бою: ' + room.enemy_name;
          break;
        } else {
          // не critique_location — ранение случайного кота
          const victim = choice(team);
          victim.hp = Math.floor(victim.hp * 0.5);
          victim.wounded = true;
          victim.wound_ends_at = now + randInt(3, 12) * 60 * 60 * 1000;
          log.push(victim.name + ' ранён');
          continue;
        }
      }
      xpGained += randInt(10, 25);
      log.push('Победа над ' + room.enemy_name);
    }

    if (room.type === 'stash') {
      const f = randInt(location.fish_min, location.fish_max);
      fishGained += f;
      log.push('Тайник: +' + f + ' 🐟');
    }

    if (room.type === 'trap') {
      const f = randInt(20, 60);
      fishGained += f;
      // ловушка может ранить
      if (Math.random() < 0.3) {
        const victim = choice(team);
        victim.wounded = true;
        victim.wound_ends_at = now + randInt(3, 8) * 60 * 60 * 1000;
        log.push('Ловушка: ' + victim.name + ' ранён');
      }
      log.push('Ловушка обойдена: +' + f + ' 🐟');
    }

    if (room.type === 'event') {
      const ev = EVENTS.find(e => e.id === room.event_id);
      log.push('Событие: ' + ev.name);
      // случайный исход события
      if (Math.random() < 0.5) {
        fishGained += randInt(30, 80);
        log.push('Событие удачно: +🐟');
      } else {
        log.push('Событие: ничего не найдено');
      }
    }

    if (room.type === 'altar') {
      // шанс на артефакт
      if (Math.random() < 0.15) {
        const art = choice(balance.artifacts.filter(a => a.type === 'artefact'));
        loot.push({ item_id: art.id, name: art.name, image: art.image, type: 'artefact' });
        log.push('Артефакт найден: ' + art.name);
      }
    }

    if (room.type === 'miniboss') {
      // босс даёт находку
      const find = choice(balance.artifacts.filter(a => a.type === 'find'));
      loot.push({ item_id: find.id, name: find.name, image: find.image, type: 'find' });
      log.push('Находка от босса: ' + find.name);
    }

    // усталость за комнату
    team.forEach(c => { c.fatigue = Math.min(100, c.fatigue + 5); });
  }

  // если не вайп — начисление добычи
  if (!wiped) {
    const baseFish = randInt(location.fish_min, location.fish_max);
    fishGained += Math.floor(baseFish * fishMult);
    state.fish += fishGained;
    xpGained += randInt(20, 40);
    state.player_xp += xpGained;

    // лут добавляем в инвентарь
    loot.forEach(l => state.inventory.push({
      id: l.item_id + '_' + Date.now(),
      item_id: l.item_id,
      name: l.name,
      image: l.image,
      type: l.type,
      amount: 1
    }));

    // уровень игрока
    while (state.player_xp >= balance.game.leveling.xp_per_level * state.player_level) {
      state.player_xp -= balance.game.leveling.xp_per_level * state.player_level;
      state.player_level++;
    }

    // скрап
    state.scrap += randInt(2, 8);

    totalRaid(state);
  } else {
    // ВАЙП
    handleWipe(state, team, loot, fishGained, location, balance, usedNineLives);
  }

  state.last_updated = now;

  return {
    ok: true,
    wiped,
    wipeReason,
    fishGained,
    xpGained,
    loot,
    lostCompanions,
    log,
    location,
    rooms,
    usedNineLives
  };
}

function calcTeamPower(team, state, balance) {
  let power = 0;
  team.forEach(cat => {
    const s = getEffectiveStats(cat, balance);
    power += s.str + s.agi + s.end + s.lck + s.ins;
  });
  // бонус клуба бандиты (+сила)
  if (state.club && state.club.bonus_type === 'str') {
    power *= (1 + state.club.bonus_value / 100);
  }
  // НПС бонус силы
  if (state.npc_hired) {
    state.npc_hired.forEach(n => {
      if (!n.on_leave) power += n.bonus_str;
    });
  }
  return power;
}

function hasDorado(state) {
  // dorado даёт -5% шанс вайпа на 1 вылазку и расходуется
  const idx = state.inventory.findIndex(it => it.item_id === 'dorado');
  if (idx !== -1) {
    state.inventory.splice(idx, 1);
    return true;
  }
  return false;
}

function totalRaid(state) {
  state.total_raids = (state.total_raids || 0) + 1;
}

/** Обработка вайпа */
function handleWipe(state, team, loot, fishGained, location, balance, usedNineLives) {
  state.wipe_count = (state.wipe_count || 0) + 1;

  // оберег девятой жизни shields from wipe (1 raid)
  if (usedNineLives) {
    // щит сработал — не теряем ничего, но оберег тратится
    const idx = state.inventory.findIndex(it => it.item_id === 'nine_lives_charm');
    if (idx !== -1) state.inventory.splice(idx, 1);
    // считаем как не вайп для compañонов, но лут теряется частично?
    // ТЗ: полный щит от вайпа на 1 вылазку
    return;
  }

  // теряется лут вылазки и XP
  fishGained = 0;
  // XP вылазки не начисляется (уже не добавили)

  // не-премиум компаньоны теряются
  const survivors = [];
  team.forEach(cat => {
    if (cat.is_owner) {
      // Хозяин выживает всегда
      survivors.push(cat);
      // шрамы Хозяина
      cat.injuries = Math.min(3, (cat.injuries || 0) + 1);
    } else if (cat.premium) {
      // премиум не пропадает, но дебафф -50% на 24ч, уносит 30% лута
      cat.premium_debuff_ends_at = Date.now() + balance.premium.debuff_hours * 60 * 60 * 1000;
      survivors.push(cat);
    } else {
      cat.alive = false;
      // 컴паньон теряется
    }
  });

  // обновляем компаньонов
  state.companions = (state.companions || []).filter(c => survivors.some(s => s.id === c.id));
  if (state.owner_cat) {
    const oc = survivors.find(s => s.id === state.owner_cat.id);
    state.owner_cat = oc || state.owner_cat;
  }

  // компенсация 20% в мяте
  const compensation = Math.floor(fishGained * 0.01 * balance.game.wipe_compensation_percent);
  state.catnip += compensation;

  // Хозяин получает шрамы уже учтён выше
}

export default {
  generateRooms,
  calcWipeChance,
  runRaid
};
