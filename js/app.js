/**
 * app.js — главный контроллер приложения КОТОГРАД.
 * Связывает engine (логика) и UI (рендер). DOM + localStorage.
 */

import { loadState, saveState, createInitialState, resetSave as storageReset } from './engine/state.js';
import { syncState, calcTeamPower, calcNPCCapacity, getEffectiveStats } from './engine/timers.js';
import { paySalaries, hireNPC as econHire, fireNPC, buyShopItem, healCat, sellLoot, rotateShopIfNeeded, checkSalaryCap } from './engine/economy.js';
import { generateRooms, calcWipeChance, runRaid } from './engine/raid.js';
import { getShopInventory, buyItem as shopBuyItem } from './engine/shop.js';
import Renderer from './ui/renderer.js';
import DebugPanel from './ui/debugPanel.js';

export default class App {
  constructor() {
    this.balance = null;
    this.state = null;
    this.renderer = new Renderer(this);
    this.debug = new DebugPanel(this);

    // ссылки на engine для renderer (чтобы renderer мог вызывать расчёты)
    this.engine = { calcTeamPower, calcNPCCapacity, getShopInventory };

    this.refs = {};

    this.init();
  }

  async init() {
    // загрузка balance.json
    try {
      const res = await fetch('data/balance.json');
      this.balance = await res.json();
    } catch (e) {
      console.error('Не удалось загрузить balance.json', e);
      alert('Ошибка загрузки контента. Откройте через локальный HTTP-сервер.');
      return;
    }

    // DOM refs
    this.refs = {
      message: document.getElementById('tg-message'),
      keyboard: document.getElementById('tg-keyboard'),
      input: document.getElementById('tg-input'),
      resources: document.getElementById('tg-resources'),
      eventBadge: document.getElementById('tg-event-badge'),
      desktopHint: document.getElementById('desktop-hint')
    };

    this.renderer.mount(this.refs);
    this.debug.mount(document.body);

    // загрузить или создать состояние
    const saved = loadState();
    if (saved && saved.version) {
      this.state = saved;
    } else {
      this.state = createInitialState();
      saveState(this.state);
    }

    // синхронизация таймеров при запуске
    syncState(this.state, Date.now(), this.balance);

    // если нет ника — онбординг
    if (!this.state.nickname) {
      this.renderer.screenIntro(this.balance);
    } else {
      this.showMain();
    }

    this.debug.refresh();
  }

  /* ---------- шаг времени (отладка) ---------- */
  skipTime(ms) {
    const now = Date.now() + ms;
    syncState(this.state, now, this.balance);
    // зарплаты каждые 24ч — при пропуске времени начисятся при следующем действии
    saveState(this.state);
    this.showMain();
  }

  triggerRainEvent() {
    const now = Date.now();
    const durationMs = this.balance.global_event.duration_min * 60 * 1000;
    this.state.global_event = {
      id: this.balance.global_event.id,
      name: this.balance.global_event.name,
      started_at: now,
      expires_at: now + durationMs
    };
    saveState(this.state);
    this.showMain();
  }

  resetSave() {
    storageReset();
    this.state = createInitialState();
    saveState(this.state);
    syncState(this.state, Date.now(), this.balance);
    this.renderer.screenIntro(this.balance);
    this.debug.refresh();
  }

  getState() {
    return this.state;
  }

  /* ---------- сохранение после любого действия ---------- */
  commit() {
    syncState(this.state, Date.now(), this.balance);
    saveState(this.state);
    this.renderer.renderHeader(this.state, this.balance);
    this.debug.refresh();
  }

  /* ---------- показ главного экрана ---------- */
  showMain() {
    this.commit();
    this.renderer.screenMain(this.state, this.balance);
  }

