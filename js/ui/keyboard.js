/**
 * keyboard.js — построение inline-клавиатур (имитация Telegram).
 * Правила: ≤6 кнопок на экране, 1 колонка (или 2 компактные в ряд),
 * на вложенных экранах обязательны ◀️ Назад и 🏠 Меню.
 */

export function createKeyboard(buttons, options = {}) {
  // buttons: массив { text, action, data, style, row? }
  // options: { cols: 1|2, showNav: true, onBack, onHome }
  const cols = options.cols || 1;
  const rows = [];
  let currentRow = [];

  const pushRow = () => {
    if (currentRow.length) rows.push(currentRow);
    currentRow = [];
  };

  buttons.forEach((btn, i) => {
    currentRow.push(btn);
    if (cols === 2 && currentRow.length === 2) pushRow();
    if (cols === 1) pushRow();
  });
  if (currentRow.length) pushRow();

  // навигация на вложенных экранах
  if (options.showNav !== false) {
    const navRow = [];
    if (options.onBack) navRow.push({ text: '◀️ Назад', action: options.onBack, style: 'secondary' });
    if (options.onHome) navRow.push({ text: '🏠 Меню', action: options.onHome, style: 'secondary' });
    if (navRow.length) rows.push(navRow);
  }

  return rows;
}

export function renderKeyboard(container, rows, onClick) {
  container.innerHTML = '';
  const kb = document.createElement('div');
  kb.className = 'keyboard' + (rows.some(r => r.length === 2) ? ' row2' : '');

  rows.forEach((row, ri) => {
    const rowEl = document.createElement('div');
    rowEl.className = 'row';
    row.forEach((btn, bi) => {
      const b = document.createElement('button');
      b.className = 'btn ' + (btn.style || '') + (btn.disabled ? ' disabled' : '');
      b.textContent = btn.text;
      b.dataset.action = btn.action || '';
      b.dataset.data = btn.data || '';
      b.disabled = !!btn.disabled;
      b.addEventListener('click', (e) => {
        e.preventDefault();
        if (btn.disabled) return;
        onClick(btn.action, btn.data, b);
      });
      rowEl.appendChild(b);
    });
    kb.appendChild(rowEl);
  });

  container.appendChild(kb);
  return kb;
}

/** Быстрая клавиатура с одной колонкой и навигацией */
export function simpleKeyboard(items, { onBack, onHome, cols = 1 }) {
  const buttons = items.map(it => ({
    text: it.text,
    action: it.action,
    data: it.data,
    style: it.style,
    disabled: it.disabled
  }));
  return createKeyboard(buttons, { cols, showNav: true, onBack, onHome });
}

export default { createKeyboard, renderKeyboard, simpleKeyboard };
