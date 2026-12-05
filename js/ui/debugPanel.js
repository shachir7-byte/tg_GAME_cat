/**
 * debugPanel.js — сворачиваемая отладочная панель для тестирования баланса.
 * Кнопки: +10 мин, +1 час, +24 часа, Запустить «Дождь с хвостами», Сбросить сохранение.
 */

export class DebugPanel {
  constructor(app) {
    this.app = app;
    this.el = null;
    this.toggleBtn = null;
    this.stateEl = null;
    this.opened = false;
  }

  mount(container) {
    this.el = document.createElement('div');
    this.el.className = 'debug-panel';
    this.el.innerHTML = `
      <button class="debug-toggle">🛠 Debug</button>
      <h3>Отладка баланса</h3>
      <div class="row">
        <button data-action="plus10min">+10 мин</button>
        <button data-action="plus1hour">+1 час</button>
        <button data-action="plus24hours">+24 часа</button>
      </div>
      <div class="row">
        <button data-action="rain_event" class="warn">Дождь с хвостами</button>
      </div>
      <div class="row">
        <button data-action="reset_save" class="danger">Сбросить сохранение</button>
      </div>
      <div class="state" id="debug-state">Состояние: —</div>
    `;

    this.toggleBtn = this.el.querySelector('.debug-toggle');
    this.stateEl = this.el.querySelector('#debug-state');

    // кнопка переключения
    this.toggleBtn.addEventListener('click', () => this.toggle());

    // действия
    this.el.querySelectorAll('button[data-action]').forEach(btn => {
      btn.addEventListener('click', () => {
        const action = btn.dataset.action;
        this.handleAction(action);
      });
    });

    container.appendChild(this.el);
  }

  toggle() {
    this.opened = !this.opened;
    this.el.classList.toggle('open', this.opened);
    this.toggleBtn.textContent = this.opened ? '🛠 Закрыть' : '🛠 Debug';
    if (this.opened) this.refresh();
  }

  handleAction(action) {
    const app = this.app;
    switch (action) {
      case 'plus10min':
        app.skipTime(10 * 60 * 1000);
        break;
      case 'plus1hour':
        app.skipTime(60 * 60 * 1000);
        break;
      case 'plus24hours':
        app.skipTime(24 * 60 * 60 * 1000);
        break;
      case 'rain_event':
        app.triggerRainEvent();
        break;
      case 'reset_save':
        if (confirm('Сбросить всё сохранение? Это необратимо.')) {
          app.resetSave();
        }
        break;
    }
    this.refresh();
  }

  triggerRainEvent() {
    this.app.triggerRainEvent();
    this.refresh();
  }

  refresh() {
    if (!this.opened || !this.stateEl) return;
    const s = this.app.getState();
    if (!s) { this.stateEl.textContent = 'Нет состояния'; return; }
    this.stateEl.innerHTML = `
      Время: ${new Date(s.last_updated).toLocaleString()}<br>
      🐟 ${Math.floor(s.fish)} | 🌿 ${Math.floor(s.catnip)} | ✂️ ${Math.floor(s.whiskers)} | 🧶 ${Math.floor(s.scrap)}<br>
      ⚡ ${Math.floor(s.energy)}/${s.energy_cap} | Lvl ${s.player_level}<br>
      Котов: ${(s.companions || []).length} | НПС: ${(s.npc_hired || []).length}<br>
      Ивент: ${s.global_event ? s.global_event.id : '—'}<br>
      Вайпов: ${s.wipe_count || 0}
    `;
  }
}

export default DebugPanel;
