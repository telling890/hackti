#!/usr/bin/env node
/**
 * 把 ../data/range_missions.json 打包成浏览器可直接加载的经典脚本。
 * 用法：node tools/build-data.mjs
 */
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '..');
const dataDir = resolve(root, '..', 'data');

const data = JSON.parse(readFileSync(join(dataDir, 'range_missions.json'), 'utf8'));

const out = `/* 自动生成，请勿手改；来源：../data/range_missions.json
 * 重新生成：node tools/build-data.mjs
 */
(function (global) {
  'use strict';
  const ZDD = (global.ZDD = global.ZDD || {});
  ZDD.data = ZDD.data || {};
  ZDD.data.range_missions = ${JSON.stringify(data)};
})(typeof globalThis !== 'undefined' ? globalThis : this);
`;

writeFileSync(join(root, 'js', 'data', 'game-data.js'), out, 'utf8');
console.log(`已生成 web/js/data/game-data.js\n  missions: ${(data.missions || []).length}`);