  /* ---------- обработка нажатий клавиатуры ---------- */
  handleAction(action, data) {
    const b = this.balance;
    const s = this.state;

    switch (action) {
      case 'menu':
        this.showMain();
        break;

      case 'nick_random': {
        const names = ['Мурзик', 'Барсик', 'Вася', 'Кузя', 'Маркиз', 'Семён', 'Тимофей'];
        const nick = names[Math.floor(Math.random() * names.length)] + '_' + Math.floor(Math.random() * 99);
        this.onNickname(nick);
        break;
      }

      case 'club_pick': {
        const club = b.clubs.find(c => c.id === data);
        s.club = club;
        this.commit();
        this.renderer.screenStarterCats(s, b);
        break;
      }

      case 'starter_pick': {
        const tmpl = b.starter_cats.find(c => c.id === data);
        if (!tmpl) break;
        const owner = {
          ...tmpl,
          is_owner: true,
          id: 'owner_' + tmpl.id,
          level: 1,
          xp: 0,
          hp: 100,
          max_hp: 100,
          fatigue: 0,
          wounded: false,
          injuries: 0,
          alive: true
        };
        s.owner_cat = owner;
        s.starter_picked = true;
        this.commit();
        this.renderer.hideInput();
        this.showMain();
        break;
      }

      case 'easter_btn':
        // неактивная кнопка, срабатывает только через ввод "4"
        break;

      case 'screen_locations':
        this.commit();
        this.renderer.screenLocations(s, b);
        break;

      case 'screen_companions':
        this.commit();
        this.renderer.screenCompanions(s, b);
        break;

      case 'screen_shop':
        this.commit();
        this.renderer.screenShop(s, b, b.shop_items);
        break;

      case 'screen_npc':
        this.commit();
        this.renderer.screenNPC(s, b);
        break;

      case 'screen_inventory':
        this.commit();
        this.renderer.screenInventory(s, b);
        break;

      case 'screen_profile':
        this.commit();
        this.renderer.screenProfile(s, b);
        break;

      case 'screen_heal':
        this.commit();
        this.renderer.screenHeal(s, b);
        break;

      case 'screen_buy_companion':
        this.commit();
        this.renderer.screenBuyCompanion(s, b);
        break;

      case 'screen_gear':
        this.commit();
        this.renderer.screenGear(s, b);
        break;

      case 'screen_hire_npc':
        this.commit();
        this.renderer.screenHireNPC(s, b);
        break;

      // --- найм НПС ---
      case 'hire_npc': {
        const npcTpl = b.npc_types.find(n => n.id === data);
        const res = econHire(s, data, npcTpl, b);
        if (!res.ok) {
          this.renderer.showMessage(res.error);
          this.renderer.showKeyboard([
            { text: '◀️ Назад', action: 'screen_hire_npc', style: 'secondary' }
          ], (a) => this.handleAction(a));
          return;
        }
        this.commit();
        this.renderer.showMessage(`Нанят ${npcTpl.name}!`);
        this.renderer.showKeyboard([
          { text: '◀️ Назад', action: 'screen_npc', style: 'secondary' }
        ], (a) => this.handleAction(a));
        break;
      }

      // --- покупка компаньона ---
      case 'buy_companion': {
        const tmpl = b.companions.find(c => c.id === data);
        if (!tmpl || s.fish < tmpl.cost_fish) break;
        s.fish -= tmpl.cost_fish;
        const comp = {
          ...tmpl,
          id: 'comp_' + tmpl.id + '_' + Date.now(),
          level: 1, xp: 0, hp: 100, max_hp: 100, fatigue: 0,
          wounded: false, injuries: 0, alive: true
        };
        s.companions = s.companions || [];
        s.companions.push(comp);
        this.commit();
        this.renderer.showMessage(`${tmpl.name} присоединился к отряду!`);
        this.renderer.showKeyboard([
          { text: '◀️ Назад', action: 'screen_companions', style: 'secondary' }
        ], (a) => this.handleAction(a));
        break;
      }

      // --- лечение ---
      case 'heal_select_food': {
        this.renderer.screenHealTarget(s, b, data);
        break;
      }

      case 'heal_apply': {
        const [foodId, catId] = data.split(':');
        const food = b.foods.find(f => f.id === foodId);
        const cat = [...((s.companions || [])), s.owner_cat].find(c => c && c.id === catId);
        if (!cat || !food) break;

        // стоимость хилла: 1 ус = 10 HP * mult. Расчёт количества усов для полного хила
        const needHp = cat.max_hp - cat.hp;
        const hpPerWhisker = b.heal_formula.hp_per_whisker * food.mult;
        let whiskersNeeded = Math.ceil(needHp / hpPerWhisker);
        if (whiskersNeeded < 1) whiskersNeeded = 1;

        if (s.whiskers < whiskersNeeded) {
          this.renderer.showMessage('Недостаточно ✂️ Усов.');
          this.renderer.showKeyboard([
            { text: '◀️ Назад', action: 'screen_heal', style: 'secondary' }
          ], (a) => this.handleAction(a));
          return;
        }

        const healed = healCat(s, cat, food, whiskersNeeded);
        this.commit();
        this.renderer.showMessage(`${cat.name} исцелён на ${healed.hpRestored} HP!`);
        this.renderer.showKeyboard([
          { text: '◀️ Назад', action: 'screen_heal', style: 'secondary' }
        ], (a) => this.handleAction(a));
        break;
      }

      // --- магазин покупка ---
      case 'shop_buy': {
        const item = b.shop_items.find(i => i.id === data);
        if (!item) break;
        const res = shopBuyItem(s, item);
        if (!res.ok) {
          this.renderer.showMessage(res.error);
        } else {
          this.commit();
          this.renderer.showMessage(`Куплено: ${item.name}`);
        }
        this.renderer.showKeyboard([
          { text: '◀️ Назад', action: 'screen_shop', style: 'secondary' }
        ], (a) => this.handleAction(a));
        break;
      }

      // --- вылазка ---
      case 'raid_confirm':
        this.commit();
        this.renderer.screenRaidConfirm(s, b, data);
        break;

      case 'raid_start': {
        this.commit();
        const loc = b.locations.find(l => l.id === data);
        if (!loc) break;
        if (s.energy < loc.energy_cost) {
          this.renderer.showMessage('Недостаточно энергии!');
          this.renderer.showKeyboard([
            { text: '◀️ Назад', action: 'screen_locations', style: 'secondary' }
          ], (a) => this.handleAction(a));
          return;
        }

        // команда: владелец + живые компаньоны
        const team = [];
        if (s.owner_cat) team.push(s.owner_cat);
        (s.companions || []).filter(c => c.alive).forEach(c => team.push(c));

        if (team.length === 0) {
          this.renderer.showMessage('В отряде нет котов!');
          return;
        }

        // зарплаты (раз в день)
        paySalaries(s, b);

        const result = runRaid(s, loc, team, b);
        this.commit();

        // если не вайп — показать процесс, затем результат
        if (!result.wiped) {
          this.renderer.screenRaidProcess(s, b, result);
          // после короткой паузы — результат
          setTimeout(() => {
            this.commit();
            this.renderer.screenRaidResult(s, b, result);
          }, 1500);
        } else {
          this.renderer.screenRaidResult(s, b, result);
        }
        break;
      }

      case 'raid_continue':
        // пользователь нажал продолжить — показать результат
        this.commit();
        // мы не храним результат между экранами, пересчитаем упрощённо
        this.renderer.screenRaidResult(s, b, { wiped: false, log: ['Вылазка продолжена'], fishGained: 0, xpGained: 0, loot: [] });
        break;

      default:
        console.warn('Неизвестное действие:', action);
    }
  }

