/**
 * renderer.js — рендер экранов, сообщений и клавиатур (UI-слой).
 * Все тексты и контент берутся из balance.json. DOM-only.
 */

import { createKeyboard, renderKeyboard, simpleKeyboard } from './keyboard.js';

const MAX_TEXT_LEN = 600;

/** Экранирование HTML */
function esc(t) {
  return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

/** Выделить жирным числа вида **число** и эмоджи-ресурсы */
function formatText(text) {
  // **жирный**
  let out = text.replace(/\*\*(.+?)\*\*/g, '<span class="bold">$1</span>');
  // ресурсы жирным
  out = out.replace(/(\d+)\s*([🐟🌿✂️🧶⚡])/g, '<span class="bold">$1 $2</span>');
  return out;
}

/** Прогресс-бар HTML */
function progressBar(pct, colorClass = '', label = '', valueText = '') {
  const pctClamped = Math.max(0, Math.min(100, pct));
  return `
    <div class="progress-wrap">
      <div class="progress-label">${esc(label)} <span style="float:right">${esc(valueText)}</span></div>
      <div class="progress-bar"><div class="progress-fill ${colorClass}" style="width:${pctClamped}%"></div></div>
    </div>
  `;
}

export class Renderer {
  constructor(app) {
    this.app = app;
    this.messageEl = null;
    this.keyboardEl = null;
    this.inputEl = null;
    this.resourcesEl = null;
    this.eventBadgeEl = null;

    // состояние ввода (ник / пасхалка)
    this.inputMode = null; // 'nick' | 'easter' | null
    this.inputCallback = null;
  }

  /* ---------- 초기зация DOM ---------- */
  mount(refs) {
    this.messageEl = refs.message;
    this.keyboardEl = refs.keyboard;
    this.inputEl = refs.input;
    this.resourcesEl = refs.resources;
    this.eventBadgeEl = refs.eventBadge;
    this.setupInput();
  }

  setupInput() {
    if (!this.inputEl) return;
    this.inputEl.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        this.handleInputSubmit();
      }
    });
  }

  handleInputSubmit() {
    const val = this.inputEl.value.trim();
    this.inputEl.value = '';
    if (!this.inputMode) return;
    const mode = this.inputMode;
    this.inputCallback = null;
    this.inputMode = null;
    this.app.handleInput(mode, val);
  }

  /* ---------- ресурсная шапка ---------- */
  renderHeader(state, balance) {
    const ev = state.global_event;
    const res = [
      { emoji: '🐟', key: 'fish' },
      { emoji: '🌿', key: 'catnip' },
      { emoji: '✂️', key: 'whiskers' },
      { emoji: '🧶', key: 'scrap' },
      { emoji: '⚡', key: 'energy' }
    ];

    let html = '';
    res.forEach(r => {
      const val = Math.floor(state[r.key] * 100) / 100;
      html += `<div class="res-item">${r.emoji} <span class="val">${val}</span></div>`;
    });
    html += `<div class="res-item">⭐ <span class="val">Lvl ${state.player_level}</span></div>`;

    this.resourcesEl.innerHTML = html;

    // ивент-бейдж
    if (ev && this.eventBadgeEl) {
      this.eventBadgeEl.textContent = '🐾 ' + balance.global_event.name + ' активен';
      this.eventBadgeEl.style.display = 'inline-block';
    } else if (this.eventBadgeEl) {
      this.eventBadgeEl.style.display = 'none';
    }
  }

  /* ---------- базовое сообщение ---------- */
  showMessage(text, opts = {}) {
    // обрезаем до 600 символов
    let t = String(text);
    if (t.length > MAX_TEXT_LEN) t = t.slice(0, MAX_TEXT_LEN) + '…';
    this.messageEl.innerHTML = '<div class="message bot">' + formatText(t) + '</div>';
  }

  showSystem(text) {
    let t = String(text);
    if (t.length > MAX_TEXT_LEN) t = t.slice(0, MAX_TEXT_LEN) + '…';
    this.messageEl.innerHTML = '<div class="message system">' + esc(t) + '</div>';
  }

  appendMessage(text) {
    const div = document.createElement('div');
    div.className = 'message bot';
    div.innerHTML = formatText(String(text));
    this.messageEl.appendChild(div);
  }

  showKeyboard(buttons, onClick, options = {}) {
    const rows = createKeyboard(buttons, {
      cols: options.cols || 1,
      showNav: options.showNav !== false,
      onBack: options.onBack,
      onHome: options.onHome
    });
    renderKeyboard(this.keyboardEl, rows, onClick);
  }

  /* ---------- экран: приветствие / ник ---------- */
  screenIntro(balance) {
    this.showMessage(`Добро пожаловать в <b>КОТОГРАД</b> 🐱\n\nУютный город, которым управляют коты. Представьтесь, пожалуйста:`, { title: true });
    this.showInput('nick', 'Введите никнейм', (nick) => this.app.onNickname(nick));
    this.showKeyboard([
      { text: '🎲 Случайный', action: 'nick_random', style: '' },
      { text: '🏠 Меню', action: 'menu', style: 'secondary' }
    ], (a) => this.app.handleAction(a), { showNav: false });
  }

  showInput(mode, placeholder, callback) {
    this.inputMode = mode;
    this.inputCallback = callback;
    this.inputEl.placeholder = placeholder;
    this.inputEl.disabled = false;
    this.inputEl.focus();
  }

  hideInput() {
    this.inputMode = null;
    this.inputCallback = null;
    this.inputEl.disabled = true;
    this.inputEl.value = '';
    this.inputEl.placeholder = '';
  }

  /* ---------- экран: выбор клуба ---------- */
  screenClubs(state, balance) {
    this.showMessage(`Выберите клуб для своего кота:\n\nКаждый клуб даёт свой бонус:`);
    const buttons = balance.clubs.map(c => ({
      text: `${c.name} — ${c.desc}`,
      action: 'club_pick',
      data: c.id
    }));
    // ≤6 кнопок — 클럽ов 5, ок
    this.showKeyboard(buttons, (a, d) => this.app.handleAction(a, d));
  }

  /* ---------- экран: выбор стартового кота ---------- */
  screenStarterCats(state, balance) {
    this.showMessage(`Выберите одного из трёх стартовых котов:\n\n${balance.starter_cats.map(c => `${c.image} <b>${c.name}</b> — ${c.bonus}`.replace(/\*\*/g,'')).join('\n')}`);
    // показываем карточки через keyboard-like кнопки
    const buttons = balance.starter_cats.map(c => ({
      text: `${c.image} ${c.name}`,
      action: 'starter_pick',
      data: c.id
    }));
    // пасхальная кнопка (серая, неактивная)
    buttons.push({ text: '🔥 Я в ударе', action: 'easter_btn', data: '', disabled: true, style: 'secondary' });
    this.showKeyboard(buttons, (a, d) => this.app.handleAction(a, d), { cols: 1 });

    // включаем 숨тый ввод для пасхалки "4"
    this.showInput('easter', 'Введите цифру...', (val) => this.app.handleEasterInput(val));
  }

  /* ---------- главный экран / меню ---------- */
  screenMain(state, balance) {
    const owner = state.owner_cat;
    const ownerLine = owner
      ? `${owner.image} <b>${owner.name}</b> (Lvl ${owner.level}) HP ${Math.floor(owner.hp)}/${owner.max_hp}`
      : 'Хозяин ещё не выбран';

    let text = `Главный вызов в Котоgrad!\n\n${ownerLine}\n\nРесурсы: 🐟 ${Math.floor(state.fish)} | 🌿 ${Math.floor(state.catnip)} | ⚡ ${Math.floor(state.energy)}/${state.energy_cap}`;

    // индикатор вылазки / ивента
    if (state.global_event) {
      text += `\n\n🐾 Активный ивент: ${balance.global_event.name}`;
    }

    this.showMessage(text);

    const buttons = [
      { text: '📍 Локации и вылазки', action: 'screen_locations' },
      { text: '🐱 Мои коты', action: 'screen_companions' },
      { text: '🛒 Лавка NPC', action: 'screen_shop' },
      { text: '👥 НПС-коты', action: 'screen_npc' },
      { text: '🎒 Инвентарь', action: 'screen_inventory' },
      { text: '⚙️ Профиль', action: 'screen_profile' }
    ];
    this.showKeyboard(buttons, (a) => this.app.handleAction(a), { cols: 2 });
  }

  /* ---------- экран: локации ---------- */
  screenLocations(state, balance) {
    const avail = balance.locations.filter(l => state.player_level >= l.min_level);
    const locked = balance.locations.filter(l => state.player_level < l.min_level);

    let text = `Выберите локацию для вылазки (⚡ тратится энергия):\n\n`;
    avail.forEach(l => {
      const danger = '⚠️'.repeat(l.danger);
      const wipeTag = l.wipe ? ' (вайп)' : '';
      text += `${l.name} — ур.${l.min_level} ${danger} ⚡${l.energy_cost} ⏱${l.time_min}мин${wipeTag}\n`;
    });
    if (locked.length) {
      text += `\nЗаблокировано: ${locked.map(l => `${l.name} (ур.${l.min_level})`).join(', ')}`;
    }

    this.showMessage(text);

    const buttons = avail.map(l => ({
      text: `${l.name} (⚡${l.energy_cost})`,
      action: 'raid_confirm',
      data: l.id
    }));
    buttons.push({ text: '◀️ Назад', action: 'menu', style: 'secondary' });
    this.showKeyboard(buttons, (a, d) => this.app.handleAction(a, d));
  }

  /* ---------- экран: подтверждение вылазки ---------- */
  screenRaidConfirm(state, balance, locationId) {
    const loc = balance.locations.find(l => l.id === locationId);
    if (!loc) return this.screenMain(state, balance);

    const owner = state.owner_cat;
    const comps = (state.companions || []).filter(c => c.alive);
    const team = [owner, ...comps].filter(Boolean);
    const teamPower = this.app.engine.calcTeamPower ? this.app.engine.calcTeamPower(team, state, balance) : 0;

    let text = `Вылазка: ${loc.name}\nОпасность: ${'⚠️'.repeat(loc.danger)} ${loc.wipe ? '⚠️ ВАЙП' : ''}\n⏱ ${loc.time_min} мин | ⚡ ${loc.energy_cost}\nОжидаемая добыча: ${loc.fish_min}–${loc.fish_max} 🐟\n\nКоманда: ${team.map(c => c.name).join(', ')}\nСила отряда: ${Math.floor(teamPower)}`;

    if (state.energy < loc.energy_cost) {
      text += '\n\n❌ Недостаточно энергии!';
    }

    this.showMessage(text);

    const buttons = [];
    if (state.energy >= loc.energy_cost) {
      buttons.push({ text: '▶️ Начать вылазку', action: 'raid_start', data: loc.id });
    }
    buttons.push({ text: '◀️ Назад', action: 'screen_locations', style: 'secondary' });
    this.showKeyboard(buttons, (a, d) => this.app.handleAction(a, d));
  }

  /* ---------- экран: процесс вылазки (комнаты) ---------- */
  screenRaidProcess(state, balance, raidResult) {
    if (!raidResult.ok) {
      this.showMessage(raidResult.error);
      this.showKeyboard([{ text: '◀️ Назад', action: 'menu', style: 'secondary' }], (a) => this.app.handleAction(a));
      return;
    }

    const loc = raidResult.location;
    let text = `🐾 Вылазка в ${loc.name} началась!\n\n`;
    raidResult.rooms.forEach((room, i) => {
      const icon = room.type === 'battle' ? '⚔️' : room.type === 'stash' ? '📦' : room.type === 'trap' ? '💣' : room.type === 'event' ? '❓' : room.type === 'altar' ? '🕯️' : '👹';
      text += `${i + 1}. ${icon} ${room.name}\n`;
      if (room.event_name) text += `   ${room.event_name}\n`;
    });

    this.showMessage(text);

    // симуляция по комнатам с задержкой, затем результат
    this.showKeyboard([
      { text: '⏩ Продолжить', action: 'raid_continue', data: raidResult.location.id }
    ], (a) => this.app.handleAction(a, raidResult.location.id), { showNav: false });
  }

  /* ---------- экран: результат вылазки ---------- */
  screenRaidResult(state, balance, result) {
    let text = '';
    if (result.wiped) {
      text = `☠️ ВАЙП!\n${result.wipeReason}\n\nХозяин выжил${result.usedNineLives ? ' (оберег девятой жизни сработал)' : ''}.\nЛут и XP потеряны.\nКомпенсация: ${balance.game.wipe_compensation_percent}% в 🌿`;
      if (result.lostCompanions.length) {
        text += `\nПотеряны компаньоны: ${result.lostCompanions.map(c => c.name).join(', ')}`;
      }
    } else {
      text = `✅ Вылазка завершена!\n${result.log.join('\n')}\n\n🐟 Получено: ${result.fishGained}\n⭐ XP: ${result.xpGained}\n\nЛут: ${result.loot.length ? result.loot.map(l => l.image + ' ' + l.name).join(', ') : 'пусто'}`;
    }

    this.showMessage(text);

    const buttons = [
      { text: '◀️ Назад', action: 'screen_locations', style: 'secondary' },
      { text: '🏠 Меню', action: 'menu', style: 'secondary' }
    ];
    this.showKeyboard(buttons, (a) => this.app.handleAction(a));
  }

  /* ---------- экран: компаньоны ---------- */
  screenCompanions(state, balance) {
    const owner = state.owner_cat;
    const comps = (state.companions || []).filter(c => c.alive);

    let text = `Ваши коты:\n\n`;
    if (owner) {
      text += `${owner.image} <b>${owner.name}</b> — Хозяин (неумирающий)\n   HP ${Math.floor(owner.hp)}/${owner.max_hp} | Усталость ${Math.floor(owner.fatigue)}%\n`;
    }
    comps.forEach(c => {
      const status = c.wounded ? ' РАНЕН' : c.fatigue >= 80 ? ' УСТАЛ' : '';
      text += `${c.image} <b>${c.name}</b> [${c.rarity}] Lvl ${c.level}${status}\n   HP ${Math.floor(c.hp)}/${c.max_hp} | Усталость ${Math.floor(c.fatigue)}%\n`;
    });

    this.showMessage(text);

    const buttons = [
      { text: '🛒 Нанять компаньона', action: 'screen_buy_companion' },
      { text: '🩹 Лечить котов', action: 'screen_heal' },
      { text: '🎒 Экипировка', action: 'screen_gear' },
      { text: '◀️ Назад', action: 'menu', style: 'secondary' }
    ];
    this.showKeyboard(buttons, (a) => this.app.handleAction(a));
  }

  /* ---------- экран: покупка компаньона ---------- */
  screenBuyCompanion(state, balance) {
    const available = balance.companions.filter(c => {
      const exists = (state.companions || []).some(x => x.template_id === c.id);
      const ownerId = state.owner_cat ? state.owner_cat.template_id : null;
      return !exists && c.id !== ownerId && state.fish >= c.cost_fish;
    });

    if (available.length === 0) {
      this.showMessage('Нет доступных котов для найма или недостаточно 🐟.');
      this.showKeyboard([{ text: '◀️ Назад', action: 'screen_companions', style: 'secondary' }], (a) => this.app.handleAction(a));
      return;
    }

    this.showMessage(`Выберите кота для найма:\n\n${available.map(c => `${c.image} <b>${c.name}</b> [${c.rarity}] — ${c.cost_fish} 🐟`).join('\n')}`);

    const buttons = available.map(c => ({
      text: `${c.image} ${c.name} (${c.cost_fish} 🐟)`,
      action: 'buy_companion',
      data: c.id
    }));
    buttons.push({ text: '◀️ Назад', action: 'screen_companions', style: 'secondary' });
    this.showKeyboard(buttons, (a, d) => this.app.handleAction(a, d));
  }

  /* ---------- экран: лечение ---------- */
  screenHeal(state, balance) {
    const wounded = [...((state.companions || [])), state.owner_cat].filter(c => c && (c.wounded || c.hp < c.max_hp));
    if (wounded.length === 0) {
      this.showMessage('Все коты здоровы!');
      this.showKeyboard([{ text: '◀️ Назад', action: 'screen_companions', style: 'secondary' }], (a) => this.app.handleAction(a));
      return;
    }

    this.showMessage(`Коты для лечения:\n\n${wounded.map(c => `${c.image} ${c.name} — HP ${Math.floor(c.hp)}/${c.max_hp}`).join('\n')}\n\nВыберите корм:`);

    const foods = balance.foods;
    const buttons = foods.map(f => {
      const canAfford = state.fish >= f.cost_fish && state.scrap >= f.cost_scrap;
      return {
        text: `${f.name} (${f.cost_fish} 🐟 / ${f.cost_scrap} 🧶) ×${f.mult}`,
        action: 'heal_select_food',
        data: f.id,
        disabled: !canAfford
      };
    });
    buttons.push({ text: '◀️ Назад', action: 'screen_companions', style: 'secondary' });
    this.showKeyboard(buttons, (a, d) => this.app.handleAction(a, d));
  }

  /* ---------- экран: выбор кота для лечения ---------- */
  screenHealTarget(state, balance, foodId) {
    const food = balance.foods.find(f => f.id === foodId);
    const wounded = [...((state.companions || [])), state.owner_cat].filter(c => c && c.hp < c.max_hp);

    this.showMessage(`Лечение ${food.name} (×${food.mult}). Выберите кота:`);

    const buttons = wounded.map(c => ({
      text: `${c.image} ${c.name} (HP ${Math.floor(c.hp)}/${c.max_hp})`,
      action: 'heal_apply',
      data: `${foodId}:${c.id}`
    }));
    buttons.push({ text: '◀️ Назад', action: 'screen_heal', style: 'secondary' });
    this.showKeyboard(buttons, (a, d) => this.app.handleAction(a, d));
  }

  /* ---------- экран: магазин ---------- */
  screenShop(state, balance, shopItems) {
    const inv = this.app.engine.getShopInventory ? this.app.engine.getShopInventory(state, balance, shopItems) : shopItems;

    let text = `Лавка NPC (ассортимент обновляется раз в 24 ч):\n\n`;
    inv.forEach(item => {
      const price = item.cost_fish !== undefined ? `${item.cost_fish} 🐟` : `${item.cost_catnip} 🌿`;
      text += `${item.name} — ${price}\n   ${item.desc}\n`;
    });

    this.showMessage(text);

    const buttons = inv.map(item => ({
      text: `Купить: ${item.name}`,
      action: 'shop_buy',
      data: item.id
    }));
    buttons.push({ text: '◀️ Назад', action: 'menu', style: 'secondary' });
    this.showKeyboard(buttons, (a, d) => this.app.handleAction(a, d));
  }

  /* ---------- экран: НПС ---------- */
  screenNPC(state, balance) {
    let text = `Нанятые НПС:\n\n`;
    if (state.npc_hired && state.npc_hired.length) {
      state.npc_hired.forEach(n => {
        const status = n.on_leave ? ' (отгул, долг ' + n.debt + ' 🐟)' : '';
        text += `${n.image} <b>${n.name}</b> — зарплата ${n.salary_per_day} 🐟/день${status}\n`;
      });
    } else {
      text += 'Никто не нанят.';
    }

    const cap = this.app.engine.calcNPCCapacity ? this.app.engine.calcNPCCapacity(state, balance) : 3;
    const cur = (state.npc_hired || []).filter(n => !n.on_leave).length;
    text += `\nСлоты: ${cur}/${cap}`;

    this.showMessage(text);

    const buttons = [
      { text: '👷 Нанять НПС', action: 'screen_hire_npc' },
      { text: '◀️ Назад', action: 'menu', style: 'secondary' }
    ];
    this.showKeyboard(buttons, (a) => this.app.handleAction(a));
  }

  /* ---------- экран: найм НПС ---------- */
  screenHireNPC(state, balance) {
    const cap = this.app.engine.calcNPCCapacity ? this.app.engine.calcNPCCapacity(state, balance) : 3;
    const cur = (state.npc_hired || []).filter(n => !n.on_leave).length;
    if (cur >= cap) {
      this.showMessage(`Нет свободных слотов НПС (${cur}/${cap}).`);
      this.showKeyboard([{ text: '◀️ Назад', action: 'screen_npc', style: 'secondary' }], (a) => this.app.handleAction(a));
      return;
    }

    this.showMessage(`Нанять НПС:\n\n${balance.npc_types.map(n => `${n.image} <b>${n.name}</b> — найм ${n.hire_cost} 🐟, зарплата ${n.salary_per_day} 🐟/день`).join('\n')}`);

    const buttons = balance.npc_types.map(n => ({
      text: `${n.image} ${n.name} (${n.hire_cost} 🐟)`,
      action: 'hire_npc',
      data: n.id
    }));
    buttons.push({ text: '◀️ Назад', action: 'screen_npc', style: 'secondary' });
    this.showKeyboard(buttons, (a, d) => this.app.handleAction(a, d));
  }

  /* ---------- экран: инвентарь ---------- */
  screenInventory(state, balance) {
    const artefacts = state.inventory.filter(it => it.type === 'artefact');
    const finds = state.inventory.filter(it => it.type === 'find');

    let text = `Инвентарь:\n\n`;
    text += `Артефакты: ${artefacts.length ? artefacts.map(a => a.image + ' ' + a.name).join(', ') : '—'}\n`;
    text += `Находки: ${finds.length ? finds.map(f => f.image + ' ' + f.name).join(', ') : '—'}\n`;

    this.showMessage(text);

    this.showKeyboard([
      { text: '◀️ Назад', action: 'menu', style: 'secondary' }
    ], (a) => this.app.handleAction(a));
  }

  /* ---------- экран: профиль ---------- */
  screenProfile(state, balance) {
    const owner = state.owner_cat;
    let text = `Профиль:\n\n`;
    text += `Ник: ${state.nickname || '—'}\n`;
    text += `Клуб: ${state.club ? state.club.name : '—'}\n`;
    text += `Уровень игрока: ${state.player_level}\n`;
    text += `Опыт: ${state.player_xp} / ${balance.game.leveling.xp_per_level * state.player_level}\n`;
    if (owner) {
      text += `\nХозяин: ${owner.image} ${owner.name} (Шрамы: ${owner.injuries || 0})\n`;
    }
    text += `\nВылазок: ${state.total_raids || 0} | Вайпов: ${state.wipe_count || 0}`;

    this.showMessage(text);

    this.showKeyboard([
      { text: '◀️ Назад', action: 'menu', style: 'secondary' }
    ], (a) => this.app.handleAction(a));
  }

  /* ---------- экран: экипировка ---------- */
  screenGear(state, balance) {
    let text = `Экипировка (1 слот на кота):\n\n`;
    const gear = balance.gear;
    gear.forEach(g => {
      text += `${g.image} ${g.name} — ${g.cost_fish} 🐟`;
      const b = [];
      if (g.bonus_str) b.push(`+${g.bonus_str} СИЛ`);
      if (g.bonus_lck) b.push(`+${g.bonus_lck} УДЧ`);
      if (g.bonus_agi) b.push(`+${g.bonus_agi} ЛОВ`);
      if (g.bonus_end) b.push(`+${g.bonus_end} ВЫН`);
      if (g.bonus_ins) b.push(`+${g.bonus_ins} ИНТ`);
      if (b.length) text += ` (${b.join(', ')})`;
      text += `\n`;
    });

    this.showMessage(text);

    this.showKeyboard([
      { text: '◀️ Назад', action: 'screen_companions', style: 'secondary' }
    ], (a) => this.app.handleAction(a));
  }

  /* ---------- отладочная панель (заполняется отдельно) ---------- */
  renderDebug(state, balance) {
    // заполняется debugPanel.js
  }
}

export default Renderer;
