/* 真实防御手段（Defense Playbook）逻辑测试。
 * 直接加载经典脚本，在 Node 里跑 6 种安全控制的校验与效果。
 * 运行：node tests/defense.test.mjs
 */
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import assert from 'node:assert/strict';

const require = createRequire(import.meta.url);
const here = dirname(fileURLToPath(import.meta.url));
const root = resolve(here, '..');

require(`${root}/js/data/game-data.js`);
require(`${root}/js/core/rng.js`);
require(`${root}/js/core/models.js`);
require(`${root}/js/core/log.js`);
require(`${root}/js/core/services.js`);
require(`${root}/js/core/upgrades.js`);
require(`${root}/js/core/risk.js`);
require(`${root}/js/core/events.js`);
require(`${root}/js/core/actions.js`);
require(`${root}/js/core/defense.js`);
require(`${root}/js/core/score.js`);
require(`${root}/js/core/save.js`);
require(`${root}/js/core/difficulty.js`);
require(`${root}/js/core/game.js`);

const ZDD = globalThis.ZDD;
const tests = [];
function test(name, fn) {
  tests.push([name, fn]);
}

function memoryStorage() {
  const map = new Map();
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, String(value)),
    removeItem: (key) => map.delete(key),
  };
}

function newGame(seed = 2024) {
  const game = new ZDD.Game({ data: ZDD.data, seed, storage: memoryStorage() });
  game.newGame({ briefing: false, difficulty: 'standard' });
  return game;
}

function rawEvent(game, eventId) {
  const config = game.events.getEventConfig(eventId);
  if (!config) throw new Error(`data/events.json 里找不到 ${eventId}`);
  return JSON.parse(JSON.stringify(config));
}

function makeEvent(game, eventId, overrides) {
  const config = rawEvent(game, eventId);
  for (const [key, value] of Object.entries(overrides || {})) {
    if (value === null) delete config[key];
    else config[key] = value;
  }
  const event = new ZDD.models.SecurityEvent(config, 1);
  game.events.events.push(event);
  return event;
}

function realAlert(game) {
  const alert = game.events.alerts.find((item) => !item.falsePositive && game.eventForAlert(item));
  if (!alert) throw new Error('开局没有可用的真实告警');
  return alert;
}

/** 取出一个“已调查”的事件，并把它挂到当前选中的告警上。 */
function readyEvent(game, eventId = 'EVT-PHISH-01') {
  const alert = realAlert(game);
  let event = game.eventForAlert(alert);
  if (event.eventId !== eventId) {
    event = makeEvent(game, eventId);
    alert.eventId = event.eventId;
  }
  event.investigations = Math.max(1, event.investigations);
  alert.markInvestigated('真实威胁');
  game.selectAlert(alert);
  return event;
}

function tech(id) {
  return ZDD.Defense.get(id);
}

// ------------------------------------------------------------------
// 列表与客观前置
// ------------------------------------------------------------------
test('技术列表：6 条、顺序与代价和 playbook.py 一致', () => {
  const ids = ZDD.Defense.TECHNIQUES.map((item) => item.id);
  assert.deepEqual(ids, [
    'siem_hunt', 'sandbox', 'edr_kill', 'waf_rule', 'block_ioc', 'mfa_lock',
  ]);
  assert.deepEqual(
    ZDD.Defense.TECHNIQUES.map((item) => [item.ap, item.money, item.effect]),
    [
      [1, 20, 'intel'],
      [1, 30, 'intel'],
      [2, 40, 'eradicate'],
      [1, 50, 'contain'],
      [1, 15, 'contain'],
      [1, 25, 'contain'],
    ],
  );
  const game = newGame();
  const rows = game.availableTechniques();
  assert.equal(rows.length, 6);
  assert.deepEqual(rows.map((row) => row.id), ids);
  for (const row of rows) {
    assert.equal(row.enabled, false);
    assert.equal(row.reason, '先选中一条告警');
    assert.ok(row.name && row.layer && row.summary && row.requirement);
  }
  assert.equal(game.useTechnique('nope').message, '没有这个安全控制：nope');
});

test('未调查：6 条技术全部禁用，原因都指向先调查', () => {
  const game = newGame();
  const alert = realAlert(game);
  game.selectAlert(alert);
  const rows = game.availableTechniques();
  assert.equal(rows.length, 6);
  assert.ok(rows.every((row) => !row.enabled));
  assert.ok(rows.every((row) => row.reason.includes('先调查')));
});

test('AP 不足：直接拒绝，不扣资金也不写日志', () => {
  const game = newGame();
  const event = readyEvent(game);
  game.player.actionPoints = 0;
  const [enabled, reason] = ZDD.Defense.checkTechnique(game, event, tech('siem_hunt'));
  assert.equal(enabled, false);
  assert.match(reason, /AP 不足/);

  const fundsBefore = game.player.funds;
  const logsBefore = game.logs.entries.length;
  const result = game.useTechnique('siem_hunt');
  assert.equal(result.ok, false);
  assert.equal(result.executed, false);
  assert.equal(game.player.actionPoints, 0);
  assert.equal(game.player.funds, fundsBefore);
  assert.equal(game.logs.entries.length, logsBefore);
});