  /* ---------- обработка текстового ввода ---------- */
  handleInput(mode, value) {
    if (mode === 'nick') {
      this.onNickname(value);
    } else if (mode === 'easter') {
      this.handleEasterInput(value);
    }
  }

  onNickname(nick) {
    if (!nick) {
      this.renderer.showMessage('Введите корректный ник.');
      return;
    }
    this.state.nickname = nick;
    this.commit();

    // зарплаты при старте
    paySalaries(this.state, this.balance);

    this.renderer.screenClubs(this.state, this.balance);
  }

  handleEasterInput(val) {
    if (val === this.balance.easter_egg.input_value && !this.state.easter_used) {
      this.state.easter_used = true;
      // выдаём всех трёх стартовых котов
      const b = this.balance;
      const ownerTpl = b.starter_cats[0];
      const owner = {
        ...ownerTpl, is_owner: true, id: 'owner_' + ownerTpl.id, level: 1, xp: 0,
        hp: 100, max_hp: 100, fatigue: 0, wounded: false, injuries: 0, alive: true
      };
      this.state.owner_cat = owner;
      this.state.starter_picked = true;

      // остальных двух — компаньонами
      b.starter_cats.slice(1).forEach(tmpl => {
        this.state.companions = this.state.companions || [];
        this.state.companions.push({
          ...tmpl,
          id: 'comp_' + tmpl.id + '_' + Date.now(),
          level: 1, xp: 0, hp: 100, max_hp: 100, fatigue: 0, wounded: false, injuries: 0, alive: true
        });
      });

      this.commit();
      this.renderer.hideInput();
      this.renderer.showMessage(`🔥 Пасхалка «${this.balance.easter_egg.name}»!\nПолучены все три стартовых кота!`);
      this.renderer.showKeyboard([
        { text: '🏠 Меню', action: 'menu', style: 'secondary' }
      ], (a) => this.handleAction(a));
    } else {
      this.renderer.showMessage('Ничего не произошло.');
      this.renderer.showKeyboard([
        { text: '◀️ Назад', action: 'menu', style: 'secondary' }
      ], (a) => this.handleAction(a));
    }
  }
}
