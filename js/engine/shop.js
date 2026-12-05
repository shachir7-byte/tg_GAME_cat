/**
 * shop.js — лавка NPC: ротация ассортимента раз в 24 часа, покупка товаров.
 * Делегирует расчёты economy.js. DOM-free.
 */

import { rotateShopIfNeeded, buyShopItem as econBuy } from './economy.js';

/** Получить текущий ассортимент магазина (с ротацией при необходиности) */
export function getShopInventory(state, balance, shopItems, now = Date.now()) {
  return rotateShopIfNeeded(state, balance, shopItems, now);
}

/** Купить товар из магазина */
export function buyItem(state, item) {
  return econBuy(state, item);
}

/** Проверить, нужно ли rotating (для UI подсказки) */
export function timeToRotation(state, now = Date.now()) {
  const last = state.shop_last_rotation || 0;
  const dayMs = 24 * 60 * 60 * 1000;
  const remaining = Math.max(0, dayMs - (now - last));
  return { last, remaining, ready: remaining <= 0 };
}

export default {
  getShopInventory,
  buyItem,
  timeToRotation
};