test('资金不足：直接拒绝，不扣 AP', () => {
  const game = newGame();
  const event = readyEvent(game);
  game.player.funds = 5;
  const [enabled, reason] = ZDD.Defense.checkTechnique(game, event, tech('waf_rule'));
  assert.equal(enabled, false);
  assert.match(reason, /资金不足（需要 ¥50）/);
  const apBefore = game.player.actionPoints;
  const result = game.useTechnique('waf_rule');
  assert.equal(result.ok, false);
  assert.equal(game.player.actionPoints, apBefore);
  assert.equal(game.player.funds, 5);
});

test('没有来源 IP / 没有账号：客观前置直接拒绝', () => {
  const game = newGame();
  const noIp = makeEvent(game, 'EVT-PHISH-01', { source_ip: null });
  noIp.investigations = 1;
  const [ipEnabled, ipReason] = ZDD.Defense.checkTechnique(game, noIp, tech('block_ioc'));
  assert.equal(ipEnabled, false);
  assert.match(ipReason, /来源 IP/);

  const noAccount = makeEvent(game, 'EVT-LOGIN-02', { account: null });
  noAccount.investigations = 1;
  const [accountEnabled, accountReason] = ZDD.Defense.checkTechnique(
    game, noAccount, tech('mfa_lock'),
  );
  assert.equal(accountEnabled, false);
  assert.match(accountReason, /账号/);
});

test('EDR 需要先控制：只有调查还不够', () => {
  const game = newGame();
  const event = readyEvent(game);
  const [enabled, reason] = ZDD.Defense.checkTechnique(game, event, tech('edr_kill'));
  assert.equal(enabled, false);
  assert.match(reason, /先隔离/);
});

test('已清除事件：所有技术都拒绝', () => {
  const game = newGame();
  const event = readyEvent(game);
  event.eradicated = true;
  const [enabled, reason] = ZDD.Defense.checkTechnique(game, event, tech('siem_hunt'));
  assert.equal(enabled, false);
  assert.match(reason, /已经清除/);
});

test('未选中告警：useTechnique 拒绝且不扣资源', () => {
  const game = newGame();
  const apBefore = game.player.actionPoints;
  const result = game.useTechnique('siem_hunt');
  assert.equal(result.ok, false);
  assert.equal(result.executed, false);
  assert.match(result.message, /先选中/);
  assert.equal(game.player.actionPoints, apBefore);
});

// ------------------------------------------------------------------
// 判断类前置：允许执行、资源照扣、没有效果
// ------------------------------------------------------------------
test('沙箱用错类型：照扣 1 AP / ¥30，事件状态不变', () => {
  const game = newGame();
  const event = readyEvent(game, 'EVT-RANSOM-03');
  const cluesBefore = event.revealedClues;
  const apBefore = game.player.actionPoints;
  const fundsBefore = game.player.funds;

  const result = game.useTechnique('sandbox');
  assert.equal(result.ok, false);
  assert.equal(result.executed, true);
  assert.match(result.message, /沙箱/);
  assert.equal(event.revealedClues, cluesBefore);
  assert.equal(event.contained, false);
  assert.equal(game.player.actionPoints, apBefore - 1);
  assert.equal(game.player.funds, fundsBefore - 30);
});

test('WAF 用错类型：照扣 1 AP / ¥50，不控制事件', () => {
  const game = newGame();
  const event = readyEvent(game, 'EVT-PHISH-01');
  const apBefore = game.player.actionPoints;
  const fundsBefore = game.player.funds;

  const result = game.useTechnique('waf_rule');
  assert.equal(result.ok, false);
  assert.match(result.message, /WAF/);
  assert.equal(event.contained, false);
  assert.equal(game.player.actionPoints, apBefore - 1);
  assert.equal(game.player.funds, fundsBefore - 50);
});

test('EDR 在 GW-01：照扣 2 AP / ¥40，不清除事件', () => {
  const game = newGame();
  const event = readyEvent(game, 'EVT-LOGIN-02');
  assert.equal(event.activeDeviceId, 'GW-01');
  game.containEvent(event, '封禁来源', { deviceId: 'GW-01' });
  const apBefore = game.player.actionPoints;
  const fundsBefore = game.player.funds;

  const result = game.useTechnique('edr_kill');
  assert.equal(result.ok, false);
  assert.match(result.message, /EDR/);
  assert.equal(event.eradicated, false);
  assert.equal(game.player.actionPoints, apBefore - 2);
  assert.equal(game.player.funds, fundsBefore - 40);
});

// ------------------------------------------------------------------
// 成功路径
// ------------------------------------------------------------------
test('威胁狩猎：没有战役时揭示本事件的新痕迹', () => {
  const game = newGame();
  const event = makeEvent(game, 'EVT-PHISH-01', { campaign_id: null });
  event.investigations = 1;
  const [ok, message] = ZDD.Defense.executeTechnique(game, event, tech('siem_hunt'));
  assert.equal(ok, true);
  assert.ok(event.revealedClues >= 1);
  assert.match(message, /痕迹/);
});

