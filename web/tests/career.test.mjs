/* 生涯记录测试（Node 下用内存 localStorage 模拟）。 */
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import assert from 'node:assert/strict';

const require = createRequire(import.meta.url);
const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '..');

const store = new Map();
globalThis.localStorage = {
  getItem: (key) => (store.has(key) ? store.get(key) : null),
  setItem: (key, value) => store.set(key, String(value)),
};
require(`${root}/js/core/career.js`);
const Career = globalThis.ZDD.Career;

const career = new Career();
assert.equal(career.points, 0);
assert.equal(career.record(true), 30);
assert.equal(career.record(true, 'hard'), 40);
assert.equal(career.streak, 2);
assert.equal(career.record(false), -15);
assert.equal(career.streak, 0);
assert.match(career.rank, /KIDDIE|OPERATOR/);
const reloaded = new Career();
assert.equal(reloaded.points, 55);
assert.equal(reloaded.wins, 2);
assert.equal(reloaded.losses, 1);
console.log('career.test.mjs: all checks passed');
