/**
 * state.js — чистая игровая логика состояния (DOM-free).
 * Отвечает за: инициализацию, загрузку/сохранение в localStorage,
 * создание игрока, котов, НПС, ресурсы.
 */

const STORAGE_KEY = 'kotograd_v1';

/** Создать начальное состояние игры (онбординг ещё не пройден) */
export function createInitialState() {
  return {
    version: 1,
    created_at: Date.now(),
    last_updated: Date.now(),

    // профиль
    nickname: null,
    club: null,
    player_level: 1,
    player_xp: 0,

    // ресурсы
    fish: 200,
    catnip: 50,
    whiskers: 50,
    scrap: 0,

    // энергия
    energy: 100,
    energy_cap: 100,

    // коты
    owner_cat: null,        // Хозяин (неумирающий)
    companions: [],         // спутники игрока
    npc_hired: [],          // нанятые НПС

    // магазин и ивенты
    shop_last_rotation: null,
    shop_inventory: [],

    // глобальный ивент
    global_event: null,     // { id, started_at, expires_at }

    // лавка / шмотки
    inventory: [],          // предметы игрока (artefacts, finds, gear)
    gear_equipped: {},      // companion_id -> { slot: gear_id }

    // флаги
    has_seen_intro: false,
    starter_picked: false,
    easter_used: false,

    // metadata
    wipe_count: 0,
    total_raids: 0
  };
}

/** Создать кота-компаньона из шаблона balance */
export function createCompanion(template, overrides = {}) {
  return {
    id: overrides.id || template.id + '_' + Date.now(),
    template_id: template.id,
    name: template.name,
    rarity: template.rarity,
    image: template.image,
    level: 1,
    xp: 0,
    hp: 100,
    max_hp: 100,
    fatigue: 0,
    wounded: false,
    wound_ends_at: null,
    injuries: 0, // шрамы Хозяина (только для owner)
    stats: { ...template.stats },
    bonus: template.bonus || '',
    quirk: template.quirk || null,
    salary_per_day: template.salary_per_day || 0,
    premium: !!template.premium,
    cost_fish: template.cost_fish || 0,
    cost_catnip: template.cost_catnip || 0,
    is_owner: !!template.is_owner,
    alive: true,
    ...overrides
  };
}

/** Создать НПС-кота */
export function createNPC(templateId, npcTemplate) {
  return {
    id: 'npc_' + templateId + '_' + Date.now(),
    template_id: templateId,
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
}

/** Загрузить состояние из localStorage, либо создать новое */
export function loadState() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return createInitialState();
    const parsed = JSON.parse(raw);
    // миграция версии можно добавить здесь
    return parsed;
  } catch (e) {
    console.error('Ошибка загрузки состояния:', e);
    return createInitialState();
  }
}

/** Сохранить состояние в localStorage */
export function saveState(state) {
  state.last_updated = Date.now();
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
  } catch (e) {
    console.error('Ошибка сохранения состояния:', e);
  }
}

/** Сбросить сохранение (вайп сохранения, но не игры) */
export function resetSave() {
  localStorage.removeItem(STORAGE_KEY);
}

/** Экспорт состояния (для отладки) */
export function exportState(state) {
  return JSON.stringify(state, null, 2);
}

/** Импорт состояния из JSON строки */
export function importState(json) {
  try {
    const parsed = JSON.parse(json);
    if (!parsed || typeof parsed !== 'object') throw new Error('Неверный формат');
    return parsed;
  } catch (e) {
    throw new Error('Неверный JSON состояния: ' + e.message);
  }
}

export default {
  createInitialState,
  createCompanion,
  createNPC,
  loadState,
  saveState,
  resetSave,
  exportState,
  importState
};