test('威胁狩猎：有战役时揭示同源事件线索并计入调查', () => {
  const game = newGame();
  const event = makeEvent(game, 'EVT-PHISH-01', { campaign_id: 'CAM-NIGHTJACK' });
  const peer = makeEvent(game, 'EVT-LOGIN-02', { campaign_id: 'CAM-NIGHTJACK' });
  event.investigations = 1;
  const [ok, message] = ZDD.Defense.executeTechnique(game, event, tech('siem_hunt'));
  assert.equal(ok, true);
  assert.ok(peer.revealedClues >= 1);
  assert.equal(peer.investigations, 1);
  assert.match(message, /同源/);
});

test('沙箱成功：揭示隐藏线索并扣除 1 AP / ¥30', () => {
  const game = newGame();
  const event = readyEvent(game, 'EVT-PHISH-01');
  const apBefore = game.player.actionPoints;
  const fundsBefore = game.player.funds;
  const result = game.useTechnique('sandbox');
  assert.equal(result.ok, true);
  assert.match(result.message, /沙箱输出/);
  assert.ok(event.revealedClues >= 1);
  assert.equal(game.player.actionPoints, apBefore - 1);
  assert.equal(game.player.funds, fundsBefore - 30);
});

test('EDR 成功：先控制、在主机上清除根因', () => {
  const game = newGame();
  const event = readyEvent(game, 'EVT-PHISH-01');
  game.containEvent(event, '隔离设备', { deviceId: event.activeDeviceId });
  const apBefore = game.player.actionPoints;
  const fundsBefore = game.player.funds;

  const result = game.useTechnique('edr_kill');
  assert.equal(result.ok, true);
  assert.equal(result.executed, true);
  assert.match(result.message, /根因/);
  assert.equal(event.eradicated, true);
  assert.equal(game.player.actionPoints, apBefore - 2);
  assert.equal(game.player.funds, fundsBefore - 40);
  assert.ok(game.timeline.some((item) => item.kind === 'contain' && item.text.includes('EDR')));
});

test('WAF 成功：控制 Web 事件并把下一次推进推迟一个回合', () => {
  const game = newGame();
  const event = readyEvent(game, 'EVT-WEB-04');
  game.turn = 5;
  const result = game.useTechnique('waf_rule');
  assert.equal(result.ok, true);
  assert.equal(event.contained, true);
  assert.equal(event.containmentMethod, 'WAF 虚拟补丁');
  assert.equal(event.lastAdvanceTurn, 5);
  assert.match(result.message, /推迟/);
});

test('IOC 成功：控制事件并置 sourceBlocked', () => {
  const game = newGame();
  const event = readyEvent(game, 'EVT-PHISH-01');
  const result = game.useTechnique('block_ioc');
  assert.equal(result.ok, true);
  assert.equal(event.contained, true);
  assert.equal(event.sourceBlocked, true);
  assert.match(result.message, /198\.51\.100\.23/);
  assert.ok(game.logs.entries.some((entry) => entry.message.includes('IOC 封禁')));
  assert.ok(game.timeline.some((item) => item.kind === 'contain' && item.text.includes('IOC 封禁')));
});

test('MFA 成功：控制事件并置 credentialsReset', () => {
  const game = newGame();
  const event = readyEvent(game, 'EVT-LOGIN-02');
  const account = event.account;
  assert.ok(account);
  const result = game.useTechnique('mfa_lock');
  assert.equal(result.ok, true);
  assert.equal(event.contained, true);
  assert.equal(event.credentialsReset, true);
  assert.match(result.message, /会话/);
  assert.ok(result.message.includes(account));
});

test('技术台：调查后狩猎 / 封禁可用，EDR 仍需先控制', () => {
  const game = newGame();
  readyEvent(game, 'EVT-PHISH-01');
  const rows = Object.fromEntries(game.availableTechniques().map((row) => [row.id, row]));
  assert.equal(rows.siem_hunt.enabled, true);
  assert.equal(rows.sandbox.enabled, true);
  assert.equal(rows.block_ioc.enabled, true);
  assert.equal(rows.mfa_lock.enabled, true);
  assert.equal(rows.edr_kill.enabled, false);
  assert.match(rows.edr_kill.reason, /先隔离/);
  // WAF 的类型检查属于“执行时才判断”，所以对钓鱼事件仍然显示可用
  assert.equal(rows.waf_rule.enabled, true);
});

let passed = 0;
const failures = [];
for (const [name, fn] of tests) {
  try {
    fn();
    passed += 1;
    console.log(`  ✓ ${name}`);
  } catch (error) {
    failures.push([name, error]);
    console.log(`  ✗ ${name}\n    ${error && error.stack ? error.stack.split('\n')[1] : error}`);
  }
}
console.log(`\n${passed}/${tests.length} 通过`);
if (failures.length) {
  for (const [name, error] of failures) {
    console.error(`\n失败：${name}\n${error && error.stack ? error.stack : error}`);
  }
  process.exit(1);
}
